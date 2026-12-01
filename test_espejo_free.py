"""Vigía Caza Chollos (espejo_free.py) y cabecera nueva del canal free (30/11/2026)."""
from __future__ import annotations

import io
import urllib.error
from datetime import datetime, timezone
from email.message import Message

import pytest

import canal_nube as cn
import espejo_free as ef

PAGE = """
<div class="tgme_widget_message" data-post="canalninja/184591">
 <div class="tgme_widget_message_text js-message_text" dir="auto">🇪🇸 <a href="?q=%23Amazon">#Amazon</a><br/>
 Juego magnético 117 piezas<br/>💰 19,9€ (PVP: 39,9€)<br/>Vendido y enviado por Amazon.</div>
 <a href="https://img.michollo.com/deals/Q6UA.png">x</a>
 <a href="https://photo.michollo.to/1TyY9">foto</a>
 <a href="https://michollo.to/4Q1wK">Ver chollo</a>
 <a href="https://t.me/canaldescuentos">canal</a>
 <a href="https://app.michollo.com/">app</a>
 <time datetime="2026-11-30T16:55:00+00:00" class="time">16:55</time>
</div>
<div class="tgme_widget_message" data-post="canalninja/184592">
 <div class="tgme_widget_message_text js-message_text" dir="auto">🇪🇸 <a href="?q=%23Lidl">#Lidl</a><br/>Lijadora</div>
 <a href="https://n.michollo.to/pwCQF/c/CYBER50">cupón</a>
 <a href="https://n.michollo.to/pwCQF">Ver</a>
 <time datetime="2026-11-30T17:15:00+00:00" class="time">17:15</time>
</div>
"""


def test_parse_y_deteccion_amazon():
    posts = ef.parse_canal(PAGE)
    assert [p["id"] for p in posts] == [184591, 184592]
    amazon, lidl = posts
    assert ef.es_amazon(amazon) and not ef.es_amazon(lidl)
    assert amazon["fecha"] == datetime(2026, 11, 30, 16, 55, tzinfo=timezone.utc).timestamp()
    # solo el enlace del chollo: fuera fotos, Telegram, la app y los cupones
    assert ef.enlaces_chollo(amazon) == ["https://michollo.to/4Q1wK"]
    assert ef.enlaces_chollo(lidl) == ["https://n.michollo.to/pwCQF"]


def test_chollometro_y_amazon_de_otro_pais():
    post = {"texto": "#Amazon #Corsair\nCorsair RM1000e 79,94€",
            "enlaces": ["https://s.chollo.to/um5y6I.png", "https://chollo.to/qa3yb",
                        "https://www.chollometro.com/ofertas/chollo-2097593?utm_source=telegram"]}
    assert ef.es_amazon(post)
    assert ef.enlaces_chollo(post) == ["https://chollo.to/qa3yb"]
    assert ef.es_otra_tienda({"texto": "#AmazonAlemania Lego"})
    assert not ef.es_otra_tienda(post)


class _Resp(io.BytesIO):
    def __init__(self, body: str, url: str):
        super().__init__(body.encode())
        self._url = url

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    """Cada URL: ('redir', destino) | ('html', cuerpo)."""

    def __init__(self, mapa):
        self.mapa = mapa

    def open(self, req, timeout=15):
        url = req.full_url
        kind, value = self.mapa[url]
        if kind == "redir":
            headers = Message()
            headers["Location"] = value
            raise urllib.error.HTTPError(url, 302, "Found", headers, None)
        return _Resp(value, url)


def test_resolver_redirecciones_y_pagina_intermedia():
    opener = FakeOpener({
        "https://michollo.to/4Q1wK": ("redir", "https://www.michollo.com/go/123"),
        "https://www.michollo.com/go/123": ("html", '<script>window.location.replace("https:\\/\\/www.amazon.es\\/dp\\/B0ABCDEF12?tag=otro-21&ascsubtag=x")</script>'),
    })
    assert ef.resolver("https://michollo.to/4Q1wK", opener=opener).startswith("https://www.amazon.es/dp/B0ABCDEF12")
    opener = FakeOpener({"https://chollo.to/qa3yb": ("redir", "https://www.amazon.de/dp/B0ABCDEF12")})
    assert ef.resolver("https://chollo.to/qa3yb", opener=opener) is None  # Amazon de otro país: fuera


