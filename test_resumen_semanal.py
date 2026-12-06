"""Resumen de la semana: la imagen aguanta cifras grandes, semanas vacías y canales sin leer sin que nada se pise."""
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import resumen_semanal as rs

AHORA = datetime(2026, 12, 6, 23, 30, tzinfo=ZoneInfo("Europe/Madrid"))
LUNES = AHORA - timedelta(days=6, hours=23, minutes=30)


def _datos(ofertas, ahorro, cats):
    s = {"ofertas": ofertas, "ahorro": ahorro, "categorias": cats}
    return {"caza_errores": s, "cazachollos": s, "whatsapp": s, "lunes": LUNES, "ahora": AHORA}


def test_casos_limite(tmp_path: Path = Path("/tmp/test_resumen")):
    casos = [
        (_datos(1234, 1234567.89, {"#Moda": 900, "#Tecnología": 200, "#Reacondicionado": 50, "#DelDíaADía": 40,
                                   "#Bebé": 30, None: 14}), {"caza_errores": 123456, "cazachollos": 98765,
                                                            "whatsapp": 4321}, 12345),
        (_datos(0, 0, {}), {"caza_errores": None, "cazachollos": None, "whatsapp": None}, None),
        (_datos(3, 12.5, {None: 3}), {"caza_errores": 10, "cazachollos": None, "whatsapp": None}, -4),
    ]
    for i, (datos, gente, nuevos) in enumerate(casos):
        for canal in ("caza_errores", "cazachollos", "whatsapp"):
            _, lienzo = rs.imagen(canal, datos, gente, nuevos, tmp_path / f"{i}_{canal}.jpg")
            assert rs.revisar(lienzo) == [], (i, canal, rs.revisar(lienzo))


def test_semana_cuenta_cada_producto_una_vez():
    t = LUNES.timestamp() + 3600
    posts = [{"asin": "A", "t": t, "price": 10, "reference": 30, "title": "Zapatillas Nike"},
             {"asin": "A", "t": t + 10, "price": 9, "reference": 30, "title": "Zapatillas Nike"},
             {"asin": "B", "t": t, "price": 50, "reference": 40, "title": "Cafetera Krups"},
             {"asin": "C", "t": LUNES.timestamp() - 10, "price": 1, "reference": 99, "title": "de la semana pasada"}]
    s = rs.semana(posts, LUNES.timestamp(), AHORA.timestamp(), "price", lambda p: p["title"])
    assert s["ofertas"] == 2 and s["ahorro"] == 20
    assert s["categorias"] == {"#Moda": 1, "#Hogar": 1}


def test_crecimiento_solo_canales_leidos_dos_veces():
    assert rs.crecimiento({"caza_errores": 110, "cazachollos": None, "whatsapp": 50},
                          {"miembros": {"caza_errores": 100, "cazachollos": 40, "whatsapp": None}}) == 10
    assert rs.crecimiento({"caza_errores": 110}, {}) is None


if __name__ == "__main__":
    test_casos_limite()
    test_semana_cuenta_cada_producto_una_vez()
    test_crecimiento_solo_canales_leidos_dos_veces()
    print("OK")
