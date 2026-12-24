"""SQLite. O arquivo fica em uma branch pública: não gravar segredos nem chat_id."""
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

from .config import TZ
from .models import Product

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY, store TEXT NOT NULL, title TEXT NOT NULL,
    price REAL NOT NULL, link TEXT NOT NULL, category TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS price_history (
    product_id TEXT NOT NULL, price REAL NOT NULL, day TEXT NOT NULL,
    PRIMARY KEY (product_id, day));
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY, product_id TEXT NOT NULL, channel TEXT NOT NULL,
    posted_at TEXT NOT NULL, price REAL NOT NULL, score REAL NOT NULL);
CREATE TABLE IF NOT EXISTS manual_offers (
    link TEXT PRIMARY KEY, title TEXT NOT NULL, price REAL NOT NULL,
    category TEXT NOT NULL, rating REAL, checked_at TEXT NOT NULL,
    previous_price REAL, image TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
TABLES = {"products", "price_history", "posts", "manual_offers", "state"}


def check(path: Path) -> str:
    """Problema encontrado no arquivo; vazio se estiver íntegro. Não altera nada."""
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()[0]
            found = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
    except sqlite3.Error as error:
        return str(error)
    if result != "ok":
        return result
    missing = TABLES - found
    return f"faltam tabelas: {', '.join(sorted(missing))}" if missing else ""


def iso(moment: datetime) -> str:
    """Sempre em horário de Brasília, para que a ordem alfabética seja a cronológica."""
    return moment.astimezone(TZ).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self._prepare()

    def _prepare(self) -> None:
        self.conn.executescript(SCHEMA)
        # Bancos criados antes destas colunas.
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(manual_offers)")}
        for name, kind in (("previous_price", "REAL"), ("image", "TEXT NOT NULL DEFAULT ''")):
            if name not in columns:
                self.conn.execute(f"ALTER TABLE manual_offers ADD COLUMN {name} {kind}")

    @classmethod
    def in_memory_copy(cls, path: Path) -> "Database":
        """Usado no dry-run: lê o banco real, mas nada do que muda é salvo."""
        copy = cls(":memory:")
        if path.exists():
            source = sqlite3.connect(path)
            source.backup(copy.conn)
            source.close()
            copy._prepare()
        return copy

    def close(self) -> None:
        self.conn.close()

    def save_product(self, p: Product, now: datetime) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO products VALUES (?,?,?,?,?,?,?)",
                (p.id, p.store, p.title, p.price, p.link, p.category, iso(now)))
            # Um preço por dia: vale o último observado.
            self.conn.execute(
                "INSERT OR REPLACE INTO price_history VALUES (?,?,?)",
                (p.id, p.price, now.astimezone(TZ).date().isoformat()))

    def past_prices(self, product_id: str, now: datetime, days: int) -> list[float]:
        today = now.astimezone(TZ).date()
        rows = self.conn.execute(
            "SELECT price FROM price_history WHERE product_id=? AND day>=? AND day<?",
            (product_id, (today - timedelta(days=days)).isoformat(), today.isoformat()))
        return [row["price"] for row in rows]

    def last_post(self, channel: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM posts WHERE channel=? ORDER BY posted_at DESC, id DESC LIMIT 1", (channel,)).fetchone()

    def posts_since(self, channel: str, since: datetime) -> list[sqlite3.Row]:
        """Do mais novo para o mais antigo, com a loja e o título do produto."""
        return self.conn.execute(
            "SELECT posts.*, products.store, products.title FROM posts "
            "LEFT JOIN products ON products.id = posts.product_id "
            "WHERE channel=? AND posted_at>? ORDER BY posted_at DESC, posts.id DESC",
            (channel, iso(since))).fetchall()

    def posts_today(self, channel: str, now: datetime) -> int:
        midnight = now.astimezone(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        return self.conn.execute(
            "SELECT COUNT(*) FROM posts WHERE channel=? AND posted_at>=?",
            (channel, iso(midnight))).fetchone()[0]

    def add_post(self, p: Product, channel: str, now: datetime, score: float) -> int:
        with self.conn:
            return self.conn.execute(
                "INSERT INTO posts (product_id, channel, posted_at, price, score) VALUES (?,?,?,?,?)",
                (p.id, channel, iso(now), p.price, score)).lastrowid

    def delete_post(self, post_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM posts WHERE id=?", (post_id,))

    def add_manual(self, link, title, price, category, rating, now: datetime,
                   previous_price: float | None = None, image: str = "") -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO manual_offers "
                "(link, title, price, category, rating, checked_at, previous_price, image) VALUES (?,?,?,?,?,?,?,?)",
                (link, title, price, category, rating, iso(now), previous_price, image))

    def manual_offers(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM manual_offers").fetchall()

    def get_state(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_state(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, value))


if __name__ == "__main__":  # python -m src.db caminho-do-banco
    if problem := check(Path(sys.argv[1])):
        sys.exit(f"::error::Banco com problema: {problem}")
    print("Banco íntegro")