class FakeAPI:
    def __init__(self, item):
        self.item = item

    def get_item(self, asin):
        return {"asin": asin, **self.item}


ITEM = {"title": "Juego de construcción magnético 117 piezas con tren eléctrico", "price": 19.9,
        "saving_basis": 35.5, "in_stock": True, "image": "https://m.media-amazon.com/images/I/x.jpg"}


def _post():
    return {"canal": "canalninja", "id": 184591, "texto": "#Amazon Juego magnético",
            "enlaces": ["https://michollo.to/4Q1wK"], "fecha": None}


def test_seco_formato_cabecera_nueva():
    resolve = lambda url: "https://www.amazon.es/dp/B0ABCDEF12?tag=otro-21"
    res = ef.procesar(_post(), FakeAPI(ITEM), None, {"ultimo": {}}, dict(ef.DEFAULTS), False, True, resolve)
    assert res.startswith("[seco] publicaría B0ABCDEF12")
    assert "💎 <b>#CHOLLO #AMAZON (-44%)</b>" in res
    assert "tag=cazachollos0c-21" in res and "otro-21" not in res


def test_descartes_por_precio_de_amazon():
    resolve = lambda url: "https://www.amazon.es/dp/B0ABCDEF12"
    conf = dict(ef.DEFAULTS)
    flojo = ef.procesar(_post(), FakeAPI({**ITEM, "saving_basis": 21.0}), None, {}, conf, False, True, resolve)
    assert "solo -5%" in flojo
    sin_pvp = ef.procesar(_post(), FakeAPI({**ITEM, "saving_basis": None}), None, {}, conf, False, True, resolve)
    assert "no tiene precio tachado" in sin_pvp
    agotado = ef.procesar(_post(), FakeAPI({**ITEM, "in_stock": False}), None, {}, conf, False, True, resolve)
    assert "agotado" in agotado
    funko = {**_post(), "texto": "#Amazon Funko Pop Goku"}
    assert ef.procesar(funko, FakeAPI(ITEM), None, {}, conf, False, True, resolve).startswith("vetado")
    lidl = {**_post(), "texto": "#Lidl lijadora"}
    assert ef.procesar(lidl, FakeAPI(ITEM), None, {}, conf, False, True, resolve) == "no es de Amazon.es"


def test_publica_en_el_canal_y_lo_apunta(tmp_path, monkeypatch):
    monkeypatch.setattr(cn, "STATE_PATH", tmp_path / "canal_nube.json")
    monkeypatch.setattr(ef, "STATE", tmp_path / "espejo_free.json")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    enviados = []
    monkeypatch.setattr(cn, "publish", lambda tg, target, deal, rules, caption, url, log=print:
                        enviados.append((target, caption, url)) or {"message_id": 77})
    monkeypatch.setattr(cn, "send_x_draft", lambda *a, **k: None)
    monkeypatch.setattr(cn, "mirror_whatsapp", lambda *a, **k: False)
    now = datetime(2026, 11, 30, 17, 0, tzinfo=timezone.utc)  # 18:00 en Madrid, canal abierto
    resolve = lambda url: "https://www.amazon.es/dp/B0ABCDEF12"
    state = {"ultimo": {}, "publicados": []}
    res = ef.procesar(_post(), FakeAPI(ITEM), object(), state, dict(ef.DEFAULTS), False, False, resolve, now)
    assert res.startswith("PUBLICADO B0ABCDEF12")
    target, caption, url = enviados[0]
    assert target == "@cazachollos_com" and url == "https://www.amazon.es/dp/B0ABCDEF12?tag=cazachollos0c-21"
    post = cn.load_json(cn.STATE_PATH, {})["posts"][-1]
    assert post["espejo"] == "canalninja" and post["message_id"] == 77
    # el mismo producto no vuelve a salir, ni aunque lo publique otro canal
    otra = {**_post(), "canal": "Chollos", "id": 5}
    assert "ya lo publicó el vigía hoy" in ef.procesar(otra, FakeAPI(ITEM), object(), state, dict(ef.DEFAULTS),
                                                        False, False, resolve, now)


