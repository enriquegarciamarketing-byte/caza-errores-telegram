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


def test_programado_errores_a_las_2359_y_chollos_despues(monkeypatch=None):
    """23:59 Caza Errores; 00:05 Caza Chollos y WhatsApp; nunca repite lo que ya salió; tarde, publica lo que falte."""
    import resumen_semanal as m
    reloj = {"t": datetime(2026, 12, 6, 21, 0, tzinfo=ZoneInfo("Europe/Madrid"))}
    marca = {}
    llamadas = []

    def publicar(privado, ahora=None, canales=None, **_):
        llamadas.append((reloj["t"].strftime("%H:%M"), ahora.strftime("%d %H:%M"), tuple(canales)))
        marca.update({"semana": ahora.date().isoformat(),
                      "canales": {**marca.get("canales", {}), **{c: ahora.date().isoformat() for c in canales}}})
        return 0

    orig = (m._madrid, m.time.sleep, m._marca, m.publicar)
    m._madrid = lambda: reloj["t"]
    m.time.sleep = lambda s: reloj.__setitem__("t", reloj["t"] + timedelta(seconds=s))
    m._marca = lambda: dict(marca)
    m.publicar = publicar
    try:
        m.programado()
        assert llamadas == [("23:59", "06 23:59", ("caza_errores",)),
                            ("00:05", "06 23:59", ("cazachollos", "whatsapp"))], llamadas
        llamadas.clear()
        m.programado()  # otra ejecución (reserva): no repite nada
        assert llamadas == []
        # Lunes 00:30 y solo salió Caza Errores: publica al momento lo que falta, con la semana cerrada el domingo
        marca.clear()
        marca.update({"semana": "2026-12-06", "canales": {"caza_errores": "2026-12-06"}})
        reloj["t"] = datetime(2026, 12, 7, 0, 30, tzinfo=ZoneInfo("Europe/Madrid"))
        m.programado()
        assert llamadas == [("00:30", "06 23:59", ("cazachollos", "whatsapp"))], llamadas
    finally:
        m._madrid, m.time.sleep, m._marca, m.publicar = orig
