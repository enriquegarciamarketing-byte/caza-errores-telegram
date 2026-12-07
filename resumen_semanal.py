"""Resumen de la semana (06/12/2026, Enrique): cada domingo a las 23:30 de Madrid, en todos los canales activos
(Caza Errores, Caza Chollos y WhatsApp), una imagen con la marca de cada canal y un copy corto con lo que ha
salido en la semana, el ahorro estimado y cuántos somos entre todos los canales. Idea sacada del «Resumen del día»
de @kevincrestt, pero semanal y con nuestra línea gráfica (marco_canal).

Datos (todo de los estados del repo, la versión de main justo antes de publicar):
- Caza Errores: state/premium_manual.json (a mano y espejo automático; reference y current de cada post).
- Caza Chollos y WhatsApp (réplica del free): state/canal_nube.json (price y reference de cada post).
- Semana: del lunes a las 00:00 hasta ahora. Cada producto cuenta una vez (por ASIN). Ahorro = precio de
  referencia - precio al publicar, sumado. Categorías con secciones.seccion() sobre el título.
- Miembros: getChatMemberCount de los dos Telegram y seguidores del canal de WhatsApp (Whapi). La foto de la
  semana se guarda en state/resumen_semanal.json para poner «+N esta semana» el domingo siguiente.

    python resumen_semanal.py --privado          # las tres versiones a tu chat con el bot
    python resumen_semanal.py --imagenes out/    # solo imágenes (con miembros de ejemplo si no hay token)
    python resumen_semanal.py --programado       # cron: espera a las 23:30 y publica una sola vez
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import marco_canal as mc
import secciones

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "resumen_semanal"
MARCA = ROOT / "state" / "resumen_semanal.json"
EMOJI = ROOT / "assets" / "emoji"
HORA = (23, 59)  # 06/12/2026, Enrique: cada domingo a las 23:59 (hora de Madrid), sí o sí
TARDE_MAX = 3   # si todos los crons llegan tarde, aún se publica el lunes hasta las 03:00 (con los datos hasta el domingo 23:59)
WHATSAPP = "https://whatsapp.com/channel/0029VbE063mEwEk5M7m9Xe17"
CHATS = {"caza_errores": os.environ.get("PREMIUM_CHAT_ID", "").strip() or "-1004494143183",
         "cazachollos": "@cazachollos_com"}
NOMBRES = {"caza_errores": "Caza Errores", "cazachollos": "Caza Chollos", "whatsapp": "WhatsApp"}

DARK, GREY, SOFT, BORDER, PISTA = (22, 22, 24), (118, 118, 122), (150, 150, 154), (232, 230, 226), (240, 239, 236)
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

# Etiqueta de secciones.py → (nombre en la imagen, icono)
CATEGORIAS = {
    "#Tecnología": ("Tecnología", "tecnologia"), "#Gaming": ("Gaming", "gaming"), "#Hogar": ("Hogar", "hogar"),
    "#Belleza": ("Belleza", "belleza"), "#Moda": ("Moda", "moda"), "#Deporte": ("Deporte", "deporte"),
    "#Juguetes": ("Juguetes", "juguetes"), "#Bricolaje": ("Bricolaje", "bricolaje"),
    "#Mascotas": ("Mascotas", "mascotas"), "#Motor": ("Motor", "motor"), "#Alimentación": ("Súper", "super"),
    "#Bebé": ("Bebé", "bebe"), "#Reacondicionado": ("Reacondicionado", "reacondicionado"),
    "#DelDíaADía": ("Día a día", "dia"), None: ("Otros", "otros"),
}

# Solo para el recuento de la semana (no cambia las etiquetas de los posts): palabras que secciones.py no pilla
EXTRA = [
    ("#Tecnología", ["placa base", "fuente de alimentacion", "chasis", "caja de pc", "ddr4", "ddr5", "memoria ram",
                     "hub usb", "adaptador de corriente", "sai", "gps", "microfono", "microfonos",
                     "anillo inteligente", "smart glasses", "videoportero", "medidor de consumo", "tab", "galaxy"]),
    ("#Gaming", ["nsw", "pcwin", "battlefield", "edition", "videojuegos"]),
    ("#Moda", ["tommy hilfiger", "gafas", "sneaker", "pants", "trouser", "shirt", "sweatpants", "chino", "cap",
               "zueco", "chancla", "crocs", "tote", "bolsa", "estuche", "monedero", "kipling", "guess", "g-star"]),
    ("#Hogar", ["arbol de navidad", "foco", "focos", "aplique", "plancha", "cacerola", "sartenes", "cuchillo",
                "robot cocina", "procesador de alimentos", "grill", "osmosis", "felpudo", "maniqui", "cafetera",
                "nespresso", "babyphone", "cama", "ruedas"]),
    ("#Belleza", ["dentifrico", "pasta de dientes", "cepillo dental", "tonico", "irrigador"]),
    ("#Juguetes", ["juego", "calendario adviento", "triciclo", "figurines", "mega bloks", "magia", "rompecabezas",
                   "saco de boxeo"]),
    ("#Bricolaje", ["puntas", "cinta", "herramientas", "carretilla", "medidor de humedad", "bomba de pie",
                    "kondensator", "invertor"]),
    ("#Motor", ["manillar", "amortiguador", "volante para barco", "carburador", "fueraborda", "cable cambio"]),
    ("#DelDíaADía", ["pilas", "caramelos", "haribo", "somat", "pasta de dientes"]),
]
# Categoría de búsqueda del bot del free (campo «label») → sección, por si el título no lo dice
POR_LABEL = {
    "Moda de marca": "#Moda", "Droguería y limpieza": "#DelDíaADía", "Cuidado personal": "#Belleza",
    "Electrodomésticos": "#Hogar", "TV y sonido": "#Tecnología", "Informática": "#Tecnología",
    "LEGO y juguetes top": "#Juguetes", "Muebles y descanso": "#Hogar", "Aspiradoras": "#Hogar",
    "Consolas": "#Gaming", "Deporte": "#Deporte", "Cocina": "#Hogar", "Relojes inteligentes": "#Tecnología",
    "Hogar inteligente": "#Tecnología", "Clima": "#Hogar", "Bebé": "#Bebé", "Cafeteras": "#Hogar",
    "Cámaras y drones": "#Tecnología", "Herramientas": "#Bricolaje", "Súper y bebidas": "#Alimentación",
    "Móviles y tablets": "#Tecnología",
}


def categoria(titulo: str, cabecera: str = "", label: str = "") -> str | None:
    """Sección para el recuento semanal: la etiqueta que ya lleva el post, el título, la categoría del bot y por
    último unas palabras extra."""
    m = re.search(r"#(Moda|Hogar|Juguetes|Tecnología|Gaming|Belleza|Deporte|Bebé|Reacondicionado|DelDíaADía)\b",
                  cabecera or "")
    if m:
        return "#" + m.group(1)
    if "#ReventaVinted" in (cabecera or ""):  # 01/12/2026: Vinted = moda
        return "#Moda"
    tag = secciones.seccion(titulo)
    if tag in CATEGORIAS:
        return tag
    if label in POR_LABEL:
        return POR_LABEL[label]
    folded = secciones._fold(titulo)
    for etiqueta, palabras in EXTRA:
        if any(re.search(rf"(?<![\w]){re.escape(secciones._fold(p))}(?![\w])", folded) for p in palabras):
            return etiqueta
    return None


def top_categorias(cats: dict, n: int = 5) -> list[tuple]:
    """Las que más han salido. «Otros» solo aparece si no hay cinco con nombre."""
    con_nombre = sorted(((t, c) for t, c in cats.items() if t is not None), key=lambda kv: -kv[1])[:n]
    if len(con_nombre) < n and cats.get(None):
        con_nombre.append((None, cats[None]))
    return con_nombre


# ---------------------------------------------------------------- datos

def _madrid() -> datetime:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Madrid"))


def _estado(nombre: str) -> dict:
    """El estado más reciente de main (las otras automatizaciones lo van subiendo); si no, la copia local."""
    try:
        subprocess.run(["git", "fetch", "-q", "origin", "main"], check=True, timeout=90, cwd=ROOT)
        raw = subprocess.run(["git", "show", f"origin/main:state/{nombre}"], capture_output=True, text=True,
                             timeout=60, cwd=ROOT).stdout
        if raw.strip():
            return json.loads(raw)
    except Exception:
        pass
    try:
        return json.loads((ROOT / "state" / nombre).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _titulo_premium(caption: str) -> str:
    for linea in (caption or "").split("\n")[1:]:
        m = re.search(r"<b>(.*?)</b>", linea)
        if m and "Amazon España" not in m.group(1):
            return re.sub(r"<[^>]+>", "", m.group(1))
    return re.sub(r"<[^>]+>", " ", caption or "")


def semana(posts: list[dict], desde: float, hasta: float, precio: str, titulo) -> dict:
    """Ofertas únicas (por ASIN), ahorro estimado y reparto por categorías."""
    unicos: dict[str, dict] = {}
    for p in posts:
        t = float(p.get("t") or 0)
        if not (desde <= t <= hasta) or not p.get("asin"):
            continue
        unicos.setdefault(p["asin"], p)
    ahorro, cats = 0.0, {}
    for p in unicos.values():
        try:
            ref, cur = float(p.get("reference") or 0), float(p.get(precio) or 0)
        except (TypeError, ValueError):
            ref = cur = 0
        if ref > cur > 0:
            ahorro += ref - cur
        cabecera = re.split(r"\n\s*\n", p.get("caption") or "")[0] if "current" in p else ""  # cabecera + #Sección
        tag = categoria(titulo(p), cabecera, p.get("label") or "")
        cats[tag] = cats.get(tag, 0) + 1
    return {"ofertas": len(unicos), "ahorro": round(ahorro, 2), "categorias": cats}


def datos_semana(ahora: datetime) -> dict:
    lunes = (ahora - timedelta(days=ahora.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    desde, hasta = lunes.timestamp(), ahora.timestamp()
    free = _estado("canal_nube.json").get("posts") or []
    premium = _estado("premium_manual.json").get("posts") or []
    chollos = semana([p for p in free if p.get("chat") in (None, "@cazachollos_com")], desde, hasta, "price",
                     lambda p: p.get("title") or "")
    errores = semana(premium, desde, hasta, "current", lambda p: _titulo_premium(p.get("caption") or ""))
    return {"caza_errores": errores, "cazachollos": chollos, "whatsapp": chollos, "lunes": lunes, "ahora": ahora}


def miembros(tg=None) -> dict:
    """Miembros de cada canal ahora mismo. Lo que no se pueda leer queda en None."""
    out = {"caza_errores": None, "cazachollos": None, "whatsapp": None}
    if tg is not None:
        for canal in ("caza_errores", "cazachollos"):
            try:
                out[canal] = int(tg.call("getChatMemberCount", {"chat_id": CHATS[canal]}))
            except Exception as exc:
                print(f"{NOMBRES[canal]}: no leo los miembros ({exc})", file=sys.stderr)
    token = (os.environ.get("WHAPI_TOKEN") or "").strip()
    if token:
        try:
            import whatsapp as wa
            n = wa.channel_info(token).get("subscribers_count")
            out["whatsapp"] = int(n) if n is not None else None
        except Exception as exc:
            print(f"WhatsApp: no leo los seguidores ({exc})", file=sys.stderr)
    return out


def _anterior() -> dict:
    try:
        return json.loads(MARCA.read_text(encoding="utf-8"))
    except Exception:
        return {}


def crecimiento(actual: dict, anterior: dict) -> int | None:
    """+N frente al domingo pasado, solo con los canales que se leyeron las dos veces."""
    previo = anterior.get("miembros") or {}
    comunes = [c for c, n in actual.items() if n is not None and previo.get(c) is not None]
    if not comunes:
        return None
    return sum(actual[c] - int(previo[c]) for c in comunes)


# ---------------------------------------------------------------- imagen

FIG = ROOT / "fonts" / "Figtree[wght].ttf"
FIG_I = ROOT / "fonts" / "Figtree-Italic[wght].ttf"


def _f(size: int, weight: bytes = b"Bold", italic: bool = False) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FIG_I if italic else FIG), size)
    f.set_variation_by_name(weight + b" Italic" if italic else weight)
    return f


def num(n: float, dec: bool = False) -> str:
    s = f"{n:,.2f}" if dec else f"{round(n):,}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _caja(im: Image.Image, box, radio, fill="white", borde=BORDER, sombra=True) -> None:
    x0, y0, x1, y1 = box
    if sombra:
        m = Image.new("L", im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((x0, y0 + 10, x1, y1 + 10), radio, fill=34)
        im.paste((70, 70, 70), (0, 0), m.filter(ImageFilter.GaussianBlur(16)))
    ImageDraw.Draw(im).rounded_rectangle(box, radio, fill=fill, outline=borde, width=2 if borde else 0)


def _degradado_redondo(im: Image.Image, box, radio, colores, sombra_color=None) -> None:
    x0, y0, x1, y1 = (round(v) for v in box)
    w, h = x1 - x0, y1 - y0
    if sombra_color:
        m = Image.new("L", im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((x0 + 6, y0 + 14, x1 - 6, y1 + 14), radio, fill=90)
        im.paste(sombra_color, (0, 0), m.filter(ImageFilter.GaussianBlur(18)))
    grad = mc._degradado(w, h, *colores)
    mk = Image.new("L", (w * 4, h * 4), 0)
    ImageDraw.Draw(mk).rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), radio * 4, fill=255)
    im.paste(grad, (x0, y0), mk.resize((w, h), Image.LANCZOS))


def _icono(nombre: str, alto: int) -> Image.Image:
    ic = Image.open(EMOJI / f"{nombre}.png").convert("RGBA")
    k = alto / max(ic.width, ic.height)
    return ic.resize((max(1, round(ic.width * k)), max(1, round(ic.height * k))), Image.LANCZOS)


def _texto_ajustado(d, texto, ancho, size, weight, italic=False):
    while size > 12 and d.textlength(texto, font=_f(size, weight, italic)) > ancho:
        size -= 2
    return _f(size, weight, italic)


TEXTOS = {
    "caza_errores": {"tile": "Errores y chollos", "pie": "Chollos para el día a día", "pie_link": "t.me/cazachollos_com",
                     "pie_paleta": "rojo"},
    "cazachollos": {"tile": "Chollos publicados", "pie": "Errores de precio que vuelan",
                    "pie_link": "t.me/caza_errores", "pie_paleta": "negro"},
    "whatsapp": {"tile": "Chollos publicados", "pie": "Aún más chollos y errores", "pie_link": "en Telegram",
                 "pie_paleta": "negro"},
}


class Lienzo:
    """Dibuja y apunta la caja real (textbbox) de cada texto e icono, para revisar que nada se pisa ni se sale."""

    def __init__(self, im: Image.Image):
        self.im = im
        self.textos: list[tuple[str, str, tuple]] = []   # (nombre, contenedor, caja)
        self.contenedores: dict[str, tuple] = {}

    @property
    def d(self) -> ImageDraw.ImageDraw:
        return ImageDraw.Draw(self.im)

    def texto(self, nombre, padre, xy, txt, font, fill, anchor="ls"):
        d = self.d
        d.text(xy, txt, font=font, fill=fill, anchor=anchor)
        self.textos.append((nombre, padre, d.textbbox(xy, txt, font=font, anchor=anchor)))

    def marca(self, nombre, padre, caja):
        self.textos.append((nombre, padre, tuple(caja)))


def _altura_cap(font) -> int:
    """Lo que sube una cifra por encima de la línea base (para colocar los números grandes)."""
    x0, y0, x1, y1 = font.getbbox("0123456789€", anchor="ls")
    return -y0


def _k(t: float | None, a: float, b: float) -> float:
    """Avance (0-1) de una animación que va de «a» a «b» segundos. Sin t (imagen fija): 1."""
    import animacion
    return 1.0 if t is None else animacion.ease((t - a) / (b - a))


def imagen(canal: str, datos: dict, gente: dict, nuevos: int | None, out: Path | None,
           t: float | None = None) -> tuple:
    """Tarjeta de 1000×1000 con la marca del canal, dentro de su marco de siempre. Con «t» (segundos) dibuja ese
    cuadro de la animación: las cifras cuentan hacia arriba, las barras crecen y la píldora entra al final. Los
    tamaños de letra salen siempre de las cifras finales, así nada salta ni se sale. Sin «out» devuelve la imagen."""
    W = H = 1000
    pal_canal = mc.PALETAS[mc.CANALES[canal][3]]
    rojo_marca = mc.PALETAS["rojo"]["marco"]
    acento = mc.ROJO
    L = Lienzo(Image.new("RGB", (W, H), "white"))
    L.contenedores["lienzo"] = (0, 0, W, H)
    mx = 48
    s = datos[canal]

    # ---- Cabecera
    for i, alto in enumerate((22, 34, 46)):
        x = mx + i * 15
        L.d.rounded_rectangle((x, 72 - alto, x + 10, 72), 4, fill=acento)
    L.marca("barras", "lienzo", (mx, 26, mx + 40, 72))
    L.texto("titulo", "lienzo", (mx + 58, 72), "Resumen de la semana", _f(52, b"Black"), DARK)
    lunes, ahora = datos["lunes"], datos["ahora"]
    rango = (f"Del lunes {lunes.day} {MESES[lunes.month - 1]} al domingo {ahora.day} {MESES[ahora.month - 1]}"
             f" · hasta las {ahora:%H:%M}")
    L.texto("fechas", "lienzo", (mx, 114), rango, _f(25, b"SemiBold"), GREY)
    fk = _f(18, b"ExtraBold")
    kw = L.d.textlength("CADA DOMINGO", font=fk) + 34
    kick = (W - mx - kw, 34, W - mx, 72)
    L.d.rounded_rectangle(kick, 19, outline=acento, width=3)
    L.d.text(((kick[0] + kick[2]) / 2, 53.5), "CADA DOMINGO", font=fk, fill=acento, anchor="mm")
    L.marca("cada_domingo", "lienzo", kick)

    # ---- Cifras: ofertas (blanca) y ahorro (degradado del canal)
    y0, y1 = 146, 366
    izq = (mx, y0, mx + 300, y1)
    _caja(L.im, izq, 30)
    L.contenedores["ofertas"] = izq
    tx = izq[0] + 32
    L.texto("ofertas_label", "ofertas", (tx, y0 + 36), TEXTOS[canal]["tile"], _f(27, b"ExtraBold"), DARK, "lt")
    fo = _texto_ajustado(L.d, num(s["ofertas"]), izq[2] - tx - 24, 124, b"Black", True)
    base = y0 + 36 + 34 + 14 + _altura_cap(fo)
    L.texto("ofertas_num", "ofertas", (tx - 4, base), num(round(s["ofertas"] * _k(t, 0.3, 1.5))), fo, DARK)
    L.texto("ofertas_sub", "ofertas", (tx, base + 13), "esta semana", _f(22, b"SemiBold"), SOFT, "lt")

    der = (izq[2] + 26, y0, W - mx, y1)
    _degradado_redondo(L.im, der, 30, pal_canal["marco"], pal_canal["sombra"])
    L.contenedores["ahorro"] = der
    claro = canal != "caza_errores"
    etiqueta_col = (255, 255, 255) if claro else mc.ROJO_IZQ
    rx = der[0] + 34
    ly = y0 + 36
    rayo = [(rx + 14, ly), (rx, ly + 20), (rx + 10, ly + 20), (rx + 5, ly + 34), (rx + 21, ly + 12),
            (rx + 11, ly + 12)]
    L.d.polygon(rayo, fill=etiqueta_col)
    L.marca("rayo", "ahorro", (rx, ly, rx + 21, ly + 34))
    L.texto("ahorro_label", "ahorro", (rx + 32, ly), "Ahorro estimado esta semana", _f(27, b"ExtraBold"),
            etiqueta_col, "lt")
    importe = num(s["ahorro"]) + "€"
    fa = _texto_ajustado(L.d, importe, der[2] - rx - 30, 124, b"Black", True)
    base = ly + 34 + 14 + _altura_cap(fo)  # misma línea base que el número de ofertas
    L.texto("ahorro_num", "ahorro", (rx - 4, base), num(s["ahorro"] * _k(t, 0.4, 1.8)) + "€", fa, (255, 255, 255))
    L.texto("ahorro_sub", "ahorro", (rx, base + 13), "Según el precio al publicar · puede cambiar",
            _f(21, b"SemiBold"), (255, 236, 238) if claro else (190, 190, 196), "lt")

    # ---- Categorías: las 5 que más han salido
    cy0, cy1 = 392, 672
    caja_cat = (mx, cy0, W - mx, cy1)
    _caja(L.im, caja_cat, 30)
    L.contenedores["categorias"] = caja_cat
    top = top_categorias(s["categorias"])
    maximo = max([n for _, n in top] or [1])
    fila = (cy1 - cy0 - 30) / 5
    for i, (tag, n) in enumerate(top):
        nombre, icono = CATEGORIAS[tag]
        cy = cy0 + 15 + fila * i + fila / 2
        r = 23
        cx = mx + 30 + r
        L.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=PISTA)
        ic = _icono(icono, 28)
        L.im.paste(ic, (round(cx - ic.width / 2), round(cy - ic.height / 2)), ic)
        L.marca(f"icono_{i}", "categorias", (cx - r, cy - r, cx + r, cy + r))
        L.texto(f"cat_{i}", "categorias", (cx + r + 18, cy), nombre, _f(28, b"ExtraBold"), DARK, "lm")
        bx0, bx1 = mx + 330, W - mx - 112
        L.d.rounded_rectangle((bx0, cy - 9, bx1, cy + 9), 9, fill=PISTA)
        kb = _k(t, 1.0 + 0.14 * i, 1.8 + 0.14 * i)
        largo = max(18, round((bx1 - bx0) * n / maximo * kb))
        barra = mc._degradado(largo, 18, *rojo_marca)
        mk = Image.new("L", (largo * 4, 72), 0)
        ImageDraw.Draw(mk).rounded_rectangle((0, 0, largo * 4 - 1, 71), 36, fill=255)
        L.im.paste(barra, (bx0, round(cy - 9)), mk.resize((largo, 18), Image.LANCZOS))
        L.marca(f"barra_{i}", "categorias", (bx0, cy - 9, bx1, cy + 9))
        L.texto(f"cat_n_{i}", "categorias", (W - mx - 30, cy), num(round(n * kb)), _f(38, b"Black", True), DARK,
                "rm")
    if not top:
        L.texto("vacio", "categorias", (W / 2, (cy0 + cy1) / 2), "Semana tranquila", _f(30, b"Bold"), GREY, "mm")

    # ---- Comunidad: cuántos somos entre todos los canales
    my0, my1 = 698, 906
    caja_com = (mx, my0, W - mx, my1)
    _caja(L.im, caja_com, 30)
    L.contenedores["comunidad"] = caja_com
    ic = _icono("gente", 30)
    L.im.paste(ic, (mx + 30, my0 + 28), ic)
    L.marca("icono_gente", "comunidad", (mx + 30, my0 + 28, mx + 30 + ic.width, my0 + 28 + ic.height))
    L.texto("com_label", "comunidad", (mx + 30 + ic.width + 12, my0 + 28 + ic.height / 2),
            "Somos entre todos los canales", _f(27, b"ExtraBold"), DARK, "lm")
    total = sum(n for n in gente.values() if n is not None)
    ft = _f(92, b"Black", True)
    base = my0 + 28 + 36 + 16 + _altura_cap(ft)
    L.texto("com_total", "comunidad", (mx + 26, base), num(round(total * _k(t, 1.6, 2.6))) if total else "—", ft,
            acento)
    detalle = " · ".join(f"{n} {num(v)}" for n, v in (("Caza Errores", gente.get("caza_errores")),
                                                    ("Caza Chollos", gente.get("cazachollos")),
                                                    ("WhatsApp", gente.get("whatsapp"))) if v is not None)
    if detalle:
        L.texto("com_detalle", "comunidad", (mx + 30, base + 18), detalle, _f(20, b"SemiBold"), SOFT, "lt")
    pill = f"+{num(nuevos)} esta semana" if nuevos and nuevos > 0 else "3 canales"
    fp = _f(36, b"Black", True)
    pw = L.d.textlength(pill, font=fp) + 60
    pc = base - _altura_cap(ft) / 2
    pbox = (W - mx - 30 - pw, pc - 34, W - mx - 30, pc + 34)
    L.marca("pildora", "comunidad", pbox)
    import animacion
    kp = 1.0 if t is None else animacion.back((t - 2.5) / 0.45)
    if t is None or t >= 2.5:
        cxp, cyp = (pbox[0] + pbox[2]) / 2, (pbox[1] + pbox[3]) / 2
        hw, hh = (pbox[2] - pbox[0]) / 2 * kp, 34 * kp
        if hw > 40:
            _degradado_redondo(L.im, (cxp - hw, cyp - hh, cxp + hw, cyp + hh), max(2, round(34 * kp)), rojo_marca,
                               (150, 20, 40))
            L.d.text((cxp, cyp + 1), pill, font=_f(max(8, round(36 * kp)), b"Black", True), fill="white",
                     anchor="mm")

    # ---- Pie: el otro canal, con su color
    fy0, fy1 = 928, 984
    pal_pie = mc.PALETAS[TEXTOS[canal]["pie_paleta"]]
    _degradado_redondo(L.im, (mx, fy0, W - mx, fy1), 28, pal_pie["marco"])
    L.contenedores["pie"] = (mx, fy0, W - mx, fy1)
    r = 19
    cx, cy = mx + 14 + r, (fy0 + fy1) / 2
    L.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill="white")
    g = mc._glifo("telegram", 20)
    L.im.paste(pal_pie["marco"][1], (round(cx - g.width / 2 - 1), round(cy - g.height / 2)), g)
    L.marca("pie_icono", "pie", (cx - r, cy - r, cx + r, cy + r))
    L.texto("pie_texto", "pie", (cx + r + 16, cy), TEXTOS[canal]["pie"], _f(27, b"ExtraBold"), (255, 255, 255), "lm")
    L.texto("pie_link", "pie", (W - mx - 28, cy), TEXTOS[canal]["pie_link"], _f(24, b"Bold"),
            (255, 255, 255) if TEXTOS[canal]["pie_paleta"] == "rojo" else mc.ROJO_IZQ, "rm")

    final = mc.enmarcar_canal(L.im, canal)
    if out is None:
        return final, L
    return mc.guardar(final, out, quality=95), L


ANIM_FPS, ANIM_DUR, ANIM_PAUSA = 20, 3.2, 2.8


def video(canal: str, datos: dict, gente: dict, nuevos: int | None, out: Path) -> Path:
    """La tarjeta animada en MP4 (se ve como GIF en Telegram): cuenta, barras, píldora y luego se queda quieta."""
    import animacion
    cuadros = (imagen(canal, datos, gente, nuevos, None, i / ANIM_FPS)[0] for i in range(int(ANIM_DUR * ANIM_FPS) + 1))
    return animacion.mp4(cuadros, out, ANIM_FPS, pausa=ANIM_PAUSA)


def revisar(L: "Lienzo") -> list[str]:
    """Con las cajas reales: nada fuera de su bloque, nada fuera del lienzo y ningún texto pisando a otro."""
    fallos = []
    for n, padre, (x0, y0, x1, y1) in L.textos:
        px0, py0, px1, py1 = L.contenedores[padre]
        margen = 0 if padre == "lienzo" else 8
        if x0 < px0 + margen or y0 < py0 + margen or x1 > px1 - margen or y1 > py1 - margen:
            fallos.append(f"{n} se sale de {padre}")
    for i, (a, _, ba) in enumerate(L.textos):
        for b, _, bb in L.textos[i + 1:]:
            if a.startswith("barra") or b.startswith("barra"):
                continue  # las barras van entre nombre y cifra; se comprueban con ellos abajo
            if ba[0] < bb[2] and bb[0] < ba[2] and ba[1] < bb[3] and bb[1] < ba[3]:
                fallos.append(f"{a} pisa {b}")
    cajas = {n: c for n, _, c in L.textos}
    for i in range(5):
        if f"barra_{i}" in cajas:
            bar, nom, cif = cajas[f"barra_{i}"], cajas[f"cat_{i}"], cajas[f"cat_n_{i}"]
            if nom[2] > bar[0] - 8 or cif[0] < bar[2] + 8:
                fallos.append(f"la fila {i} de categorías se pisa con su barra")
    bloques = list(L.contenedores.items())
    for i, (a, ba) in enumerate(bloques):
        for b, bb in bloques[i + 1:]:
            if "lienzo" in (a, b):
                continue
            if ba[0] < bb[2] and bb[0] < ba[2] and ba[1] < bb[3] and bb[1] < ba[3]:
                fallos.append(f"el bloque {a} pisa {b}")
    return fallos


# ---------------------------------------------------------------- copies y publicación

def copy(canal: str, datos: dict, total: int, nuevos: int | None) -> str:
    s = datos[canal]
    ahorro = f"{num(s['ahorro'])}€"
    gente = f"<b>{num(total)}</b>" if total else "muchos"
    crece = f" (+{num(nuevos)} esta semana)" if nuevos and nuevos > 0 else ""
    if canal == "caza_errores":
        return (f"📊 <b>Resumen de la semana cazadores</b>\n\n"
                f"Han caído <b>{num(s['ofertas'])} errores y chollos</b> y, pillándolos todos, os habríais ahorrado "
                f"<b>{ahorro}</b> 💸\n\n"
                f"Ya somos {gente} entre todos los canales{crece}, gracias por estar aquí 🙌\n\n"
                f"🛒 Los chollos del día a día, en t.me/cazachollos_com")
    if canal == "cazachollos":
        return (f"📊 <b>Así ha ido la semana</b>\n\n"
                f"<b>{num(s['ofertas'])} chollos</b> publicados y <b>{ahorro}</b> de ahorro si os los hubierais "
                f"llevado todos 💸\n\n"
                f"Ya somos {gente} entre todos los canales{crece}, gracias por compartir 🙌\n\n"
                f"⚡ Los errores de precio que vuelan, en t.me/caza_errores")
    return (f"📊 *Así ha ido la semana*\n\n"
            f"*{num(s['ofertas'])} chollos* y *{ahorro}* de ahorro si os los hubierais llevado todos 💸\n\n"
            f"Ya somos {gente.replace('<b>', '*').replace('</b>', '*')} entre todos los canales{crece}, gracias por "
            f"compartir 🙌\n\n"
            f"En Telegram tenéis aún más\n🛒 t.me/cazachollos_com\n⚡ t.me/caza_errores")


BOTONES = {
    "caza_errores": [[{"text": "🛒 Únete a Caza Chollos", "url": "https://t.me/cazachollos_com"}]],
    "cazachollos": [[{"text": "⚡ Únete a Caza Errores", "url": "https://t.me/caza_errores"}],
                    [{"text": "📲 Únete a WhatsApp", "url": WHATSAPP}]],
}


# 06/12/2026, Enrique: Caza Errores a las 23:59; Caza Chollos y WhatsApp unos minutos después, para no pisarse con
# el resumen de la noche del free (que sale a las 23:59). Minutos desde las 23:59 del domingo.
RETRASO = {"caza_errores": 0, "cazachollos": 6, "whatsapp": 6}
CANALES = ("caza_errores", "cazachollos", "whatsapp")


def _marca() -> dict:
    return _estado("resumen_semanal.json") or {}


def _guardar_marca(m: dict) -> None:
    """Guarda la marca en el repo en cuanto sale cada canal: si la ejecución se corta, la reserva no repite lo
    que ya salió. Fuera de GitHub Actions solo se escribe el archivo."""
    MARCA.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(m, ensure_ascii=False) + "\n"
    MARCA.write_text(texto, encoding="utf-8")
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=90)
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    for i in range(5):
        git("fetch", "-q", "origin", "main")
        git("reset", "-q", "--mixed", "origin/main")
        MARCA.write_text(texto, encoding="utf-8")
        git("add", "state/resumen_semanal.json")
        if git("diff", "--cached", "--quiet").returncode == 0:
            return
        git("commit", "-qm", "Resumen de la semana publicado [skip ci]")
        if git("push", "-q", "origin", "HEAD:main").returncode == 0:
            return
        time.sleep(2 ** (i + 1))
    print("No he podido guardar la marca en el repo (lo hará el paso final del workflow)", file=sys.stderr)


def copy_x(datos: dict, total: int, nuevos: int | None) -> str:
    """07/12/2026 (Enrique): el resumen de la semana también en X (@Huntzenn), con la tarjeta de Caza Errores."""
    s = datos["caza_errores"]
    crece = f" (+{num(nuevos)} esta semana)" if nuevos and nuevos > 0 else ""
    gente = f"Ya somos {num(total)} entre todos los canales{crece} 🙌\n\n" if total else ""
    return (f"📊 Resumen de la semana en Caza Errores\n\n"
            f"Han caído {num(s['ofertas'])} errores y chollos y, pillándolos todos, os habríais ahorrado "
            f"{num(s['ahorro'])}€ 💸\n\n{gente}"
            f"⚡ Los tenéis al momento y gratis en t.me/caza_errores")


def publicar_x(datos: dict, gente: dict, nuevos: int | None, total: int, marca: dict, dia: str) -> None:
    """Una vez por semana, después de que salga en Caza Errores."""
    if marca.get("x") == dia or (marca.get("canales") or {}).get("caza_errores") != dia:
        return
    import buffer_x
    try:
        archivo = video("caza_errores", datos, gente, nuevos, OUT / "resumen_x.mp4")
    except Exception as exc:  # noqa: BLE001
        print(f"X: sin animación ({exc}); va la imagen fija", file=sys.stderr)
        archivo = imagen("caza_errores", datos, gente, nuevos, OUT / "resumen_x.jpg")[0]
    if buffer_x.publicar_extra(copy_x(datos, total, nuevos), Path(archivo), "resumen de la semana"):
        marca["x"] = dia
        _guardar_marca(marca)


def publicar(privado: bool, solo: str | None = None, ahora: datetime | None = None,
             canales: tuple | list | None = None) -> int:
    from scanner import Telegram
    tg = Telegram(os.environ["TELEGRAM_BOT_TOKEN"].strip())
    admin = (os.environ.get("ADMIN_CHAT_ID") or "").strip()
    if privado and not admin:
        print("Falta ADMIN_CHAT_ID", file=sys.stderr)
        return 2
    ahora = ahora or _madrid()
    dia = ahora.date().isoformat()
    datos = datos_semana(ahora)
    marca = {} if privado else _marca()
    if not privado and marca.get("semana") == dia and marca.get("miembros"):
        # Segunda tanda de la misma semana: las mismas cifras de miembros que salieron a las 23:59
        gente, nuevos = dict(marca["miembros"]), marca.get("nuevos")
    else:
        gente = miembros(tg)
        anterior = marca if not privado else _marca()
        # Si un canal no se puede leer hoy, se usa la última cifra guardada para que el total no baje de golpe
        for c, n in gente.items():
            if n is None and (anterior.get("miembros") or {}).get(c) is not None:
                gente[c] = int(anterior["miembros"][c])
        nuevos = crecimiento(gente, anterior)
        if not privado and not solo:
            marca = {"semana": dia, "miembros": gente, "nuevos": nuevos, "canales": {},
                     "ultimo": marca.get("ultimo"), "t": int(time.time())}
            _guardar_marca(marca)
    total = sum(n for n in gente.values() if n is not None)
    print(f"Semana: Errores {datos['caza_errores']} · Chollos {datos['cazachollos']}")
    print(f"Miembros: {gente} · total {total} · nuevos {nuevos}")
    estado = 0
    for canal in canales or CANALES:
        if solo and canal != solo:
            continue
        foto, lienzo = imagen(canal, datos, gente, nuevos, OUT / f"resumen_{canal}.jpg")
        fallos = revisar(lienzo)
        if fallos:
            print(f"{NOMBRES[canal]}: la imagen no pasa la revisión ({'; '.join(fallos)}), no publico",
                  file=sys.stderr)
            estado = 1
            continue
        texto = copy(canal, datos, total, nuevos)
        try:
            if canal == "whatsapp" and not privado:
                import whatsapp as wa
                token = (os.environ.get("WHAPI_TOKEN") or "").strip()
                if not token:
                    print("WhatsApp: sin WHAPI_TOKEN, no publico")
                    continue
                to = wa.target(token, None, datetime.now(), wa.DEFAULT_INVITE, False)
                try:  # 06/12/2026, Enrique: también animado en WhatsApp (GIF); si falla, la imagen fija
                    wa.send_video(token, to, video(canal, datos, gente, nuevos, OUT / f"resumen_{canal}.mp4"), texto,
                                  gif=True)
                    print("WhatsApp: resumen de la semana publicado (GIF)")
                except Exception as exc:
                    print(f"WhatsApp: el GIF no ha salido ({exc}); va la imagen fija", file=sys.stderr)
                    wa.send_image(token, to, foto, texto)
                    print("WhatsApp: resumen de la semana publicado (imagen)")
            else:
                if canal == "whatsapp":  # vista previa en Telegram del post de WhatsApp
                    texto = re.sub(r"\*(.+?)\*", r"<b>\1</b>", texto)
                if privado:
                    hora = "00:05" if RETRASO[canal] else "23:59"
                    texto = f"🧪 <b>PRUEBA · así saldría en {NOMBRES[canal]} a las {hora}</b>\n\n" + texto
                destino = admin if privado else CHATS[canal]
                botones = BOTONES.get(canal)
                extra = {"reply_markup": {"inline_keyboard": botones}} if botones else {}
                msg = None
                try:  # 06/12/2026, Enrique: la tarjeta animada (se ve como GIF); si falla, la imagen fija
                    import animacion
                    mp4 = video(canal, datos, gente, nuevos, OUT / f"resumen_{canal}.mp4")
                    msg = animacion.enviar(os.environ["TELEGRAM_BOT_TOKEN"].strip(), destino, mp4, texto,
                                           extra.get("reply_markup"))
                except Exception as exc:
                    print(f"{NOMBRES[canal]}: sin animación ({exc}); va la imagen fija", file=sys.stderr)
                if msg is None:
                    import imagen_publica  # imagen dentro del texto, como Chollometro
                    msg = imagen_publica.enviar(tg, destino, foto, texto, extra.get("reply_markup"),
                                                f"semana-{canal}") or tg.send_photo(destino, foto, texto, extra)
                print(f"{NOMBRES[canal]}: enviado {'a tu chat privado' if privado else 'al canal'} "
                      f"(mensaje {msg.get('message_id')})")
            if not privado and not solo:
                marca.setdefault("canales", {})[canal] = dia
                if all(marca["canales"].get(c) == dia for c in CANALES):
                    marca["ultimo"] = dia
                _guardar_marca(marca)
        except Exception as exc:  # un canal que falla no tumba a los demás (y lo reintenta la reserva)
            print(f"{NOMBRES[canal]}: no he podido publicar ({exc})", file=sys.stderr)
            estado = 1
    if not privado and not solo:
        publicar_x(datos, gente, nuevos, total, marca, dia)
    return estado


def pendientes(marca: dict, dia: str) -> list[str]:
    if marca.get("semana") != dia:
        return list(CANALES)
    hechos = marca.get("canales") or {}
    return [c for c in CANALES if hechos.get(c) != dia]


def domingo_de_hoy(ahora: datetime) -> datetime | None:
    """El domingo al que toca el resumen: hoy si es domingo; el de ayer si es lunes de madrugada y llegamos tarde."""
    if ahora.weekday() == 6:
        return ahora
    if ahora.weekday() == 0 and ahora.hour < TARDE_MAX:
        return ahora - timedelta(days=1)
    return None


def programado() -> int:
    """Varios crons por si GitHub se salta alguno. El primero espera a las 23:59 del domingo y publica Caza Errores;
    a las 00:05 publica Caza Chollos y WhatsApp. El resto ve la marca (por canal) y no repite. Si todos llegan tarde,
    el que entre publica lo que falte en cuanto toque (hasta el lunes a las 03:00), siempre con los datos de la
    semana cerrados a las 23:59 del domingo."""
    ahora = _madrid()
    dom = domingo_de_hoy(ahora)
    if dom is None:
        print(f"Hoy no toca ({ahora:%A %H:%M}); nada que hacer.")
        return 0
    dia = dom.date().isoformat()
    if not pendientes(_marca(), dia):
        print("El resumen de esta semana ya ha salido en todos los canales.")
        return 0
    if ahora.weekday() == 6 and ahora.hour < 19:
        print(f"Demasiado pronto ({ahora:%H:%M}); lo publicará un cron posterior.")
        return 0
    objetivo = dom.replace(hour=HORA[0], minute=HORA[1], second=0, microsecond=0)
    corte = objetivo + timedelta(seconds=59)  # la semana se cierra el domingo a las 23:59
    estado = 0
    for retraso in sorted(set(RETRASO.values())):
        hora = objetivo + timedelta(minutes=retraso)
        espera = (hora - _madrid()).total_seconds()
        if espera > 0:
            print(f"Espero {espera / 60:.0f} min hasta las {hora:%H:%M}")
            time.sleep(espera)
        tanda = [c for c in pendientes(_marca(), dia) if RETRASO[c] == retraso]
        if not tanda:
            continue
        estado |= publicar(False, ahora=min(_madrid(), corte), canales=tanda)
    return estado


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Resumen de la semana en todos los canales")
    ap.add_argument("--programado", action="store_true", help="cron: espera a las 23:30 y publica una vez")
    ap.add_argument("--privado", action="store_true", help="las tres versiones a tu chat privado, nunca al canal")
    ap.add_argument("--canal", choices=["caza_errores", "cazachollos", "whatsapp"], help="solo este canal")
    ap.add_argument("--imagenes", help="solo generar las imágenes en esta carpeta")
    a = ap.parse_args()
    if a.programado:
        raise SystemExit(programado())
    if a.imagenes:
        ahora = _madrid()
        datos = datos_semana(ahora)
        gente = {"caza_errores": 6234, "cazachollos": 1871, "whatsapp": 412}  # ejemplo
        for c in ("caza_errores", "cazachollos", "whatsapp"):
            ruta, lienzo = imagen(c, datos, gente, 147, Path(a.imagenes) / f"resumen_{c}.jpg")
            print(ruta, revisar(lienzo) or "OK")
            print(copy(c, datos, sum(gente.values()), 147), "\n")
        raise SystemExit(0)
    raise SystemExit(publicar(a.privado, a.canal))
