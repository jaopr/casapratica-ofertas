import sqlite3
from datetime import datetime, timedelta

import pytest

from src import commands, main, writer
from src.categories import classify, is_excluded
from src.collectors import manual, shopee
from src.config import TZ, Config
from src.db import Database, check
from src.models import Product
from src.publishers import telegram as tg
from src.rules import basic_block, in_window, offer_block, timing_block
from src.scoring import Score, real_discount, score_product

NOW = datetime(2026, 12, 22, 15, 0, tzinfo=TZ)
ML_LINK = "https://mercadolivre.com/sec/abc123"


def product(**changes) -> Product:
    data = dict(id="shopee:1", store="shopee", title="Kit de potes herméticos para cozinha", price=50.0,
                link="https://s.shopee.com.br/abc", category="cozinha", image="https://img/1.jpg", rating=4.9,
                sales=1000, commission=0.12)
    return Product(**{**data, **changes})


@pytest.fixture
def db():
    database = Database(":memory:")
    yield database
    database.close()


class FakeTelegram:
    def __init__(self, fail=None, updates=()):
        self.fail, self.updates, self.posts, self.texts = fail, updates, [], []

    def call(self, method, **params):
        return {"username": "bot"} if method == "getMe" else self.updates

    def publish(self, chat, html, image=""):
        if self.fail:
            raise self.fail
        self.posts.append((chat, html))

    def send_text(self, chat, text, **_):
        self.texts.append((chat, text))


# --- pontuação ---

def test_perfect_offer_scores_100():
    assert score_product(product(), [100.0] * 7, 7).total == 100


def test_missing_data_redistributes_weight():
    p = product(rating=None, sales=None, commission=None)
    result = score_product(p, [], 7)
    assert set(result.parts) == {"relevância", "qualidade"} and result.total == 100


def test_unverified_discount_weighs_less():
    p = product(claimed_discount=0)
    assert score_product(p, [], 7).total == pytest.approx(75 / 85 * 100, abs=0.1)
    assert score_product(p, [50.0] * 7, 7).total == 75


def test_real_discount_needs_history_and_ignores_spikes():
    assert real_discount(50, [100.0] * 6, 7) is None
    assert real_discount(100, [100.0] * 6 + [500.0], 7) == 0
    assert real_discount(50, [100.0] * 7, 7) == 50


def test_poor_offer_scores_low():
    p = product(rating=3.5, sales=0, commission=0.01, image="")
    assert score_product(p, [50.0] * 7, 7).total < 30


# --- banco e deduplicação ---

def test_history_excludes_today_and_keeps_one_price_per_day(db):
    db.save_product(product(price=90), NOW - timedelta(days=1))
    db.save_product(product(price=80), NOW - timedelta(days=1))
    db.save_product(product(price=50), NOW)
    assert db.past_prices("shopee:1", NOW, 30) == [80]


@pytest.mark.parametrize("days, price, blocked", [(6, 50, True), (6, 46, True), (6, 45, False), (7, 50, False)])
def test_repeat_rule(db, days, price, blocked):
    db.add_post(product(price=50), "telegram", NOW - timedelta(days=days), 90)
    reason = offer_block(product(price=price), Score(90, {}, None), db, "telegram", NOW, Config())
    assert (reason == "publicado recentemente") is blocked


def test_test_channel_does_not_block_production(db):
    db.add_post(product(), "telegram-teste", NOW, 90)
    assert not offer_block(product(), Score(90, {}, None), db, "telegram", NOW, Config())
    assert db.posts_today("telegram", NOW) == 0


def test_min_score_and_min_discount(db):
    check = lambda score: offer_block(product(), score, db, "telegram", NOW, Config())
    assert check(Score(69.9, {}, None)) and not check(Score(70, {}, None))
    assert check(Score(90, {}, 19.9)) and not check(Score(90, {}, 20.0))


@pytest.mark.parametrize("claimed, real, ok", [
    (0, None, False), (19.9, None, False), (20, None, True), (60, 5.0, False), (0, 25.0, True)])
