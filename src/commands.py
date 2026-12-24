"""Comandos do seu chat privado com o bot, lidos a cada ciclo."""
import logging
from datetime import datetime

from .collectors.manual import build, parse_number
from .config import TZ, Config
from .db import Database
from .publishers.telegram import Telegram
from .rules import basic_block, offer_block
from .scoring import score_product

log = logging.getLogger(__name__)
ADD_FORMAT = "/add link | título | preço | categoria | nota | preço anterior | foto"
HELP = f"""Comandos:
{ADD_FORMAT}
(só os três primeiros são obrigatórios; para pular um campo, deixe vazio entre as barras)
A foto pode ser um link https ou uma imagem enviada com o /add na legenda.
/status
/pausar
/retomar

Categorias: cozinha, organização, limpeza, decoração, utilidades.
Eu leio os comandos a cada ciclo, então a resposta pode demorar."""


def add(rest: str, db: Database, cfg: Config, now: datetime, sent_at: datetime, photo: str) -> str:
    fields = [f.strip() for f in rest.split("|")]
    if len(fields) < 3:
        return f"Formato: {ADD_FORMAT}"
    link, title, price, category, rating, previous, image = (fields + [""] * 4)[:7]
    try:
        if image and not image.startswith("https://"):
            raise ValueError("a foto precisa ser um link https")
        image = image or photo
        previous_price = parse_number(previous) if previous else None
        # Vale a hora em que você mandou, não a hora em que o robô leu.
        p = build(link, title, parse_number(price), category, sent_at, previous_price=previous_price,
                  rating=parse_number(rating) if rating else None, image=image)
    except ValueError as error:
        return f"Não adicionei: {error}."
    if not p.category:
        return "Não adicionei: não reconheci a categoria. Informe uma após o preço."
    db.add_manual(p.link, p.title, p.price, p.category, p.rating, sent_at, previous_price, image)
    reply = [f"Adicionado em {p.category}: {p.title}. Vale por {cfg.manual_max_age_hours:g} h."]
    if not p.rating:
        reply.append("⚠️ Faltou a nota: sem ela, o score filtra pouco.")
    if previous_price is None:
        reply.append(f"⚠️ Sem o preço anterior, não confiro o desconto mínimo de {cfg.min_discount:g}%.")
    score = score_product(p, db.past_prices(p.id, now, cfg.history_days), cfg.min_history_days)
    if reason := basic_block(p, cfg) or offer_block(p, score, db, "telegram", now, cfg):
        reply.append(f"⚠️ Do jeito que está, não será publicada: {reason}.")
    return "\n".join(reply)


def handle(text: str, db: Database, cfg: Config, now: datetime, sent_at: datetime, photo: str = "") -> str:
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
        return add(rest, db, cfg, now, sent_at, photo)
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
        text = message.get("text") or message.get("caption")
        if chat.get("type") != "private" or str(chat.get("id")) != cfg.telegram_admin or not text:
            continue
        accepted += 1
        # O file_id só funciona com o token deste bot, então pode ficar no banco público.
        photo = message["photo"][-1]["file_id"] if message.get("photo") else ""
        reply = handle(text, db, cfg, now, datetime.fromtimestamp(message["date"], TZ), photo)
        try:
            telegram.send_text(cfg.telegram_admin, reply)
        except Exception as error:
            log.warning("Não consegui responder ao comando: %s", error)
    return received, accepted
