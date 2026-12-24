"""Textos dos posts. O Gemini, se ligado, escreve só a frase de abertura."""
import logging
import re
from html import escape
from zlib import crc32

import requests

from .config import TZ, Config
from .models import Product
from .scoring import Score

log = logging.getLogger(__name__)
NOTICE = "Link de afiliado. Preço e disponibilidade sujeitos a alterações."
STORES = {"shopee": "Shopee", "mercadolivre": "Mercado Livre"}
PHRASES = {
    "cozinha": ["Uma mão na roda para o dia a dia na cozinha.", "Para deixar a cozinha mais prática."],
    "organização": ["Para cada coisa ficar no seu lugar.", "Uma ajuda para manter tudo organizado."],
    "limpeza": ["Para facilitar a faxina.", "Uma ajuda na limpeza da casa."],
    "decoração": ["Um toque a mais para a sua casa.", "Para deixar o ambiente mais aconchegante."],
    "utilidades": ["Daqueles itens que resolvem no dia a dia.", "Prático e útil para a casa."],
}
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"


def money(value: float) -> str:
    return "R$ " + f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def template_phrase(p: Product) -> str:
    options = PHRASES[p.category]
    return options[crc32(p.id.encode()) % len(options)]


def gemini_phrase(p: Product, cfg: Config) -> str:
    """https://ai.google.dev/gemini-api/docs/text-generation (Interactions API)"""
    response = requests.post(GEMINI_URL, timeout=30, headers={
        "x-goog-api-key": cfg.gemini_key, "Api-Revision": "2026-05-20"}, json={
        "model": cfg.gemini_model, "store": False,
        "system_instruction": (
            "Escreva em português do Brasil uma única frase, com até 100 caracteres, para abrir um post de "
            "oferta. Tom direto e simpático. Sem emojis, números, preço, desconto, links, urgência ou "
            "características que não estejam no título."),
        "input": f"Categoria: {p.category}\nTítulo: {p.title}"})
    response.raise_for_status()
    content = response.json()["steps"][-1]["content"]
    phrase = " ".join(c["text"] for c in content if c.get("type") == "text").strip()
    if not 10 <= len(phrase) <= 140 or re.search(r"[\d\n<>*]|https?:|www\.|R\$|%", phrase):
        raise ValueError("frase fora do formato")
    return phrase


def opening(p: Product, cfg: Config) -> str:
    if cfg.gemini_enabled and cfg.gemini_key:
        try:
            return gemini_phrase(p, cfg)
        except Exception as error:
            log.warning("Gemini falhou (%s); usando o template", type(error).__name__)
    return template_phrase(p)


def _render(p: Product, score: Score, phrase: str, bold, safe) -> str:
    title = p.title if len(p.title) <= 120 else p.title[:117].rstrip() + "..."
    price = ("A partir de " if p.price_varies else "") + bold(money(p.price))
    lines = [f"🏠 {bold(safe(title))}", safe(phrase), "", f"💰 {price} na {STORES[p.store]}"
             if p.store == "shopee" else f"💰 {price} no {STORES[p.store]}"]
    if score.real_discount is not None and score.real_discount >= 1:
        lines.append(f"📉 {score.real_discount:.0f}% abaixo do preço mediano dos últimos 30 dias")
    facts = []
    if p.rating:
        facts.append(f"nota {p.rating:.1f}".replace(".", ","))
    if p.sales:
        facts.append(f"{p.sales:,} vendidos".replace(",", "."))
    if facts:
        lines.append("⭐ " + " · ".join(facts))
    lines += ["", f"🛒 {safe(p.link)}", "", NOTICE]
    if p.checked_at:
        lines.append(f"Preço conferido em {p.checked_at.astimezone(TZ):%d/%m às %H:%M}.")
    return "\n".join(lines)


def telegram_html(p: Product, score: Score, phrase: str) -> str:
    return _render(p, score, phrase, lambda t: f"<b>{t}</b>", escape)


def whatsapp_text(p: Product, score: Score, phrase: str) -> str:
    # Asterisco dentro do título quebraria o negrito.
    return _render(p, score, phrase, lambda t: f"*{t.replace('*', '')}*", lambda t: t)
