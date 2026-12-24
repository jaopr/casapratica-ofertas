"""Regras de quando e o que publicar."""
from datetime import datetime, timedelta

from .categories import is_excluded, words
from .config import TZ, Config
from .db import Database
from .models import Product
from .scoring import Score


def in_window(now: datetime, cfg: Config) -> bool:
    return cfg.window_start <= now.astimezone(TZ).hour < cfg.window_end


def timing_block(db: Database, channel: str, now: datetime, cfg: Config) -> str:
    """Motivo para não publicar agora; vazio se puder."""
    if not in_window(now, cfg):
        return "fora da janela de horário"
    count = db.posts_today(channel, now)
    if count >= cfg.max_posts_per_day:
        return "limite diário atingido"
    # A janela é dividida em fatias iguais; cada fatia libera mais um post.
    local = now.astimezone(TZ)
    interval = (cfg.window_end - cfg.window_start) * 60 / cfg.max_posts_per_day
    elapsed = (local.hour - cfg.window_start) * 60 + local.minute
    if count >= int(elapsed / interval) + 1:
        return "aguardando o próximo horário do dia"
    # Se o cron atrasar, recupera aos poucos em vez de publicar em sequência.
    last = db.last_post(channel)
    if last and now - datetime.fromisoformat(last["posted_at"]) < timedelta(minutes=interval / 2):
        return "último post muito recente"
    return ""


def basic_block(p: Product, cfg: Config) -> str:
    if not p.category:
        return "fora das categorias de casa"
    if is_excluded(p.title, cfg.excluded_terms):
        return "termo excluído"
    if not cfg.min_price <= p.price <= cfg.max_price:
        return "fora da faixa de preço"
    return ""


def offer_block(p: Product, score: Score, db: Database, channel: str, now: datetime, cfg: Config) -> str:
    # Sem histórico, vale o desconto declarado. Oferta manual sem preço anterior não tem nenhum dos dois.
    kind, discount = ("real", score.real_discount) if score.real_discount is not None \
        else ("declarado", p.claimed_discount)
    if discount is not None and discount < cfg.min_discount:
        return f"desconto {kind} de {discount:.1f}% abaixo do mínimo"
    if score.total < cfg.min_score:
        return "score abaixo do mínimo"
    # Links curtos diferentes podem levar ao mesmo produto, então o título também conta.
    last = next((post for post in db.posts_since(channel, now - timedelta(days=cfg.repeat_days))
                 if post["product_id"] == p.id
                 or post["store"] == p.store and words(post["title"]) == words(p.title)), None)
    if last and p.price > last["price"] * (1 - cfg.relevant_drop / 100):
        return "publicado recentemente"
    return ""