def test_ritmo_y_cupo_del_escaner(tmp_path):
    rules = cn.rules_from(cn.load_json(cn.CONFIG_PATH, {}))
    now = datetime(2026, 11, 30, 17, 0, tzinfo=timezone.utc)
    conf = dict(ef.DEFAULTS)
    reciente = {"posts": [{"t": int(now.timestamp()) - 60, "espejo": "canalninja"}]}
    assert "min desde el anterior" in ef.motivo_ritmo(cn, reciente, now, rules, conf)
    noche = datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc)
    assert "silencio" in ef.motivo_ritmo(cn, {"posts": []}, noche, rules, conf)
    # los del vigía no gastan el cupo por hora del escáner
    muchos = {"posts": [{"t": int(now.timestamp()) - 60 * i, "espejo": "x"} for i in range(1, 6)]}
    assert cn.quota_reason(muchos, now, rules) == ""


@pytest.mark.parametrize("discount,expected", [
    (44, "💎 <b>#CHOLLO #AMAZON (-44%)</b>"),
    (60, "🔥 <b>#CHOLLAZO #AMAZON (-60%)</b>"),
])
def test_cabecera_del_canal(discount, expected):
    rules = cn.rules_from(cn.load_json(cn.CONFIG_PATH, {}))
    deal = {"asin": "B0ABCDEF12", "title": "Robot aspirador", "price": 56.0, "reference": 100.0,
            "discount": discount, "ref_kind": "pvp", "drop_30": 0.0, "seen_ts": 0, "seen_hhmm": "10:00"}
    assert cn.build_caption(deal, "https://www.amazon.es/dp/B0ABCDEF12?tag=cazachollos0c-21", rules) \
        .startswith(expected + "\n")


def test_morralla_fuera():
    resolve = lambda url: "https://www.amazon.es/dp/B0ABCDEF12"
    barato = {**ITEM, "title": "Esselte Separadores de plástico", "price": 1.2, "saving_basis": 4.99}
    res = ef.procesar(_post(), FakeAPI(barato), None, {}, dict(ef.DEFAULTS), False, True, resolve)
    assert "muy barato" in res


def test_texto_encima_de_la_foto(tmp_path, monkeypatch):
    """30/11/2026: como Chollometro, el texto arriba y la foto grande debajo en el mismo mensaje."""
    rules = cn.rules_from(cn.load_json(cn.CONFIG_PATH, {}))
    assert rules.get("texto_encima_foto") is True
    foto = tmp_path / "f.jpg"
    foto.write_bytes(b"x")
    monkeypatch.setattr(cn, "framed_photo", lambda *a, **k: foto)
    enviado = {}

    class TG:
        def send_photo(self, chat, image, caption, extra=None):
            enviado.update(extra or {})
            return {"message_id": 9}

    deal = {"asin": "B0ABCDEF12", "title": "Robot", "price": 56.0, "reference": 100.0, "discount": 44,
            "image": "https://m.media-amazon.com/images/I/x.jpg", "ref_kind": "pvp", "drop_30": 0.0}
    msg = cn.publish(TG(), "@cazachollos_com", deal, rules, "texto",
                     "https://www.amazon.es/dp/B0ABCDEF12?tag=cazachollos0c-21")
    assert enviado["show_caption_above_media"] is True and msg["texto_arriba"] is True
    assert enviado["reply_markup"]["inline_keyboard"][0][0]["text"] == "🛒 Comprar en Amazon"


