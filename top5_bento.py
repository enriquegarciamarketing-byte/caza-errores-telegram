"""Top 5 del día en formato «bento» (07/12/2026, Enrique): fondo oscuro con un brillo rojo, el número 1 en una
tarjeta grande arriba y los otros cuatro en una rejilla de 2×2, cada uno con la foto del producto recortada, el
precio de hoy en rojo grande, el de antes tachado y el descuento en una píldora. Al pie, la marca y el canal.

Se usa para el resumen de la noche de Caza Chollos (Telegram y WhatsApp) y para X. Mismo criterio que las tarjetas
de los errores: la foto del producto tal cual, solo se le quita el fondo blanco para que flote sobre la tarjeta.

    python top5_bento.py out.jpg            # imagen de ejemplo
    python top5_bento.py out.jpg --video    # y la versión animada (mp4)
"""
from __future__ import annotations

import io
import re
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

import marco_canal as mc

ROOT = Path(__file__).resolve().parent
S = 2                       # se dibuja a 2x y se reduce: texto y curvas finos
W = H = 1080
FONDO = (13, 13, 15)
TARJETA = (28, 28, 31)
BORDE = (54, 54, 59)
BLANCO = (255, 255, 255)
GRIS = (150, 150, 158)
GRIS_TACHADO = (128, 128, 136)
ROJO = mc.ROJO
CANAL = {"cazachollos": ("Caza Chollos", "t.me/cazachollos_com"),
         "whatsapp": ("Caza Chollos", "Canal de WhatsApp"),
         "caza_errores": ("Caza Errores", "t.me/caza_errores")}


def _f(size: float, peso: bytes = b"Bold", italic: bool = False):
    import resumen_semanal
    return resumen_semanal._f(round(size * S), peso, italic)


def _eur(v: float) -> str:
    entero = abs(v - round(v)) < 0.005 and v >= 100
    txt = f"{v:,.0f}" if entero else f"{v:,.2f}"
    return txt.replace(",", "X").replace(".", ",").replace("X", ".") + "€"


def _titulo(t: str) -> str:
    import resumen_imagen
    return resumen_imagen._titulo(t)


def _lineas(d, texto: str, font, ancho: float, maximo: int) -> list[str]:
    import resumen_imagen
    return resumen_imagen._lineas(d, texto, font, ancho, maximo)


# ---------------------------------------------------------------- fotos

def _descargar(url: str) -> Image.Image | None:
    if not url:
        return None
    try:
        if url.startswith("http"):
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 caza-chollos-bot"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return Image.open(io.BytesIO(r.read())).convert("RGB")
        return Image.open(url).convert("RGB")
    except Exception as exc:  # noqa: BLE001 — sin foto, la tarjeta sale igual
        print(f"Top 5: sin foto ({exc})")
        return None


def recortar(foto: Image.Image) -> Image.Image:
    """Quita el fondo blanco que toca los bordes (fotos de Amazon) y deja el producto en RGBA, ajustado a su caja.
    Si el recorte se come casi todo o casi nada, va la foto entera con las esquinas redondeadas."""
    foto = foto.convert("RGB")
    foto.thumbnail((900, 900), Image.LANCZOS)
    w, h = foto.size
    claro = Image.eval(foto.convert("L"), lambda v: 255 if v >= 243 else 0)
    # fondo = lo claro conectado con el borde (relleno desde muchos puntos del contorno)
    marca = claro.copy()
    puntos = [(x, 0) for x in range(0, w, 8)] + [(x, h - 1) for x in range(0, w, 8)] + \
             [(0, y) for y in range(0, h, 8)] + [(w - 1, y) for y in range(0, h, 8)]
    for p in puntos:
        if marca.getpixel(p) == 255:
            ImageDraw.floodfill(marca, p, 128)
    fondo = Image.eval(marca, lambda v: 255 if v == 128 else 0)
    quitado = sum(fondo.histogram()[255:]) / (w * h)
    if not 0.08 <= quitado <= 0.92:
        alfa = Image.new("L", (w, h), 0)
        ImageDraw.Draw(alfa).rounded_rectangle((0, 0, w - 1, h - 1), round(min(w, h) * 0.08), fill=255)
    else:
        alfa = ImageChops.invert(fondo).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2))
    rgba = foto.convert("RGBA")
    rgba.putalpha(alfa)
    caja = alfa.point(lambda v: 255 if v > 20 else 0).getbbox()
    return rgba.crop(caja) if caja else rgba


