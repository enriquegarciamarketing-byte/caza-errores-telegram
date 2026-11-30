"""Posts con la imagen dentro del texto, como Chollometro (30/11/2026): premium manual, vigía y sello AGOTADO."""
from __future__ import annotations

import imagen_publica
import premium_vigilar as pv

IMG = "https://raw.githubusercontent.com/x/y/imagenes/img/202611/B0ABCDEF12-abc.jpg"


def _fwd():
    texto = "​💎 #Chollo · -50%\n\nRobot aspirador\n\n💸 49,99€ 99,99€\n\n🛒 amazon.es/dp/B0ABCDEF12"
    return {"forward_origin": {"type": "channel", "chat": {"id": int(pv.PREMIUM)}, "date": 1},
            "text": texto,
            "entities": [{"type": "text_link", "offset": 0, "length": 1, "url": IMG},
                         {"type": "text_link", "offset": len(texto) - 22, "length": 22,
                          "url": "https://www.amazon.es/dp/B0ABCDEF12?tag=cazachollos0c-21"}],
            "link_preview_options": {"url": IMG},
            "reply_markup": {"inline_keyboard": [[{"text": "🛒 Comprar en Amazon",
                                                   "url": "https://www.amazon.es/dp/B0ABCDEF12?tag=cazachollos0c-21"}],
                                                 [{"text": "📢 Únete a Caza Chollos", "url": "https://t.me/cazachollos_com"}]]}}


def test_vigilancia_reconoce_los_posts_con_imagen_dentro():
    info = pv.register(500, _fwd())
    assert info["tipo"] == "tarjeta" and info["asin"] == "B0ABCDEF12" and info["precio"] == 49.99
    assert pv.preview_url(_fwd()) == IMG


def test_sello_agotado_cambia_la_imagen_del_texto(monkeypatch):
    llamadas = []

    class TG:
        def call(self, method, params):
            llamadas.append((method, params))
            return {}

    monkeypatch.setattr(imagen_publica, "subir", lambda path, nombre="", log=print: IMG.replace("abc", "agotado"))
    assert pv.sellar_vista_previa(TG(), _fwd(), 500, IMG, b"jpeg", "agotado")
    method, params = llamadas[-1]
    assert method == "editMessageText"
    assert params["link_preview_options"]["url"].endswith("agotado.jpg")
    assert params["entities"][0]["url"].endswith("agotado.jpg")
    assert params["reply_markup"]["inline_keyboard"] == [[{"text": "📢 Únete a Caza Chollos",
                                                           "url": "https://t.me/cazachollos_com"}]]


def test_enviar_sin_url_publica_devuelve_none(tmp_path, monkeypatch):
    monkeypatch.setattr(imagen_publica, "subir", lambda *a, **k: None)
    assert imagen_publica.enviar(object(), "@c", tmp_path / "x.jpg", "hola") is None
