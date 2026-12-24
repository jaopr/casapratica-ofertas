"""Configuração lida do ambiente. Valor vazio equivale a não definido."""
import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("America/Sao_Paulo")


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Carrega um .env simples (CHAVE=valor) sem sobrescrever o ambiente."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def _text(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


def _number(name: str, default: float) -> float:
    raw = _text(name)
    if not raw:
        return default
    try:
        return float(raw.replace(",", "."))
    except ValueError:
        raise ValueError(f"A variável {name} precisa ser um número") from None


def _flag(name: str) -> bool:
    return _text(name).lower() in {"1", "true", "sim", "yes", "on"}


def _list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in _text(name, default).split(",") if item.strip()]


DEFAULT_KEYWORDS = (
    "organizador cozinha,pote hermetico,organizador gaveta,utensilios cozinha,"
    "mop limpeza,cesto organizador,luminaria decorativa,jogo de cama,"
    "escorredor louca,prateleira parede,tapete banheiro,porta tempero"
)


@dataclass
class Config:
    # repr=False: segredos não aparecem se o objeto for impresso.
    telegram_token: str = field(default="", repr=False)
    telegram_channel: str = field(default="", repr=False)
    telegram_test_channel: str = field(default="", repr=False)
    telegram_admin: str = field(default="", repr=False)
    shopee_app_id: str = field(default="", repr=False)
    shopee_secret: str = field(default="", repr=False)
    gemini_key: str = field(default="", repr=False)
    gemini_enabled: bool = False
    gemini_model: str = "gemini-3.5-flash-lite"
    min_score: float = 70
    max_posts_per_day: int = 8
    min_price: float = 15
    max_price: float = 300
    min_discount: float = 20
    window_start: int = 8
    window_end: int = 22
    repeat_days: int = 7
    relevant_drop: float = 10
    history_days: int = 30
    min_history_days: int = 7
    manual_max_age_hours: float = 24
    excluded_terms: list[str] = field(default_factory=list)
    shopee_keywords: list[str] = field(default_factory=lambda: DEFAULT_KEYWORDS.split(","))
    kill_switch: bool = False

    @classmethod
    def from_env(cls) -> "Config":
        cfg = cls(
            telegram_token=_text("TELEGRAM_BOT_TOKEN"),
            telegram_channel=_text("TELEGRAM_CHANNEL"),
            telegram_test_channel=_text("TELEGRAM_TEST_CHANNEL"),
            telegram_admin=_text("TELEGRAM_ADMIN_CHAT_ID"),
            shopee_app_id=_text("SHOPEE_APP_ID"),
            shopee_secret=_text("SHOPEE_SECRET"),
            gemini_key=_text("GEMINI_API_KEY"),
            gemini_enabled=_flag("GEMINI_ENABLED"),
            gemini_model=_text("GEMINI_MODEL", cls.gemini_model),
            min_score=_number("MIN_SCORE", 70),
            max_posts_per_day=int(_number("MAX_POSTS_PER_DAY", 8)),
            min_price=_number("MIN_PRICE", 15),
            max_price=_number("MAX_PRICE", 300),
            min_discount=_number("MIN_DISCOUNT", 20),
            window_start=int(_number("WINDOW_START", 8)),
            window_end=int(_number("WINDOW_END", 22)),
            repeat_days=int(_number("REPEAT_DAYS", 7)),
            relevant_drop=_number("RELEVANT_DROP", 10),
            min_history_days=int(_number("MIN_HISTORY_DAYS", 7)),
            manual_max_age_hours=_number("MANUAL_MAX_AGE_HOURS", 24),
            excluded_terms=_list("EXCLUDED_TERMS"),
            shopee_keywords=_list("SHOPEE_KEYWORDS", DEFAULT_KEYWORDS),
            kill_switch=_flag("KILL_SWITCH") or (ROOT / "KILL_SWITCH").exists(),
        )
        if not 0 <= cfg.window_start < cfg.window_end <= 24:
            raise ValueError("WINDOW_START precisa ser menor que WINDOW_END (0 a 24)")
        return cfg
