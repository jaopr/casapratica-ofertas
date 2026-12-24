"""Ofertas informadas por você: links.csv ou o comando /add no Telegram.

Não há leitura das páginas das lojas, então título, preço e horário da conferência
vêm de você. Exceção: link normal de produto da Shopee, consultado na Open API.
"""
import csv
import hashlib
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..categories import classify, match_category
from ..config import TZ, Config
from ..db import Database
from ..models import Product
from ..scoring import discount_percent
from .shopee import PRODUCT_URL, ShopeeClient

log = logging.getLogger(__name__)
DOMAINS = {
    "shopee": ("shopee.com.br", "shope.ee"),
    "mercadolivre": ("mercadolivre.com.br", "mercadolivre.com", "meli.la"),
}
ML_ID = re.compile(r"MLB-?(\d+)", re.I)


class InvalidOffer(ValueError):
    pass


def store_of(link: str) -> str:
    url = urlparse(link)
    host = (url.hostname or "").lower()
    if url.scheme == "https":
        for store, domains in DOMAINS.items():
            if any(host == d or host.endswith("." + d) for d in domains):
                return store
    raise InvalidOffer("use um link https da Shopee ou do Mercado Livre")


def require_affiliate(link: str) -> str:
    """Recusa links comuns de produto, que não rendem comissão. Devolve a loja."""
    store = store_of(link)
    if store == "shopee" and PRODUCT_URL.search(link):
        raise InvalidOffer("este é um link comum da Shopee; gere o link de afiliado no painel")
    if store == "mercadolivre" and ML_ID.search(link):
        if not any(k.startswith("matt_") for k in parse_qs(urlparse(link).query)):
            raise InvalidOffer("este é um link comum do Mercado Livre; gere o link de afiliado no painel")
    return store


def parse_number(text: str) -> float:
    """Aceita 1.299,90, 49,90, 49.90 e 'R$ 49,90'."""
    clean = re.sub(r"[^\d.,]", "", text)
    if "," in clean:
        clean = clean.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", clean):
        clean = clean.replace(".", "")
    try:
        return float(clean)
    except ValueError:
        raise InvalidOffer(f"número inválido: {text!r}") from None


def build(link: str, title: str, price: float, category: str, checked_at: datetime,
          rating: float | None = None, previous_price: float | None = None, **extra) -> Product:
    store = require_affiliate(link)
    if not title.strip():
        raise InvalidOffer("falta o título")
    if price <= 0:
        raise InvalidOffer("o preço precisa ser maior que zero")
    if rating is not None and not 0 <= rating <= 5:
        raise InvalidOffer("a nota precisa ficar entre 0 e 5")
    if previous_price is not None and previous_price <= price:
        raise InvalidOffer("o preço anterior precisa ser maior que o atual")
    if category.strip() and not match_category(category):
        raise InvalidOffer(f"categoria desconhecida: {category}")
    match = ML_ID.search(link) if store == "mercadolivre" else None
    key = f"MLB{match[1]}" if match else hashlib.sha256(link.encode()).hexdigest()[:16]
    return Product(id=f"{store}:{key}", store=store, title=title.strip(), price=price, link=link,
                   category=match_category(category) or classify(title), checked_at=checked_at, rating=rating,
                   claimed_discount=discount_percent(previous_price, price) if previous_price else None, **extra)


def is_fresh(p: Product, now: datetime, cfg: Config) -> bool:
    age = now - p.checked_at
    return timedelta(minutes=-5) <= age <= timedelta(hours=cfg.manual_max_age_hours)


def parse_row(row: dict, client: ShopeeClient | None) -> Product:
    row = {k: (v or "").strip() for k, v in row.items() if k}
    link = row.get("link", "")
    if store_of(link) == "shopee" and PRODUCT_URL.search(link) and client:
        product = client.by_url(link)
        if not product:
            raise InvalidOffer("produto não encontrado na API da Shopee")
        product.category = match_category(row.get("categoria", "")) or product.category
        return product
    require_affiliate(link)
    try:
        checked = datetime.strptime(row.get("conferido_em", ""), "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
    except ValueError:
        raise InvalidOffer("conferido_em precisa estar no formato AAAA-MM-DD HH:MM") from None

    def optional(name):
        return parse_number(row[name]) if row.get(name) else None

    commission = optional("comissao")
    return build(link, row.get("titulo", ""), parse_number(row.get("preco", "")), row.get("categoria", ""),
                 checked, image=row.get("imagem", ""), rating=optional("nota"),
                 sales=int(optional("vendas")) if row.get("vendas") else None,
                 commission=commission / 100 if commission is not None else None)


def collect_csv(path: Path, client: ShopeeClient | None, now: datetime, cfg: Config) -> list[Product]:
    if not path.exists():
        return []
    products = []
    with path.open(encoding="utf-8-sig", newline="") as file:
        for number, row in enumerate(csv.DictReader(file), start=2):
            if not (row.get("link") or "").strip():
                continue
            try:
                product = parse_row(row, client)
            except Exception as error:  # uma linha ruim não derruba as outras
                log.warning("links.csv, linha %d ignorada: %s", number, error)
                continue
            if product.checked_at and not is_fresh(product, now, cfg):
                log.info("links.csv, linha %d ignorada: preço conferido há mais de %g h (ou no futuro)",
                         number, cfg.manual_max_age_hours)
                continue
            products.append(product)
    return products


def collect_telegram(db: Database, now: datetime, cfg: Config) -> list[Product]:
    products = [build(r["link"], r["title"], r["price"], r["category"],
                      datetime.fromisoformat(r["checked_at"]), rating=r["rating"],
                      previous_price=r["previous_price"], image=r["image"])
                for r in db.manual_offers()]
    return [p for p in products if is_fresh(p, now, cfg)]
