"""WhatsApp semiautomático: manda a mensagem pronta no seu privado do Telegram."""
from .telegram import Telegram


def send_copy(telegram: Telegram, admin_chat: str, text: str) -> None:
    # Sem parse_mode, para os *asteriscos* chegarem intactos e virarem negrito no WhatsApp.
    telegram.send_text(admin_chat, text)