def _encajar(im: Image.Image, caja: tuple) -> tuple[Image.Image, tuple[int, int]]:
    x0, y0, x1, y1 = caja
    escala = min((x1 - x0) / im.width, (y1 - y0) / im.height)
    nuevo = im.resize((max(1, round(im.width * escala)), max(1, round(im.height * escala))), Image.LANCZOS)
    return nuevo, (round(x0 + (x1 - x0 - nuevo.width) / 2), round(y0 + (y1 - y0 - nuevo.height) / 2))


# ---------------------------------------------------------------- dibujo

class Lienzo:
    """Lleva la cuenta de cada texto y su caja para revisar que nada se sale ni se pisa."""

    def __init__(self, im: Image.Image):
        self.im, self.d = im, ImageDraw.Draw(im)
        self.textos: list[tuple[str, str, tuple]] = []
        self.cajas: dict[str, tuple] = {"lienzo": (0, 0, W * S, H * S)}

    def texto(self, nombre, padre, xy, txt, font, fill, anchor="ls"):
        self.d.text(xy, txt, font=font, fill=fill, anchor=anchor)
        self.textos.append((nombre, padre, self.d.textbbox(xy, txt, font=font, anchor=anchor)))


def _fondo() -> Image.Image:
    im = Image.new("RGB", (W * S, H * S), FONDO)
    brillo = Image.new("L", (W * S, H * S), 0)
    ImageDraw.Draw(brillo).ellipse((W * S * 0.38, -H * S * 0.42, W * S * 1.32, H * S * 0.42), fill=150)
    brillo = brillo.filter(ImageFilter.GaussianBlur(170 * S))
    im.paste(Image.new("RGB", im.size, (150, 18, 36)), (0, 0), brillo)
    return im


def _pildora(L: Lienzo, nombre, padre, x, y, texto: str, size: float, anchor="l"):
    """Píldora roja con el descuento; (x, y) es el borde izquierdo (o derecho con anchor='r') y el centro."""
    font = _f(size, b"ExtraBold")
    pw = L.d.textlength(texto, font=font) + 26 * S
    ph = size * 1.5 * S
    x0 = x if anchor == "l" else x - pw
    caja = (x0, y - ph / 2, x0 + pw, y + ph / 2)
    L.d.rounded_rectangle(caja, ph / 2, fill=ROJO)
    L.texto(nombre, padre, ((caja[0] + caja[2]) / 2, y + 1 * S), texto, font, BLANCO, "mm")
    return caja


def _tachado(L: Lienzo, nombre, padre, xy, valor: float, size: float):
    font = _f(size, b"SemiBold")
    txt = _eur(valor)
    L.texto(nombre, padre, xy, txt, font, GRIS_TACHADO, "ls")
    x0, y0, x1, y1 = L.d.textbbox(xy, txt, font=font, anchor="ls")
    yc = (y0 + y1) / 2 + 1 * S
    L.d.line((x0 - 2 * S, yc, x1 + 2 * S, yc), fill=GRIS_TACHADO, width=round(2.2 * S))


def _precio_font(L: Lienzo, txt: str, size: float, ancho: float):
    while size > 20 and L.d.textlength(txt, font=_f(size, b"Black", True)) > ancho:
        size -= 2
    return _f(size, b"Black", True)


