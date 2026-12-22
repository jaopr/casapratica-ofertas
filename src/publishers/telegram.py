"""Telegram Bot API: https://core.telegram.org/bots/api"""
import time

import requests

CAPTION_LIMIT = 1024


class TelegramError(Exception):
    """A API respondeu recusando o pedido: a mensagem com certeza não saiu."""

    def __init__(self, code: int, description: str):
        super().__init__(f"Telegram {code}: {description}")
        self.code = code


class TelegramUncertain(Exception):
    """Falha de rede: não dá para saber se a mensagem saiu."""


class Telegram:
    def __init__(self, token: str):
        self._base = f"https://api.telegram.org/bot{token}"

    def call(self, method: str, **params):
        for attempt in (1, 2):
            try:
                body = requests.post(f"{self._base}/{method}", json=params, timeout=30).json()
            except (requests.RequestException, ValueError) as error:
                # A mensagem original traz a URL com o token: não pode ir para o log.
                raise TelegramUncertain(f"falha de rede em {method} ({type(error).__name__})") from None
            if body.get("ok"):
                return body["result"]
            wait = body.get("parameters", {}).get("retry_after")
            if attempt == 1 and wait and wait <= 60:
                time.sleep(wait)
                continue
            raise TelegramError(body.get("error_code", 0), body.get("description", "sem descrição"))

    def send_text(self, chat: str, text: str, html: bool = False, preview: bool = False) -> None:
        extra = {"parse_mode": "HTML"} if html else {}
        self.call("sendMessage", chat_id=chat, text=text,
                  link_preview_options={"is_disabled": not preview}, **extra)

    def publish(self, chat: str, html: str, image: str = "") -> None:
        if image and len(html) <= CAPTION_LIMIT:
            try:
                self.call("sendPhoto", chat_id=chat, photo=image, caption=html, parse_mode="HTML")
                return
            except TelegramError as error:
                if error.code != 400:
                    raise
                # 400 costuma ser imagem inacessível: tenta só com texto.
        self.send_text(chat, html, html=True, preview=True)
