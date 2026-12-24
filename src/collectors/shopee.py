"""Shopee Affiliate Open API (GraphQL), consulta productOfferV2.

Campos e argumentos: https://open-api.affiliate.shopee.com.br/explorer/v2
O offerLink devolvido já é o link de afiliado.
"""
import hashlib
import json
import re
import time

import requests

from ..categories import classify
from ..models import Product

URL = "https://open-api.affiliate.shopee.com.br/graphql"
FIELDS = ("itemId productName offerLink imageUrl priceMin priceMax priceDiscountRate "
          "commissionRate sales ratingStar")
PRODUCT_URL = re.compile(r"(?:-i\.|/product/)(\d+)[./](\d+)")


class ShopeeError(Exception):
    pass


def signature(app_id: str, timestamp: int, payload: str, secret: str) -> str:
    return hashlib.sha256(f"{app_id}{timestamp}{payload}{secret}".encode()).hexdigest()


def parse_node(node: dict) -> Product:
    price = float(node["priceMin"])
    return Product(
        id=f"shopee:{node['itemId']}", store="shopee", title=node["productName"].strip(),
        price=price, link=node["offerLink"], category=classify(node["productName"]),
        image=node.get("imageUrl") or "", rating=float(node.get("ratingStar") or 0) or None,
        sales=node.get("sales"), commission=float(node.get("commissionRate") or 0),
        claimed_discount=float(node.get("priceDiscountRate") or 0),
        price_varies=float(node.get("priceMax") or price) > price)


class ShopeeClient:
    def __init__(self, app_id: str, secret: str):
        self.app_id, self.secret = app_id, secret

    def _offers(self, arguments: str) -> list[Product]:
        payload = json.dumps({"query": f"{{ productOfferV2({arguments}) {{ nodes {{ {FIELDS} }} }} }}"})
        timestamp = int(time.time())
        sign = signature(self.app_id, timestamp, payload, self.secret)
        response = requests.post(URL, data=payload.encode(), timeout=30, headers={
            "Content-Type": "application/json",
            "Authorization": f"SHA256 Credential={self.app_id}, Timestamp={timestamp}, Signature={sign}"})
        response.raise_for_status()
        body = response.json()
        if body.get("errors"):
            raise ShopeeError("; ".join(str(e.get("message")) for e in body["errors"]))
        return [parse_node(n) for n in body["data"]["productOfferV2"]["nodes"] or [] if n.get("offerLink")]

    def search(self, keyword: str, limit: int = 20) -> list[Product]:
        # sortType 2 = mais vendidos
        return self._offers(f"keyword: {json.dumps(keyword, ensure_ascii=False)}, sortType: 2, limit: {limit}")

    def by_url(self, url: str) -> Product | None:
        match = PRODUCT_URL.search(url)
        if not match:
            return None
        shop, item = match.groups()
        return next(iter(self._offers(f"shopId: {shop}, itemId: {item}")), None)


def collect(client: ShopeeClient, keywords: list[str], turn: int, per_cycle: int = 3) -> list[Product]:
    """Busca algumas palavras por ciclo, em rodízio."""
    chosen = {keywords[(turn * per_cycle + i) % len(keywords)] for i in range(per_cycle)} if keywords else set()
    return [p for keyword in sorted(chosen) for p in client.search(keyword)]