def _tarjeta(item: dict, i: int, caja_px: tuple, grande: bool, foto: Image.Image | None):
    """Capa RGBA de una tarjeta (tamaño de su caja) y su lienzo para revisar textos."""
    x0, y0, x1, y1 = (round(v * S) for v in caja_px)
    w, h = x1 - x0, y1 - y0
    capa = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    L = Lienzo(capa)
    L.cajas = {"tarjeta": (0, 0, w, h)}
    L.d.rounded_rectangle((0, 0, w - 1, h - 1), 26 * S, fill=TARJETA + (255,), outline=BORDE + (255,), width=2 * S)
    pad = 30 * S if grande else 24 * S
    # foto a la derecha
    ancho_foto = w * (0.40 if grande else 0.38)
    caja_foto = (w - pad - ancho_foto, pad + (8 * S if grande else 26 * S), w - pad, h - pad)
    if foto is not None:
        f, pos = _encajar(foto, tuple(round(v) for v in caja_foto))
        sombra = Image.new("RGBA", f.size, (0, 0, 0, 0))
        sombra.putalpha(f.getchannel("A").point(lambda v: round(v * 0.45)))
        sombra = sombra.filter(ImageFilter.GaussianBlur(10 * S))
        capa.alpha_composite(sombra, (pos[0] + 6 * S, pos[1] + 10 * S))
        capa.alpha_composite(f, pos)
    ancho_txt = caja_foto[0] - pad - 14 * S
    # puesto y tienda
    fy = pad + (26 if grande else 22) * S
    L.texto(f"puesto_{i}", "tarjeta", (pad, fy), str(i + 1), _f(30 if grande else 24, b"Black"), ROJO)
    xs = pad + L.d.textlength(str(i + 1), font=_f(30 if grande else 24, b"Black")) + 12 * S
    L.texto(f"tienda_{i}", "tarjeta", (xs, fy), "Amazon", _f(24 if grande else 20, b"SemiBold"), GRIS)
    # nombre
    ft = _f(38 if grande else 27, b"ExtraBold")
    paso = (45 if grande else 33) * S
    lineas = _lineas(L.d, _titulo(item.get("title") or ""), ft, ancho_txt, 2)
    ty = fy + (48 if grande else 40) * S
    for j, linea in enumerate(lineas):
        L.texto(f"nombre_{i}_{j}", "tarjeta", (pad, ty + j * paso), linea, ft, BLANCO)
    # precios
    precio = float(item["price"])
    ref = float(item["reference"]) if item.get("reference") else None
    pct = round(float(item.get("discount") or (100 * (1 - precio / ref) if ref else 0)))
    if grande:
        base = h - pad - 6 * S
        fp = _precio_font(L, _eur(precio), 92, ancho_txt * 0.62)
        L.texto(f"precio_{i}", "tarjeta", (pad, base), _eur(precio), fp, ROJO)
        xp = L.d.textbbox((pad, base), _eur(precio), font=fp, anchor="ls")[2] + 22 * S
        if pct > 0:
            _pildora(L, f"dto_{i}", "tarjeta", xp, base - 54 * S, f"-{pct}%", 24)
        if ref:
            _tachado(L, f"antes_{i}", "tarjeta", (xp + 4 * S, base - 6 * S), ref, 24)
    else:
        # abajo, en una fila, la píldora del descuento y el precio de antes tachado; encima, el precio de hoy
        yc = h - pad - 16 * S
        xa = pad
        if pct > 0:
            caja_p = _pildora(L, f"dto_{i}", "tarjeta", pad, yc, f"-{pct}%", 20)
            xa = caja_p[2] + 14 * S
        if ref:
            _tachado(L, f"antes_{i}", "tarjeta", (xa, yc + 8 * S), ref, 21)
        fp = _precio_font(L, _eur(precio), 54, ancho_txt)
        L.texto(f"precio_{i}", "tarjeta", (pad, yc - 30 * S), _eur(precio), fp, ROJO)
    return capa, L, (x0, y0)


def revisar(lienzos: list[Lienzo]) -> list[str]:
    fallos = []
    for L in lienzos:
        for n, padre, (x0, y0, x1, y1) in L.textos:
            px0, py0, px1, py1 = L.cajas[padre]
            m = 0 if padre == "lienzo" else 8 * S
            if x0 < px0 + m or y0 < py0 + m or x1 > px1 - m or y1 > py1 - m:
                fallos.append(f"{n} se sale de {padre}")
        for k, (a, _, ba) in enumerate(L.textos):
            for b, _, bb in L.textos[k + 1:]:
                if ba[0] < bb[2] and bb[0] < ba[2] and ba[1] < bb[3] and bb[1] < ba[3]:
                    fallos.append(f"{a} pisa {b}")
    return fallos


CAJAS = [(40, 180, 1040, 452),
         (40, 466, 532, 722), (548, 466, 1040, 722),
         (40, 736, 532, 992), (548, 736, 1040, 992)]


