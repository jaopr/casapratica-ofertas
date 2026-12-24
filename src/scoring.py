"""Pontuação de 0 a 100. Critério sem dado sai da conta e seu peso é redistribuído."""
from dataclasses import dataclass
from math import log10
from statistics import median

from .models import Product

WEIGHTS = {"desconto": 25, "avaliações": 20, "vendas": 15, "comissão": 20, "relevância": 10, "qualidade": 10}
# Sem histórico, só resta o desconto declarado pela loja ou por você: pesa bem menos.
UNVERIFIED_DISCOUNT_WEIGHT = 10

FULL_DISCOUNT = 40  # % que vale nota máxima
FULL_SALES = 1000
FULL_COMMISSION = 0.12


@dataclass
class Score:
    total: float
    parts: dict[str, float]  # nota de 0 a 1 por critério
    real_discount: float | None  # % sobre a mediana do histórico; None sem histórico


def clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def discount_percent(before: float, now: float) -> float:
    # Arredonda para que 20% exatos não virem 19,9999% e caiam no filtro.
    return round((before - now) / before * 100, 2)


def real_discount(price: float, past: list[float], min_days: int) -> float | None:
    if not past or len(past) < min_days:
        return None
    reference = median(past)
    return discount_percent(reference, price)


def ad_quality(p: Product) -> float:
    return (0.4 * (20 <= len(p.title) <= 120) + 0.4 * bool(p.image) + 0.2 * (not p.title.isupper()))


def score_product(p: Product, past: list[float], min_days: int) -> Score:
    discount = real_discount(p.price, past, min_days)
    weights = dict(WEIGHTS)
    parts = {"relevância": 1.0 if p.category else 0.0, "qualidade": ad_quality(p)}
    if discount is not None:
        parts["desconto"] = clamp(discount / FULL_DISCOUNT)
    elif p.claimed_discount is not None:
        weights["desconto"] = UNVERIFIED_DISCOUNT_WEIGHT
        parts["desconto"] = clamp(p.claimed_discount / FULL_DISCOUNT)
    if p.rating:  # 0 significa "ainda sem avaliações"
        parts["avaliações"] = clamp((p.rating - 3.5) / (4.9 - 3.5))
    if p.sales is not None:
        parts["vendas"] = clamp(log10(max(p.sales, 0) + 1) / log10(FULL_SALES + 1))
    if p.commission is not None:
        parts["comissão"] = clamp(p.commission / FULL_COMMISSION)
    used = sum(weights[name] for name in parts)
    total = sum(weights[name] * value for name, value in parts.items()) / used * 100
    return Score(round(total, 1), parts, discount)
