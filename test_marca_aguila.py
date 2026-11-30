"""Marca 30/11/2026: águila en la pestaña del marco, memoria que no pisa la imagen nueva y vigías que se reinician
cuando hay código nuevo."""
import sys
from pathlib import Path

from PIL import Image

import canal_nube
import codigo_fresco
import marco_canal as mc

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import rebrand_posts  # noqa: E402


def _pestana_tiene(im: Image.Image, color, caja) -> int:
    px = im.crop(caja).convert("RGB").getdata()
    return sum(1 for p in px if all(abs(a - b) < 40 for a, b in zip(p, color)))


def test_aguila_en_la_pestana_de_cada_canal():
    tarjeta = Image.new("RGB", (1000, 1000), "white")
    for canal in ("caza_errores", "cazachollos", "whatsapp"):
        im = mc.enmarcar_canal(tarjeta, canal)
        assert mc.caja_tarjeta(im.size) == (mc.BORDE, mc.BORDE + mc.AIRE, 1.0)
        glifo = mc.PALETAS[mc.CANALES[canal][3]]["glifo"]
        # el águila va a la izquierda del nombre, dentro de la pestaña
        assert _pestana_tiene(im, glifo, (200, 30, 420, 100)) > 150


def test_aguila_no_tapa_la_foto_grande_del_free():
    im = mc.enmarcar_canal(Image.new("RGB", (2560, 2560), "white"), "cazachollos")
    x, y, f = mc.caja_tarjeta(im.size)
    assert (x, y) == (77, 241) and abs(f - 2.56) < 0.01


def test_rehacer_free_cambia_marco_y_pildora_y_conserva_el_producto():
    viejo_prod = Image.new("RGB", (400, 400), (20, 120, 220))
    lienzo = mc.lienzo_con_precio(viejo_prod, 84.95, 39.95, "las 22:17")
    # simulamos un post viejo: píldora y marco naranjas
    naranja = mc.enmarcar(lienzo, "Caza Chollos", "@cazachollos_com")
    nuevo = rebrand_posts.rehacer_free(naranja, 39.95, 84.95)
    assert nuevo.size == naranja.size
    x, y, f = mc.caja_tarjeta(nuevo.size)
    assert nuevo.getpixel((x + 1280, y + 500)) == (20, 120, 220) or \
        all(abs(a - b) < 6 for a, b in zip(nuevo.getpixel((x + 1280, y + 500)), (20, 120, 220)))
    assert rebrand_posts.rehacer_free(Image.new("RGB", (800, 600)), 1, 2) is None


def test_la_imagen_mas_reciente_gana_al_juntar_memorias():
    viejo = {"chat": "@c", "message_id": 5, "asin": "A", "vista_previa": "vieja"}
    nuevo = {"chat": "@c", "message_id": 5, "asin": "A", "vista_previa": "nueva", "vista_t": 100}
    for local, remoto in ((viejo, nuevo), (nuevo, viejo)):
        merged = canal_nube.merge_states({"posts": [dict(local)]}, {"posts": [dict(remoto)]})
        assert merged["posts"][0]["vista_previa"] == "nueva"


def test_solo_el_codigo_reinicia_los_vigias():
    assert codigo_fresco.es_codigo("marco_canal.py")
    assert codigo_fresco.es_codigo("assets/logos/aguila.png")
    assert codigo_fresco.es_codigo("config.json")
    for p in ("state/canal_nube.json", "docs/chollos.json", "muestras/rebrand.json", ".github/workflows/x.yml"):
        assert not codigo_fresco.es_codigo(p)


def test_fresco_fuera_de_actions_no_mira(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    f = codigo_fresco.Fresco(cada=0)
    assert f.cambiado() is False