def piezas(items: list[dict], now: datetime, canal: str = "cazachollos", titulo: str | None = None,
           fotos: list | None = None):
    """Base (fondo, cabecera y pie) y la capa de cada tarjeta. Devuelve (base, [(capa, pos)], lienzos)."""
    elegidos = [i for i in items if i.get("price") is not None][:5]
    base = _fondo()
    L = Lienzo(base)
    n = len(elegidos)
    L.texto("titulo", "lienzo", (48 * S, 112 * S), titulo or f"TOP {n} chollos de hoy", _f(68, b"Black"), BLANCO)
    nombre, handle = CANAL.get(canal, CANAL["cazachollos"])
    L.texto("sub", "lienzo", (50 * S, 160 * S), f"Los más bestias del día en {nombre} · precios a las {now:%H:%M}",
            _f(26, b"SemiBold"), (205, 205, 212))
    # pie: águila + marca a la izquierda, canal a la derecha
    yp = 1040 * S
    L.d.line((40 * S, 1008 * S, 1040 * S, 1008 * S), fill=(48, 48, 53), width=2 * S)
    aguila = Image.open(ROOT / "assets" / "logos" / "aguila.png").convert("RGBA")
    aguila = aguila.resize((round(aguila.width * 44 * S / aguila.height), 44 * S), Image.LANCZOS)
    rojo = Image.new("RGBA", aguila.size, ROJO + (255,))
    rojo.putalpha(aguila.getchannel("A"))  # el águila en el rojo de la marca, que en negro no se ve sobre el fondo
    aguila = rojo
    base.paste(aguila, (40 * S, yp - 22 * S - 4 * S), aguila)
    L.texto("marca", "lienzo", (40 * S + aguila.width + 12 * S, yp + 10 * S), nombre, _f(32, b"Black"), BLANCO)
    L.texto("canal", "lienzo", (1040 * S, yp + 8 * S), f"Únete gratis · {handle}", _f(25, b"Bold"), BLANCO, "rs")
    capas, lienzos = [], [L]
    if fotos is None:
        fotos = [_descargar(it.get("image") or "") for it in elegidos]
    for i, it in enumerate(elegidos):
        foto = recortar(fotos[i]) if fotos[i] is not None else None
        capa, LT, pos = _tarjeta(it, i, CAJAS[i] if n >= 3 or i == 0 else CAJAS[i], i == 0, foto)
        capas.append((capa, pos))
        lienzos.append(LT)
    return base, capas, lienzos


def componer(base: Image.Image, capas: list, t: float | None = None) -> Image.Image:
    """Imagen final (1080×1080). Con «t» (segundos), el cuadro de la animación: las tarjetas suben y aparecen
    una tras otra."""
    import animacion
    im = base.convert("RGBA")
    for i, (capa, (x, y)) in enumerate(capas):
        a = 1.0 if t is None else animacion.ease((t - (0.15 + 0.22 * i)) / 0.5)
        if a <= 0:
            continue
        c = capa if a >= 1 else capa.copy()
        if a < 1:
            c.putalpha(c.getchannel("A").point(lambda v: round(v * a)))
        im.alpha_composite(c, (x, y + round((1 - a) * 40 * S)))
    return im.convert("RGB").resize((W, H), Image.LANCZOS)


def crear(items: list[dict], now: datetime, out: Path, canal: str = "cazachollos", titulo: str | None = None) -> Path | None:
    """Imagen fija. None con menos de 2 productos o si algo se sale o se pisa."""
    if len([i for i in items if i.get("price") is not None]) < 2:
        return None
    base, capas, lienzos = piezas(items, now, canal, titulo)
    fallos = revisar(lienzos)
    if fallos:
        print(f"Top 5: la imagen no pasa la revisión ({'; '.join(fallos)})")
        return None
    return mc.guardar(componer(base, capas), out, quality=95)


FPS, DUR, PAUSA = 25, 1.9, 3.0


def crear_video(items: list[dict], now: datetime, out: Path, canal: str = "cazachollos",
                titulo: str | None = None) -> Path | None:
    import animacion
    if len([i for i in items if i.get("price") is not None]) < 2:
        return None
    base, capas, lienzos = piezas(items, now, canal, titulo)
    if revisar(lienzos):
        return None
    mc.guardar(componer(base, capas), out.with_suffix(".jpg"), quality=95)
    cuadros = (componer(base, capas, i / FPS) for i in range(int(DUR * FPS) + 1))
    return animacion.mp4(cuadros, out, FPS, pausa=PAUSA)


if __name__ == "__main__":
    import json
    import sys
    from zoneinfo import ZoneInfo
    estado = json.loads((ROOT / "state" / "canal_nube.json").read_text(encoding="utf-8"))
    posts = sorted((p for p in estado["posts"] if p.get("reference") and p.get("image")),
                   key=lambda p: -(1 - float(p["price"]) / float(p["reference"])))[:5]
    ejemplo = [{"title": p["title"], "price": float(p["price"]), "reference": float(p["reference"]),
                "image": p["image"]} for p in posts]
    ahora = datetime.now(ZoneInfo("Europe/Madrid")).replace(hour=23, minute=59)
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "output/top5_bento.jpg")
    print(crear(ejemplo, ahora, out))
    if "--video" in sys.argv:
        print(crear_video(ejemplo, ahora, out.with_suffix(".mp4")))