def test_imagen_dentro_del_texto(tmp_path, monkeypatch):
    """30/11/2026: como Chollometro, la imagen va dentro del texto (vista previa grande debajo)."""
    import imagen_publica
    rules = cn.rules_from(cn.load_json(cn.CONFIG_PATH, {}))
    assert rules.get("imagen_en_texto") is True
    foto = tmp_path / "f.jpg"
    foto.write_bytes(b"x")
    monkeypatch.setattr(cn, "framed_photo", lambda *a, **k: foto)
    monkeypatch.setattr(imagen_publica, "subir", lambda path, nombre="", log=print: "https://raw.example/img.jpg")
    llamadas = []

    class TG:
        def call(self, method, params):
            llamadas.append((method, params))
            return {"message_id": 11}

    deal = {"asin": "B0ABCDEF12", "title": "Robot", "price": 56.0, "reference": 100.0, "discount": 44,
            "image": "https://m.media-amazon.com/images/I/x.jpg", "ref_kind": "pvp", "drop_30": 0.0}
    msg = cn.publish(TG(), "@cazachollos_com", deal, rules, "💎 <b>#CHOLLO</b>",
                     "https://www.amazon.es/dp/B0ABCDEF12?tag=cazachollos0c-21")
    method, params = llamadas[0]
    assert method == "sendMessage" and msg["vista_previa"] == "https://raw.example/img.jpg"
    assert params["text"].startswith('<a href="https://raw.example/img.jpg">​</a>💎')
    assert params["link_preview_options"] == {"url": "https://raw.example/img.jpg", "prefer_large_media": True,
                                              "show_above_text": False}
    # al marcarlo AGOTADO se edita como texto, con la misma imagen dentro
    cn.edit_post_caption(TG(), {"chat": "@c", "message_id": 11, "vista_previa": msg["vista_previa"]}, "AGOTADO", None)
    assert llamadas[-1][0] == "editMessageText" and "AGOTADO" in llamadas[-1][1]["text"]


def test_sin_token_sale_como_foto(tmp_path, monkeypatch):
    import imagen_publica
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    foto = tmp_path / "f.jpg"
    foto.write_bytes(b"x")
    assert imagen_publica.subir(foto) is None


def test_cupon_de_amazon_precio_final_y_una_linea():
    """30/11/2026: con cupón, el precio del post es el final y sale solo «🎟️ Aplica el cupón de X€»."""
    resolve = lambda url: "https://www.amazon.es/dp/B0ABCDEF12?tag=otro-21"
    post = _post()
    post["texto"] += "\nEnviado por Amazon.✅Aplicar cupón de 5€ 🛡"
    res = ef.procesar(post, FakeAPI(ITEM), None, {"ultimo": {}}, dict(ef.DEFAULTS), False, True, resolve)
    final = cn.price_tag(ITEM["price"] - 5)
    assert f"💶 PRECIO: <b>{final}</b>" in res
    assert "🎟️ Aplica el cupón de 5€" in res


def test_cabecera_reacondicionado():
    """01/12/2026: la segunda mano sale en Caza Chollos con #REACONDICIONADO en vez de #AMAZON."""
    import canal_nube as cn
    rules = cn.rules_from(cn.load_json(cn.CONFIG_PATH, {}))
    deal = {"discount": 44.0, "drop_30": 0.0, "tag_cabecera": "#REACONDICIONADO"}
    assert "#REACONDICIONADO (-44%)" in cn.header_line(deal, rules)
    assert "#AMAZON" not in cn.header_line(deal, rules)
    assert "#AMAZON (-44%)" in cn.header_line({"discount": 44.0, "drop_30": 0.0}, rules)


def test_cola_por_ritmo():
    """01/12/2026: lo que no cabe por ritmo espera turno; caduca a los max_antiguedad_min."""
    from unittest import mock
    from datetime import datetime, timezone
    import espejo_free as ef
    conf = dict(ef.DEFAULTS)
    cola = []
    post = {"canal": "hotdealsspain", "id": 354, "texto": "x"}
    now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    llamadas = []

    def falso(asin, p, *a, cola=None, **k):
        llamadas.append(asin)
        return f"{asin}: menos de 3 min desde el anterior del vigía" if len(llamadas) == 1 else f"PUBLICADO {asin}"
    cola.append({"asin": "B0AAAAAAAA", "segunda": False, "t": int(now.timestamp()), "post": post})
    cola.append({"asin": "B0BBBBBBBB", "segunda": False, "t": int(now.timestamp()) - 3 * 3600, "post": post})
    with mock.patch.object(ef, "publicar_asin", side_effect=falso):
        ef.vaciar_cola(cola, None, None, {}, conf, log_=lambda m: None, now=now)
        assert [c["asin"] for c in cola] == ["B0AAAAAAAA"]  # el viejo caduca, el otro sigue esperando
        ef.vaciar_cola(cola, None, None, {}, conf, log_=lambda m: None, now=now)
        assert cola == []