def test_claimed_discount_counts_only_without_history(db, claimed, real, ok):
    reason = offer_block(product(claimed_discount=claimed), Score(90, {}, real), db, "telegram", NOW, Config())
    assert (reason == "") is ok


def test_exact_minimum_discount_is_not_lost_to_rounding():
    assert real_discount(39.92, [49.90] * 7, 7) == 20
    assert manual.build(ML_LINK, "Pote", 39.92, "cozinha", NOW, previous_price=49.90).claimed_discount == 20


@pytest.mark.parametrize("changes, blocked", [
    ({"title": "ORGANIZADOR gaveta, bambu"}, True), ({"title": "Organizador Gaveta Acrílico"}, False),
    ({"store": "mercadolivre"}, False), ({"price": 45}, False)])
def test_same_title_with_another_link_is_a_repeat(db, changes, blocked):
    first = product(id="shopee:link1", title="Organizador Gaveta Bambu")
    db.save_product(first, NOW)
    db.add_post(first, "telegram", NOW, 90)
    other = product(**{"id": "shopee:link2", "title": first.title, **changes})
    reason = offer_block(other, Score(90, {}, None), db, "telegram", NOW + timedelta(days=1), Config())
    assert (reason == "publicado recentemente") is blocked


def test_check_finds_broken_database(tmp_path):
    path = tmp_path / "x.db"
    database = Database(path)
    for number in range(300):
        database.save_product(product(id=f"shopee:{number}"), NOW)
    database.close()
    good = path.read_bytes()
    assert check(path) == ""
    path.write_bytes(good[:len(good) // 2])
    assert check(path)
    path.write_bytes(b"")
    assert "faltam tabelas" in check(path)
    assert check(tmp_path / "nada.db") and not (tmp_path / "nada.db").exists()


def test_old_database_gains_new_columns(tmp_path):
    path = tmp_path / "x.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE manual_offers (link TEXT PRIMARY KEY, title TEXT NOT NULL, price REAL NOT NULL, "
                 "category TEXT NOT NULL, rating REAL, checked_at TEXT NOT NULL)")
    conn.execute("INSERT INTO manual_offers VALUES (?,?,?,?,?,?)",
                 (ML_LINK, "Pote", 40, "cozinha", 4.8, NOW.isoformat()))
    conn.commit()
    conn.close()
    for open_database in (Database.in_memory_copy, Database, Database):
        database = open_database(path)
        assert [p.title for p in manual.collect_telegram(database, NOW, Config())] == ["Pote"]
        database.close()


# --- janela e limite diário ---

@pytest.mark.parametrize("hour, minute, ok", [(7, 59, False), (8, 0, True), (21, 59, True), (22, 0, False)])
def test_window(hour, minute, ok):
    assert in_window(NOW.replace(hour=hour, minute=minute), Config()) is ok


def test_window_converts_from_utc():
    assert in_window(datetime.fromisoformat("2026-12-22T11:00:00+00:00"), Config())
    assert not in_window(datetime.fromisoformat("2026-12-22T10:59:00+00:00"), Config())


def simulate_day(db, start_hour=8):
    posted = []
    now = NOW.replace(hour=start_hour, minute=7)
    while now.day == NOW.day:
        if not timing_block(db, "telegram", now, Config()):
            db.add_post(product(), "telegram", now, 90)
            posted.append(now)
        now += timedelta(minutes=30)
    return posted


def test_full_day_posts_eight_spread_out(db):
    posted = simulate_day(db)
    assert len(posted) == 8
    assert posted[-1].hour >= 20
    assert min(b - a for a, b in zip(posted, posted[1:])) >= timedelta(minutes=90)


def test_late_start_does_not_burst(db):
    posted = simulate_day(db, start_hour=16)
    assert len(posted) <= 8
    assert min(b - a for a, b in zip(posted, posted[1:])) >= timedelta(minutes=52)


def test_daily_limit_resets_next_day(db):
    for _ in range(8):
        db.add_post(product(), "telegram", NOW, 90)
    assert timing_block(db, "telegram", NOW, Config()) == "limite diário atingido"
    assert db.posts_today("telegram", NOW + timedelta(days=1)) == 0


# --- filtros ---

@pytest.mark.parametrize("price, ok", [(14.99, False), (15, True), (300, True), (300.01, False)])
def test_price_range(price, ok):
    assert (basic_block(product(price=price), Config()) == "") is ok


def test_categories():
    assert classify("Pote Hermético 1L") == "cozinha"
    assert classify("Organizadores de gaveta") == "organização"
    assert classify("Fone de ouvido bluetooth") == ""
    assert basic_block(product(category=""), Config())


def test_excluded_term_matches_whole_words():
    assert is_excluded("Faca Elétrica Inox", ["faca eletrica"])
    assert not is_excluded("Facas de mesa", ["faca"])


# --- textos ---

def test_messages_have_notice_price_and_link():
    p = product(price=1234.5)
    for text in (writer.telegram_html(p, Score(90, {}, None), "Frase."),
                 writer.whatsapp_text(p, Score(90, {}, None), "Frase.")):
        assert "Link de afiliado. Preço e disponibilidade sujeitos a alterações." in text
        assert "R$ 1.234,50" in text and p.link in text
        assert "%" not in text


def test_discount_shown_only_when_real():
    text = writer.telegram_html(product(claimed_discount=60), Score(90, {}, 25.0), "Frase.")
    assert "25% abaixo" in text and "60%" not in text


def test_formatting_is_escaped():
    p = product(title="Pote <1L> & *tampa*", link="https://s.shopee.com.br/a?x=1&y=2")
    html = writer.telegram_html(p, Score(90, {}, None), "Frase.")
    assert "<b>Pote &lt;1L&gt; &amp; *tampa*</b>" in html and "x=1&amp;y=2" in html
    assert "*Pote <1L> & tampa*" in writer.whatsapp_text(p, Score(90, {}, None), "Frase.")


def test_long_message_fits_caption():
    html = writer.telegram_html(product(title="a" * 500), Score(90, {}, 20.0), "b" * 140)
    assert len(html) < tg.CAPTION_LIMIT


@pytest.mark.parametrize("answer", ["Só hoje por R$ 10!", "", "Veja em https://golpe.com agora"])
def test_gemini_bad_answer_falls_back(monkeypatch, answer):
    class Response:
        raise_for_status = staticmethod(lambda: None)
        json = staticmethod(lambda: {"steps": [{"content": [{"type": "text", "text": answer}]}]})
    monkeypatch.setattr(writer.requests, "post", lambda *a, **k: Response)
    cfg = Config(gemini_enabled=True, gemini_key="x")
    assert writer.opening(product(), cfg) == writer.template_phrase(product())


# --- coletores ---

def test_shopee_node():
    p = shopee.parse_node({"itemId": 9, "productName": "Panela", "offerLink": "https://s.shopee.com.br/x",
                           "imageUrl": "", "priceMin": "49.9", "priceMax": "59.9", "priceDiscountRate": 30,
                           "commissionRate": "0.0123", "sales": 5, "ratingStar": "4.7"})
    assert (p.id, p.price, p.commission, p.rating, p.price_varies) == ("shopee:9", 49.9, 0.0123, 4.7, True)


@pytest.mark.parametrize("link", [
    "https://shopee.com.br/Pote-i.123.456", "https://shopee.com.br/product/123/456",
    "https://produto.mercadolivre.com.br/MLB-123-pote", "https://www.mercadolivre.com.br/pote/p/MLB123",
    "https://golpe.com/shopee.com.br", "https://falsashopee.com.br/x", "http://s.shopee.com.br/x"])
def test_rejects_non_affiliate_links(link):
    with pytest.raises(manual.InvalidOffer):
        manual.require_affiliate(link)


def test_accepts_affiliate_links():
    assert manual.require_affiliate(ML_LINK) == "mercadolivre"
    assert manual.require_affiliate("https://s.shopee.com.br/abc") == "shopee"
    assert manual.require_affiliate("https://www.mercadolivre.com.br/pote/p/MLB1?matt_tool=9") == "mercadolivre"


@pytest.mark.parametrize("text, value", [("1.299,90", 1299.9), ("R$ 49,90", 49.9), ("49.90", 49.9), ("1.299", 1299)])
def test_parse_number(text, value):
    assert manual.parse_number(text) == value


def test_csv_skips_bad_and_stale_rows(tmp_path):
    path = tmp_path / "links.csv"
    path.write_text("link,titulo,preco,categoria,conferido_em\n"
                    f'{ML_LINK},Pote hermético,"39,90",Cozinha,2026-12-22 10:00\n'
                    f'{ML_LINK}2,Pote velho,"39,90",cozinha,2026-12-20 10:00\n'
                    f'{ML_LINK}3,Pote sem data,"39,90",cozinha,\n'
                    f'{ML_LINK}4,Pote,abc,cozinha,2026-12-22 10:00\n', encoding="utf-8")
    assert [p.title for p in manual.collect_csv(path, None, NOW, Config())] == ["Pote hermético"]


def test_one_source_failing_does_not_stop_the_other(db, tmp_path, monkeypatch):
    def boom(*_):
        raise RuntimeError("fora do ar")
    monkeypatch.setattr(shopee, "collect", boom)
    db.add_manual(ML_LINK, "Pote hermético", 40, "cozinha", None, NOW)
    cfg = Config(shopee_app_id="x", shopee_secret="y")
    assert len(main.collect_all(db, cfg, NOW, tmp_path / "nada.csv")) == 1


# --- comandos ---

def test_add_pause_and_resume(db):
    send = lambda text: commands.handle(text, db, Config(), NOW, NOW)
    assert send(f"/add {ML_LINK} | Pote hermético | 39,90").startswith("Adicionado em cozinha")
    assert send("/add https://golpe.com | Pote | 39,90").startswith("Não adicionei")
    assert send("/add só isso").startswith("Formato")
    assert len(db.manual_offers()) == 1
    send("/pausar")
    assert db.get_state("paused")
    send("/retomar")
    assert not db.get_state("paused")


def test_add_with_all_fields(db):
    reply = commands.handle(f"/add {ML_LINK} | Pote hermético de vidro | 40 | cozinha | 4,8 | 50 | https://img/1.jpg",
                            db, Config(), NOW, NOW)
    assert "⚠️" not in reply
    [p] = manual.collect_telegram(db, NOW, Config())
    assert (p.price, p.rating, p.claimed_discount, p.image) == (40, 4.8, 20, "https://img/1.jpg")
    assert "%" not in writer.telegram_html(p, score_product(p, [], 7), "Frase.")


@pytest.mark.parametrize("fields, warning", [
    ("40 | cozinha", "Faltou a nota"), ("40 | cozinha | 4,8", "Sem o preço anterior"),
    ("40 | cozinha | 4,8 | 45", "desconto declarado de 11.1%"), ("10 | cozinha | 4,8 | 50", "fora da faixa de preço")])
def test_add_warns_what_is_missing_or_blocking(db, fields, warning):
    reply = commands.handle(f"/add {ML_LINK} | Pote hermético de vidro | {fields}", db, Config(), NOW, NOW)
    assert reply.startswith("Adicionado") and warning in reply


@pytest.mark.parametrize("fields", ["40 | cozinha | 59,90", "40 | cozinha | 4,8 | 30", "40 | cozinha | | | foto.jpg"])
def test_add_refuses_invalid_optional_fields(db, fields):
    reply = commands.handle(f"/add {ML_LINK} | Pote hermético | {fields}", db, Config(), NOW, NOW)
    assert reply.startswith("Não adicionei") and not db.manual_offers()


def test_add_accepts_attached_photo(db):
    message = {"chat": {"id": 1, "type": "private"}, "date": int(NOW.timestamp()),
               "caption": f"/add {ML_LINK} | Pote hermético | 40", "photo": [{"file_id": "p"}, {"file_id": "g"}]}
    telegram = FakeTelegram(updates=[{"update_id": 1, "message": message}])
    assert commands.process(telegram, db, Config(telegram_admin="1"), NOW) == (1, 1)
    assert manual.collect_telegram(db, NOW, Config())[0].image == "g"


def test_only_admin_is_obeyed(db):
    def update(number, chat):
        return {"update_id": number, "message": {"chat": {"id": chat, "type": "private"},
                                                 "text": "/pausar", "date": int(NOW.timestamp())}}
    cfg = Config(telegram_admin="1")
    assert commands.process(FakeTelegram(updates=[update(5, 999)]), db, cfg, NOW) == (1, 0)
    assert not db.get_state("paused") and db.get_state("telegram_offset") == "6"
    assert commands.process(FakeTelegram(updates=[update(6, 1)]), db, cfg, NOW) == (1, 1)
    assert db.get_state("paused")


# --- ciclo completo ---

CFG = dict(telegram_token="t", telegram_channel="@canal", telegram_test_channel="-1001", telegram_admin="1")


def cycle(tmp_path, telegram, mode="producao", now=NOW, **changes):
    path = tmp_path / "x.db"
    database = Database(path)
    database.add_manual(ML_LINK, "Pote hermético para cozinha", 40, "cozinha", 4.9, now)
    database.close()
    main.run(mode, Config(**{**CFG, **changes}), path, tmp_path / "nada.csv", now, telegram)
    database = Database(path)
    count = database.conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
    database.close()
    return count


def test_cycle_publishes_once_and_sends_copy(tmp_path):
    telegram = FakeTelegram()
    assert cycle(tmp_path, telegram) == 1
    assert cycle(tmp_path, telegram, now=NOW + timedelta(hours=3)) == 1  # repetido
    assert [chat for chat, _ in telegram.posts] == ["@canal"]
    assert [chat for chat, _ in telegram.texts] == ["1"] and "*Pote" in telegram.texts[0][1]


def test_kill_switch_and_dry_run_publish_nothing(tmp_path, capsys):
    telegram = FakeTelegram()
    assert cycle(tmp_path, telegram, kill_switch=True) == 0
    assert cycle(tmp_path, telegram, mode="dry-run") == 0
    assert not telegram.posts and not telegram.texts
    assert "Pote hermético" in capsys.readouterr().out


def test_test_mode_uses_test_channel_at_any_hour(tmp_path):
    telegram = FakeTelegram()
    cycle(tmp_path, telegram, mode="teste", now=NOW.replace(hour=23))
    assert [chat for chat, _ in telegram.posts] == ["-1001"]


def test_refused_post_is_forgotten_but_uncertain_is_kept(tmp_path):
    with pytest.raises(tg.TelegramError):
        cycle(tmp_path, FakeTelegram(fail=tg.TelegramError(403, "sem permissão")))
    with pytest.raises(tg.TelegramUncertain):
        assert cycle(tmp_path, FakeTelegram(fail=tg.TelegramUncertain("rede")))
    database = Database(tmp_path / "x.db")
    assert database.posts_today("telegram", NOW) == 1
    database.close()


def test_missing_secrets_stop_production(tmp_path):
    with pytest.raises(SystemExit, match="TELEGRAM_CHANNEL"):
        cycle(tmp_path, None, telegram_channel="")


def test_bad_token_fails_the_run(tmp_path, monkeypatch):
    def refuse(*_):
        raise tg.TelegramError(401, "Unauthorized")
    monkeypatch.setattr(commands, "process", refuse)
    with pytest.raises(SystemExit, match="401"):
        cycle(tmp_path, FakeTelegram())


def test_network_error_does_not_leak_token(monkeypatch):
    def fail(url, **_):
        raise tg.requests.ConnectionError(url)
    monkeypatch.setattr(tg.requests, "post", fail)
    with pytest.raises(tg.TelegramUncertain) as error:
        tg.Telegram("SEGREDO").call("getMe")
    assert "SEGREDO" not in str(error.value) and error.value.__suppress_context__


def test_secrets_not_in_repr():
    assert "SEGREDO" not in repr(Config(telegram_token="SEGREDO", shopee_secret="SEGREDO"))
