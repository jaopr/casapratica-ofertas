"""Um ciclo do robô: coleta, pontua e publica no máximo uma oferta."""
import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from . import commands, demo, writer
from .collectors import manual, shopee
from .config import ROOT, TZ, Config, load_dotenv
from .db import Database
from .models import Product
from .publishers import whatsapp_manual
from .publishers.telegram import Telegram, TelegramError, TelegramUncertain
from .rules import basic_block, offer_block, timing_block
from .scoring import Score, score_product

log = logging.getLogger("casapratica")
MODES = ("demo", "dry-run", "teste", "producao")


def collect_all(db: Database, cfg: Config, now: datetime, csv_path: Path) -> list[Product]:
    client = shopee.ShopeeClient(cfg.shopee_app_id, cfg.shopee_secret) \
        if cfg.shopee_app_id and cfg.shopee_secret else None
    sources = {
        "links.csv": lambda: manual.collect_csv(csv_path, client, now, cfg),
        "Telegram /add": lambda: manual.collect_telegram(db, now, cfg),
    }
    if client:
        turn = int(now.timestamp() // 1800)
        sources["Shopee"] = lambda: shopee.collect(client, cfg.shopee_keywords, turn)
    else:
        log.info("Shopee: sem credenciais, fonte desligada")
    found: dict[str, Product] = {}
    for name, collect in sources.items():
        try:
            products = collect()
        except Exception as error:  # uma fonte com erro não derruba as outras
            log.error("%s falhou: %s: %s", name, type(error).__name__, error)
            continue
        log.info("%s: %d oferta(s)", name, len(products))
        for p in products:
            found.setdefault(p.id, p)
    return list(found.values())


def choose(products: list[Product], db: Database, channel: str, now: datetime,
           cfg: Config) -> list[tuple[Product, Score]]:
    """Registra os preços e devolve as ofertas aprovadas, da melhor para a pior."""
    approved = []
    for p in products:
        if reason := basic_block(p, cfg):
            log.info("Descartado: %s (%s)", p.title, reason)
            continue
        past = db.past_prices(p.id, now, cfg.history_days)
        db.save_product(p, now)
        score = score_product(p, past, cfg.min_history_days)
        if reason := offer_block(p, score, db, channel, now, cfg):
            log.info("Descartado: %s (score %.1f, %s)", p.title, score.total, reason)
            continue
        log.info("Aprovado: %s (score %.1f)", p.title, score.total)
        approved.append((p, score))
    return sorted(approved, key=lambda item: item[1].total, reverse=True)


def publish(p: Product, score: Score, db: Database, channel: str, chat: str, telegram: Telegram,
            cfg: Config, now: datetime) -> None:
    phrase = writer.opening(p, cfg)
    # Registra antes de enviar: se a rede cair no meio, melhor perder um post do que repetir.
    post_id = db.add_post(p, channel, now, score.total)
    try:
        telegram.publish(chat, writer.telegram_html(p, score, phrase), p.image)
    except TelegramError:
        db.delete_post(post_id)
        raise
    log.info("Publicado: %s", p.title)
    try:
        whatsapp_manual.send_copy(telegram, cfg.telegram_admin, writer.whatsapp_text(p, score, phrase))
    except Exception as error:
        log.error("A cópia para o WhatsApp falhou: %s", error)


def run(mode: str, cfg: Config, db_path: Path, csv_path: Path, now: datetime,
        telegram: Telegram | None = None) -> None:
    preview = mode in ("demo", "dry-run")
    channel = "telegram-teste" if mode == "teste" else "telegram"
    chat = cfg.telegram_test_channel if mode == "teste" else cfg.telegram_channel
    if not preview:
        required = {"TELEGRAM_BOT_TOKEN": cfg.telegram_token, "TELEGRAM_ADMIN_CHAT_ID": cfg.telegram_admin,
                    "TELEGRAM_TEST_CHANNEL" if mode == "teste" else "TELEGRAM_CHANNEL": chat}
        if missing := [name for name, value in required.items() if not value]:
            raise SystemExit(f"Faltam os secrets: {', '.join(missing)}")
        telegram = telegram or Telegram(cfg.telegram_token)

    db = Database.in_memory_copy(db_path) if preview else Database(db_path)
    try:
        if telegram and not preview:
            try:
                received, accepted = commands.process(telegram, db, cfg, now)
                if mode == "teste":
                    bot = telegram.call("getMe")["username"]
                    log.warning("Conectado ao bot @%s. Mensagens novas: %d, das quais %d do administrador",
                                bot, received, accepted)
            except TelegramError as error:
                # Token ou configuração errada: nada vai funcionar, então a execução precisa ficar vermelha.
                raise SystemExit(f"O Telegram recusou a leitura de comandos. {error}") from None
            except Exception as error:
                log.error("Leitura de comandos falhou: %s", error)

        products = demo.products() if mode == "demo" else collect_all(db, cfg, now, csv_path)
        approved = choose(products, db, channel, now, cfg)

        block = "pausado" if cfg.kill_switch or db.get_state("paused") else ""
        if not block and mode != "teste":  # o canal de teste ignora horário e intervalo
            block = timing_block(db, channel, now, cfg)

        if preview:
            log.info("DRY-RUN: nada será publicado. Situação agora: %s", block or ("publicaria a primeira" if approved else "nenhuma oferta aprovada"))
            for p, score in approved[:3]:
                phrase = writer.opening(p, cfg)
                print(f"\n--- Telegram (score {score.total}) ---\n{writer.telegram_html(p, score, phrase)}")
                print(f"\n--- WhatsApp ---\n{writer.whatsapp_text(p, score, phrase)}\n")
        elif block:
            log.info("Nada publicado: %s", block)
        elif not approved:
            log.info("Nada publicado: nenhuma oferta aprovada")
        else:
            publish(*approved[0], db, channel, chat, telegram, cfg, now)
    finally:
        db.close()


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="CasaPrática Ofertas")
    parser.add_argument("--mode", choices=MODES, default="dry-run")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "casapratica.db")
    parser.add_argument("--links", type=Path, default=ROOT / "links.csv")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stdout)
    load_dotenv()
    if os.environ.get("GITHUB_ACTIONS"):
        # Erros e avisos aparecem no resumo da execução, sem precisar abrir o log.
        logging.addLevelName(logging.ERROR, "::error::")
        logging.addLevelName(logging.WARNING, "::warning::")
    try:
        run(args.mode, Config.from_env(), args.db, args.links, datetime.now(TZ))
    except (SystemExit, TelegramError, TelegramUncertain) as error:
        log.error("%s", error)
        sys.exit(1)


if __name__ == "__main__":
    main()
