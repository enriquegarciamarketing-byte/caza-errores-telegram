"""Pruebas de manual_canal.py (posts a mano de Enrique en @caza_errores → formato del canal) sin red."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import espejo_canales as ec
import manual_canal as mc

# El post tal cual lo subió Enrique el 12/12/2026 y uno del bot (no se toca)
PAGE = """
<div class="tgme_widget_message_wrap"><div class="tgme_widget_message js-widget_message" data-post="caza_errores/900">
<div class="tgme_widget_message_text js-message_text" dir="auto">❗️ #ErrorPrecio (-80%)<br/><br/><b>Algo del bot</b><br/>🛒 <a href="https://www.amazon.es/dp/B0AAAAAAAA?tag=cazaerrorestg-21">amazon.es/dp/B0AAAAAAAA</a><br/><br/>Visto en t.me/caza_errores #Publicidad #ErrorDePrecio</div>
</div></div>
<div class="tgme_widget_message_wrap"><div class="tgme_widget_message js-widget_message" data-post="caza_errores/901">
<div class="tgme_widget_message_text js-message_text" dir="auto">⚡️ ERROR DE PRECIO (-77%)<br/><br/>37,10 € (antes 158,24 €)<br/><br/>🛒<a href="https://link.amazon/B0ihp8Gt5" target="_blank">https://link.amazon/B0ihp8Gt5</a></div>
<a class="tgme_widget_message_link_preview" href="https://link.amazon/B0ihp8Gt5"><i class="link_preview_image" style="background-image:url('https://x/y.jpg')"></i></a>
</div></div>
"""

LINK = "https://www.amazon.es/dp/B0TESTASIN?tag=cazaerrorestg-21"


class FakeTG:
    def __init__(self, falla_editar=False):
        self.calls = []
        self.falla_editar = falla_editar

    def call(self, method, params):
        self.calls.append((method, params))
        if method == "editMessageText" and self.falla_editar:
            raise RuntimeError("Telegram editMessageText: message can't be edited")
        return {"message_id": 999}

    def send_photo(self, chat, card, caption, extra=None):
        self.calls.append(("sendPhoto", {"chat_id": chat, "caption": caption}))
        return {"message_id": 1000}


class FakeAPI:
    def get_item(self, asin, condition=None):
        return {"title": "Xiaomi Robot Aspirador S20+ con estación de vaciado, Negro", "price": 89.99,
                "saving_basis": 199.99, "in_stock": True, "image": "https://m.media-amazon.com/images/I/x.jpg"}


class Precios(unittest.TestCase):
    def test_su_formato(self):
        self.assertEqual(mc.precios("⚡️ ERROR DE PRECIO (-77%)\n\n37,10 € (antes 158,24 €)"),
                         {"current": 37.10, "reference": 158.24, "ref_label": "recomendado"})

    def test_otras_formas(self):
        self.assertEqual(mc.precios("Antes: 1.299,00€ ahora 499€")["current"], 499.0)
        self.assertEqual(mc.precios("Antes: 1.299,00€ ahora 499€")["reference"], 1299.0)
        self.assertEqual(mc.precios("19.99€ (PVP 49.99€)")["reference"], 49.99)
        self.assertEqual(mc.precios("solo 1.299€")["current"], 1299.0)
        self.assertIsNone(mc.precios("⚡️ ERROR DE PRECIO 🛒 https://link.amazon/x"))
        self.assertIsNone(mc.precios("12,50€")["reference"])

    def test_tipo(self):
        self.assertEqual(mc.tipo_post("Segunda mano como nuevo 99€"), "warehouse")
        self.assertEqual(mc.tipo_post("Zapatillas talla 42"), "ropa")
        self.assertEqual(mc.tipo_post("ERROR DE PRECIO"), "general")


class Detectar(unittest.TestCase):
    def test_solo_los_suyos(self):
        posts = ec.parse_canal(PAGE)
        self.assertFalse(mc.es_a_mano(posts[0], set()))      # del bot (pie «Visto en»)
        self.assertTrue(mc.es_a_mano(posts[1], set()))       # el suyo
        self.assertFalse(mc.es_a_mano(posts[1], {901}))      # ya rehecho
        self.assertIsNone(posts[1]["foto"])                  # la vista previa del enlace no es foto


class Rehacer(unittest.TestCase):
    def _run(self, tg, privado=False, seco=False, primera=False):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "card.jpg").write_bytes(b"x")
            state = {"ultimo": {}, "publicados": []}
            if not primera:
                state["propios"] = {"ultimo": 899}
            with mock.patch.object(ec, "STATE", tmp / "espejo.json"), \
                 mock.patch("premium_manual.STATE", tmp / "manual.json"), \
                 mock.patch("premium_manual.OUT", tmp / "out"), \
                 mock.patch("premium_manual.photo_for", lambda spec, name: tmp / "foto.jpg"), \
                 mock.patch("premium_manual.clean_link", lambda raw, *a, **k: LINK), \
                 mock.patch("tarjeta_premium.crear_tarjeta", lambda *a, **k: self.tarjetas.append(a) or tmp / "card.jpg"), \
                 mock.patch.object(ec, "leer_canal", lambda c: ec.parse_canal(PAGE)), \
                 mock.patch.object(ec, "reventa", lambda *a, **k: {"precio": 90.0, "beneficio": 53.0, "roi": 143, "fuente": "x"}), \
                 mock.patch("imagen_publica.subir", lambda *a, **k: "https://raw.githubusercontent.com/r/imagenes/c.jpg"), \
                 mock.patch("aviso_x.avisar", lambda *a, **k: self.tweets.append(a)), \
                 mock.patch("botones_premium._fila_votos", lambda mid: [{"text": "🦅 Cazado", "callback_data": "v"}]), \
                 mock.patch.dict(os.environ, {"ADMIN_CHAT_ID": "123", "TELEGRAM_BOT_TOKEN": "t"}):
                mc.vuelta(FakeAPI(), tg, state, privado, seco)
                import premium_manual
                return state, premium_manual.load_state()

    def setUp(self):
        self.tarjetas, self.tweets = [], []

    def test_edita_el_mismo_mensaje(self):
        tg = FakeTG()
        state, manual = self._run(tg)
        edits = [p for m, p in tg.calls if m == "editMessageText"]
        self.assertEqual(len(edits), 1)
        e = edits[0]
        self.assertEqual(e["message_id"], 901)
        self.assertEqual(e["chat_id"], ec.PREMIUM)
        # sus precios, no los de la API
        self.assertIn("💶 Precio: 37,10€", e["text"])
        self.assertIn("❗️ #ErrorPrecio", e["text"])
        self.assertIn("(-77%)", e["text"])
        self.assertIn("ROI +143%", e["text"])
        self.assertIn("Visto en t.me/caza_errores", e["text"])
        self.assertIn(LINK, e["text"])
        self.assertEqual(e["link_preview_options"]["url"], "https://raw.githubusercontent.com/r/imagenes/c.jpg")
        botones = e["reply_markup"]["inline_keyboard"]
        self.assertEqual(botones[0][0]["url"], LINK)
        self.assertEqual(self.tarjetas[0][1:3], (158.24, 37.10))
        self.assertEqual(manual["posts"][-1]["message_id"], 901)
        self.assertEqual(state["propios"]["ultimo"], 901)
        self.assertIn(901, state["propios"]["hechos"])
        self.assertEqual(len(self.tweets), 1)
        # el del bot (900) no se toca
        self.assertFalse(any(p.get("message_id") == 900 for _, p in tg.calls))

    def test_sin_permiso_avisa_y_no_publica(self):
        tg = FakeTG(falla_editar=True)
        state, manual = self._run(tg)
        metodos = [m for m, _ in tg.calls]
        self.assertNotIn("deleteMessage", metodos)
        self.assertFalse(any(m == "sendMessage" and p.get("chat_id") == ec.PREMIUM for m, p in tg.calls))
        self.assertTrue(any(str(p.get("chat_id")) == "123" for m, p in tg.calls))  # aviso a tu privado
        self.assertEqual(manual.get("posts", []), [])

    def test_post_con_foto_se_edita_con_texto_encima(self):
        global PAGE
        antes = PAGE
        PAGE = PAGE.replace('<div class="tgme_widget_message_text js-message_text" dir="auto">⚡️',
                            '<a class="tgme_widget_message_photo_wrap" style="background-image:url(\'https://cdn/f.jpg\')"></a>'
                            '<div class="tgme_widget_message_text js-message_text" dir="auto">⚡️')
        medios = []
        try:
            tg = FakeTG()
            with mock.patch("premium_manual.edit_media", lambda *a, **k: medios.append(a)):
                _, manual = self._run(tg)
        finally:
            PAGE = antes
        self.assertEqual([m for m, _ in tg.calls if m in ("sendMessage", "deleteMessage", "editMessageText")], [])
        self.assertEqual(medios[0][2], 901)
        self.assertEqual(medios[0][6], {"texto_arriba": True})
        self.assertEqual(manual["posts"][-1]["message_id"], 901)
        self.assertTrue(manual["posts"][-1]["texto_arriba"])

    def test_privado_no_toca_el_canal(self):
        tg = FakeTG()
        self._run(tg, privado=True)
        self.assertFalse(any(m in ("editMessageText", "deleteMessage") for m, _ in tg.calls))
        self.assertTrue(any(str(p.get("chat_id")) == "123" for _, p in tg.calls))

    def test_primera_vez_no_toca_lo_antiguo(self):
        tg = FakeTG()
        state, _ = self._run(tg, primera=True)
        self.assertEqual(tg.calls, [])
        self.assertEqual(state["propios"]["ultimo"], 901)


if __name__ == "__main__":
    unittest.main()
