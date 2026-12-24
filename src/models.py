from dataclasses import dataclass
from datetime import datetime


@dataclass
class Product:
    id: str  # "loja:identificador"
    store: str  # "shopee" ou "mercadolivre"
    title: str
    price: float
    link: str  # link de afiliado
    category: str = ""
    image: str = ""
    rating: float | None = None  # 0 a 5
    sales: int | None = None
    commission: float | None = None  # fração: 0.10 = 10%
    claimed_discount: float | None = None  # % informada pela loja ou por você, sem comprovação
    price_varies: bool = False  # há variações mais caras
    checked_at: datetime | None = None  # só em ofertas manuais
