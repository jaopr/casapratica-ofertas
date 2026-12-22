"""Comandos do seu chat privado com o bot, lidos a cada ciclo."""
import logging
from datetime import datetime

from .collectors.manual import build, parse_number
from .config import TZ, Config
from .db import Database
from .publishers.telegram import Telegram

log = logging.getLogger(__name__)
HELP = """Comandos:
/add link | título | preço | categoria | nota
(categoria e nota são opcionais)
/status
/pausar
/retomar

Categorias: cozinha, organização, limpeza, decoração, utilidades.
Eu leio os comandos a cada ciclo, então a resposta pode demorar."""


def handle(text: str, db: Database, cfg: Config, now: datetime, sent_at: datetime) -> str:
    command, _, rest = text.strip().partition(" ")
    command = command.split("@")[0].lower()
    if command == "/pausar":
        db.set_state("paused", "1")
        return "Publicação pausada. Use /retomar para voltar."
    if command == "/retomar":
        db.set_state("paused", "")
        return "Publicação retomada." + (" Atenção: o KILL_SWITCH ainda está ligado." if cfg.kill_switch else "")
    if command == "/status":
        paused = cfg.kill_switch or db.get_state("paused")
        return (f"Situação: {'pausado' if paused else 'ativo'}\n"
                f"Posts hoje: {db.posts_today('telegram', now)} de {cfg.max_posts_per_day}\n"
                f"Score mínimo: {cfg.min_score:g}")
    if command == "/add":
        fields = [f.strip() for f in rest.split("|")]
        if len(fields) < 3:
            return "Formato: /add link | título | preço | categoria | nota"
        fields += [""] * (5 - len(fields))
        try:
            rating = parse_number(fields[4]) if fields[4] else None
            # Vale a hora em que você mandou, não a hora em que o robô leu.
            p = build(fields[0], fields[1], parse_number(fields[2]), fields[3], sent_at, rating=rating)
        except ValueError as error:
            return f"Não adicionei: {error}."
        if not p.category:
            return "Não adicionei: não reconheci a categoria. Informe uma após o preço."
        db.add_manual(p.link, p.title, p.price, p.category, p.rating, sent_at)
        return f"Adicionado em {p.category}: {p.title}. Vale por {cfg.manual_max_age_hours:g} h."
    return HELP


def process(telegram: Telegram, db: Database, cfg: Config, now: datetime) -> tuple[int, int]:
    """Devolve quantas mensagens chegaram e quantas eram do administrador."""
    received = accepted = 0
    offset = int(db.get_state("telegram_offset", "0"))
    params = {"offset": offset} if offset else {}
    for update in telegram.call("getUpdates", timeout=0, allowed_updates=["message"], **params):
        db.set_state("telegram_offset", str(update["update_id"] + 1))
        message = update.get("message", {})
        received += 1
        chat = message.get("chat", {})
        # Qualquer pessoa pode escrever para o bot; só o administrador é atendido.
        if chat.get("type") != "private" or str(chat.get("id")) != cfg.telegram_admin or "text" not in message:
            continue
        accepted += 1
        reply = handle(message["text"], db, cfg, now, datetime.fromtimestamp(message["date"], TZ))
        try:
            telegram.send_text(cfg.telegram_admin, reply)
        except Exception as error:
            log.warning("Não consegui responder ao comando: %s", error)
    return received, accepted
