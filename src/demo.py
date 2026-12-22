"""Ofertas fictícias para ver o robô funcionando sem nenhuma credencial."""
from .models import Product


def products() -> list[Product]:
    link = "https://example.com/oferta-ficticia"
    return [
        Product("shopee:demo1", "shopee", "[DEMO] Kit 10 Potes Herméticos para Cozinha", 59.90, link, "cozinha",
                "https://example.com/1.jpg", 4.9, 3200, 0.12, 35),
        Product("mercadolivre:demo2", "mercadolivre", "[DEMO] Organizador de Gaveta Ajustável", 39.90, link,
                "organização", rating=4.7),
        Product("shopee:demo3", "shopee", "[DEMO] Mop com Balde", 89.90, link, "limpeza", "", 3.9, 12, 0.03, 5),
        Product("shopee:demo4", "shopee", "[DEMO] Estante de Aço para Casa", 899.00, link, "organização"),
    ]
