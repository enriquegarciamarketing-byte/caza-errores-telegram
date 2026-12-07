"""Top 5 del día en formato «bento» (07/12/2026, Enrique): el número 1 en una tarjeta grande arriba y los otros
cuatro en una rejilla de 2×2, cada uno con la foto del producto, el precio en la píldora roja de la marca, el
descuento y el precio de antes tachado. Distribución sacada de un ejemplo que le gustó, pero con su marca:

- Guía de marca de Caza Chollos (30/11/2026): rojo #FF2540, degradado #FF4A5E → #FF2540 → #D4122E, rojo de texto
  #D90F2C para letra pequeña sobre blanco, negro #1D1F20 y blanco. Figtree (ExtraBold/Black en titulares).
  Caza Chollos va en rojo y blanco. El logo es el de los archivos (assets/logos/logo-caza-chollos.png, sacado del
  logo.svg del pack de marca), nunca reescrito con una fuente.
- Como todas las imágenes de los canales, dentro del marco del canal con su pestaña (marco_canal).
- La foto del producto va tal cual, sin retocar (fondo blanco sobre tarjeta blanca).

Se usa para el resumen de la noche de Caza Chollos (Telegram y WhatsApp) y para X.

    python top5_bento.py out.jpg [--fotos carpeta] [--video]
"""
from __future__ import annotations

import io
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

import marco_canal as mc

ROOT = Path(__file__).resolve().parent
S = 2                       # se dibuja a 2x y se reduce: texto y curvas finos
W = H = 1000                # la tarjeta de siempre; el marco del canal va por fuera
FONDO = (247, 246, 242)
BLANCO = (255, 255, 255)
NEGRO = (29, 31, 32)        # #1D1F20
GRIS = (120, 122, 126)
GRIS_TACHADO = (138, 140, 144)
BORDE = (232, 230, 226)
ROJO = mc.ROJO              # #FF2540
ROJO_TEXTO = (217, 15, 44)  # #D90F2C
DEGRADADO = mc.PALETAS["rojo"]["marco"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
PIE = {"cazachollos": "Únete gratis en t.me/cazachollos_com",
       "whatsapp": "Lo mejor del día, en el canal de WhatsApp",
       "caza_errores": "Únete gratis en t.me/cazachollos_com"}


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


def _degradado(im: Image.Image, caja, radio: float, colores=DEGRADADO) -> None:
    import resumen_semanal
    resumen_semanal._degradado_redondo(im, tuple(round(v) for v in caja), round(radio), colores, None)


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


def ajustar(foto: Image.Image) -> Image.Image:
    """Solo recorta el margen blanco sobrante alrededor del producto (la foto no se retoca)."""
    foto = foto.convert("RGB")
    dif = ImageChops.difference(foto, Image.new("RGB", foto.size, BLANCO)).convert("L")
    caja = dif.point(lambda v: 255 if v > 18 else 0).getbbox()
    if not caja:
        return foto
    m = round(max(foto.size) * 0.02)
    return foto.crop((max(0, caja[0] - m), max(0, caja[1] - m), min(foto.width, caja[2] + m),
                      min(foto.height, caja[3] + m)))


def _encajar(im: Image.Image, caja: tuple) -> tuple[Image.Image, tuple[int, int]]:
    x0, y0, x1, y1 = caja
    escala = min((x1 - x0) / im.width, (y1 - y0) / im.height)
    nuevo = im.resize((max(1, round(im.width * escala)), max(1, round(im.height * escala))), Image.LANCZOS)
    return nuevo, (round(x0 + (x1 - x0 - nuevo.width) / 2), round(y0 + (y1 - y0 - nuevo.height) / 2))


# ---------------------------------------------------------------- dibujo

class Lienzo:
    """Lleva la cuenta de cada texto y su caja para revisar que nada se sale ni se pisa."""

    def __init__(self, im: Image.Image, caja: tuple):
        self.im, self.d = im, ImageDraw.Draw(im)
        self.textos: list[tuple[str, tuple]] = []
        self.caja = caja

    def texto(self, nombre, xy, txt, font, fill, anchor="ls"):
        self.d.text(xy, txt, font=font, fill=fill, anchor=anchor)
        self.textos.append((nombre, self.d.textbbox(xy, txt, font=font, anchor=anchor)))


def _tachado(L: Lienzo, nombre, xy, valor: float, size: float, anchor="ls"):
    font = _f(size, b"Bold")
    txt = _eur(valor)
    L.texto(nombre, xy, txt, font, GRIS_TACHADO, anchor)
    x0, y0, x1, y1 = L.d.textbbox(xy, txt, font=font, anchor=anchor)
    yc = (y0 + y1) / 2 + 1 * S
    L.d.line((x0 - 2 * S, yc, x1 + 2 * S, yc), fill=GRIS_TACHADO, width=round(2 * S))


def _badge(L: Lienzo, nombre, x, yc, pct: int, size: float):
    """Descuento en rojo sólido con el texto en blanco."""
    font = _f(size, b"ExtraBold")
    txt = f"-{pct}%"
    bw = L.d.textlength(txt, font=font) + 22 * S
    bh = size * 1.45 * S
    caja = (x, yc - bh / 2, x + bw, yc + bh / 2)
    L.d.rounded_rectangle(caja, bh / 2, fill=ROJO)
    L.texto(nombre, ((caja[0] + caja[2]) / 2, yc + 1 * S), txt, font, BLANCO, "mm")
    return caja


def _pildora_precio(L: Lienzo, nombre, x, yc, precio: float, size: float, ancho_max: float):
    """La píldora de precio de la marca: degradado rojo y el precio en blanco (como en las tarjetas)."""
    txt = _eur(precio)
    while size > 18 and L.d.textlength(txt, font=_f(size, b"Black", True)) + 40 * S > ancho_max:
        size -= 2
    font = _f(size, b"Black", True)
    pw = L.d.textlength(txt, font=font) + 40 * S
    ph = size * 1.42 * S
    caja = (x, yc - ph / 2, x + pw, yc + ph / 2)
    _degradado(L.im, caja, ph / 2)
    L.texto(nombre, ((caja[0] + caja[2]) / 2, yc + 1.5 * S), txt, font, BLANCO, "mm")
    return caja


def _puesto(L: Lienzo, i: int, x, yc, r: float):
    if i == 0:
        _degradado(L.im, (x, yc - r, x + 2 * r, yc + r), r)
    else:
        L.d.ellipse((x, yc - r, x + 2 * r, yc + r), fill=NEGRO)
    L.texto(f"puesto_{i}", (x + r, yc + 1 * S), str(i + 1), _f(r / S * 1.05, b"Black"), BLANCO, "mm")
    return x + 2 * r


def _tarjeta(item: dict, i: int, caja_px: tuple, grande: bool, foto: Image.Image | None):
    """Capa RGBA de una tarjeta (con su sombra) y su lienzo para revisar textos."""
    x0, y0, x1, y1 = (round(v * S) for v in caja_px)
    w, h = x1 - x0, y1 - y0
    m = 16 * S                                      # margen para la sombra
    capa = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
    sombra = Image.new("L", capa.size, 0)
    ImageDraw.Draw(sombra).rounded_rectangle((m, m + 6 * S, m + w, m + h + 6 * S), 24 * S, fill=34)
    capa.paste((70, 70, 70, 255), (0, 0), sombra.filter(ImageFilter.GaussianBlur(9 * S)))
    tarjeta = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    L = Lienzo(tarjeta, (0, 0, w, h))
    L.d.rounded_rectangle((0, 0, w - 1, h - 1), 24 * S, fill=BLANCO + (255,), outline=BORDE + (255,), width=2 * S)
    pad = (28 if grande else 22) * S
    ancho_foto = w * (0.40 if grande else 0.36)
    caja_foto = (w - pad - ancho_foto, pad, w - pad, h - pad)
    if foto is not None:
        f, pos = _encajar(ajustar(foto), tuple(round(v) for v in caja_foto))
        tarjeta.paste(f, pos)
    ancho_txt = caja_foto[0] - pad - 12 * S
    # puesto y tienda
    r = (21 if grande else 16) * S
    cy = pad + r
    xt = _puesto(L, i, pad, cy, r) + 10 * S
    L.texto(f"tienda_{i}", (xt, cy + 1 * S), "Amazon", _f(21 if grande else 18, b"SemiBold"), GRIS, "lm")
    # nombre
    ft = _f(36 if grande else 24, b"ExtraBold")
    paso = (43 if grande else 28) * S
    lineas = _lineas(L.d, _titulo(item.get("title") or ""), ft, ancho_txt, 2)
    ty = cy + r + (48 if grande else 32) * S
    for j, linea in enumerate(lineas):
        L.texto(f"nombre_{i}_{j}", (pad, ty + j * paso), linea, ft, NEGRO)
    # precios: píldora abajo; encima, el descuento y el precio de antes tachado
    precio = float(item["price"])
    ref = float(item["reference"]) if item.get("reference") else None
    pct = round(float(item.get("discount") or (100 * (1 - precio / ref) if ref else 0)))
    tam = 54 if grande else 34
    ph = tam * 1.42 * S
    yc_p = h - pad - ph / 2
    if grande:
        # el 1: píldora grande y, a su derecha, el descuento encima del precio de antes (como en el ejemplo)
        caja_p = _pildora_precio(L, f"precio_{i}", pad, yc_p, precio, tam, ancho_txt * 0.66)
        xd = caja_p[2] + 16 * S
        if pct > 0:
            _badge(L, f"dto_{i}", xd, yc_p - 17 * S, pct, 20)
        if ref and ref > precio:
            _tachado(L, f"antes_{i}", (xd + 2 * S, yc_p + 22 * S), ref, 21, "lm")
    else:
        _pildora_precio(L, f"precio_{i}", pad, yc_p, precio, tam, ancho_txt)
        yc_b = yc_p - ph / 2 - 17 * S
        xa = pad
        if pct > 0:
            xa = _badge(L, f"dto_{i}", pad, yc_b, pct, 16)[2] + 12 * S
        if ref and ref > precio:
            _tachado(L, f"antes_{i}", (xa, yc_b + 1 * S), ref, 17, "lm")
    capa.alpha_composite(tarjeta, (m, m))
    return capa, L, (x0 - m, y0 - m)


def revisar(lienzos: list[Lienzo]) -> list[str]:
    fallos = []
    for L in lienzos:
        px0, py0, px1, py1 = L.caja
        for n, (x0, y0, x1, y1) in L.textos:
            if x0 < px0 or y0 < py0 or x1 > px1 or y1 > py1:
                fallos.append(f"{n} se sale")
        for k, (a, ba) in enumerate(L.textos):
            for b, bb in L.textos[k + 1:]:
                if ba[0] < bb[2] and bb[0] < ba[2] and ba[1] < bb[3] and bb[1] < ba[3]:
                    fallos.append(f"{a} pisa {b}")
    return fallos


CAJAS = [(36, 132, 964, 412),
         (36, 428, 492, 660), (508, 428, 964, 660),
         (36, 676, 492, 908), (508, 676, 964, 908)]


def piezas(items: list[dict], now: datetime, canal: str = "cazachollos", titulo: str | None = None,
           fotos: list | None = None):
    """Base (fondo, cabecera y pie) y la capa de cada tarjeta. Devuelve (base, [(capa, pos)], lienzos)."""
    elegidos = [i for i in items if i.get("price") is not None][:5]
    base = Image.new("RGB", (W * S, H * S), FONDO)
    L = Lienzo(base, (0, 0, W * S, H * S))
    n = len(elegidos)
    L.texto("titulo", (36 * S, 76 * S), titulo or f"Top {n} chollos de hoy", _f(50, b"Black"), NEGRO)
    L.texto("sub", (37 * S, 112 * S), f"Los más bestias del día · precios a las {now:%H:%M}", _f(22, b"SemiBold"),
            GRIS)
    fecha = f"{now.day} {MESES[now.month - 1].upper()}"
    fk = _f(19, b"ExtraBold")
    kw = L.d.textlength(fecha, font=fk) + 32 * S
    kick = (964 * S - kw, 40 * S, 964 * S, 78 * S)
    L.d.rounded_rectangle(kick, 19 * S, outline=ROJO, width=3 * S)
    L.texto("fecha", ((kick[0] + kick[2]) / 2, 60 * S), fecha, fk, ROJO_TEXTO, "mm")
    # pie: logo de los archivos de marca a la izquierda y el canal a la derecha
    logo = Image.open(ROOT / "assets" / "logos" / "logo-caza-chollos.png").convert("RGBA")
    logo = logo.resize((round(logo.width * 50 * S / logo.height), 50 * S), Image.LANCZOS)
    base.paste(logo, (38 * S, 930 * S), logo)
    L.textos.append(("logo", (38 * S, 930 * S, 38 * S + logo.width, 930 * S + logo.height)))
    L.texto("pie", (964 * S, 956 * S), PIE.get(canal, PIE["cazachollos"]), _f(22, b"Bold"), NEGRO, "rm")
    capas, lienzos = [], [L]
    if fotos is None:
        fotos = [_descargar(it.get("image") or "") for it in elegidos]
    for i, it in enumerate(elegidos):
        capa, LT, pos = _tarjeta(it, i, CAJAS[i], i == 0, fotos[i])
        capas.append((capa, pos))
        lienzos.append(LT)
    return base, capas, lienzos


def componer(base: Image.Image, capas: list, canal: str = "cazachollos", t: float | None = None) -> Image.Image:
    """Imagen final dentro del marco del canal. Con «t» (segundos), el cuadro de la animación: las tarjetas
    suben y aparecen una tras otra."""
    import animacion
    im = base.convert("RGBA")
    for i, (capa, (x, y)) in enumerate(capas):
        a = 1.0 if t is None else animacion.ease((t - (0.15 + 0.2 * i)) / 0.45)
        if a <= 0:
            continue
        c = capa
        if a < 1:
            c = capa.copy()
            c.putalpha(c.getchannel("A").point(lambda v: round(v * a)))
        im.alpha_composite(c, (x, y + round((1 - a) * 36 * S)))
    return mc.enmarcar_canal(im.convert("RGB").resize((W, H), Image.LANCZOS), canal)


def crear(items: list[dict], now: datetime, out: Path, canal: str = "cazachollos",
          titulo: str | None = None) -> Path | None:
    """Imagen fija. None con menos de 2 productos o si algo se sale o se pisa."""
    if len([i for i in items if i.get("price") is not None]) < 2:
        return None
    base, capas, lienzos = piezas(items, now, canal, titulo)
    fallos = revisar(lienzos)
    if fallos:
        print(f"Top 5: la imagen no pasa la revisión ({'; '.join(fallos)})")
        return None
    return mc.guardar(componer(base, capas, canal), out, quality=95)


FPS, DUR, PAUSA = 25, 1.7, 3.0


def crear_video(items: list[dict], now: datetime, out: Path, canal: str = "cazachollos",
                titulo: str | None = None) -> Path | None:
    import animacion
    if len([i for i in items if i.get("price") is not None]) < 2:
        return None
    base, capas, lienzos = piezas(items, now, canal, titulo)
    if revisar(lienzos):
        return None
    mc.guardar(componer(base, capas, canal), out.with_suffix(".jpg"), quality=95)
    cuadros = (componer(base, capas, canal, i / FPS) for i in range(int(DUR * FPS) + 1))
    return animacion.mp4(cuadros, out, FPS, pausa=PAUSA)


if __name__ == "__main__":
    import sys
    from zoneinfo import ZoneInfo
    ejemplo = [
        {"title": "Antec Caja PC Constellation C8 ATX, cristal templado", "price": 89.99, "reference": 179.90},
        {"title": "Monster Energy Ultra Zero Azúcar, pack de 24 latas de 500 ml", "price": 21.59, "reference": 35.76},
        {"title": "Bosch Professional Bolsa de herramientas mediana", "price": 24.90, "reference": 54.99},
        {"title": "Mars Gaming MC-3T Caja PC ATX blanca con ventilador ARGB", "price": 49.99, "reference": 99.99},
        {"title": "Beats Studio Buds + Auriculares inalámbricos con cancelación de ruido", "price": 99.95,
         "reference": 199.95},
    ]
    carpeta = sys.argv[sys.argv.index("--fotos") + 1] if "--fotos" in sys.argv else ""
    for k, e in enumerate(ejemplo):
        e["discount"] = round(100 * (1 - e["price"] / e["reference"]))
        e["image"] = f"{carpeta}/{k}.jpg" if carpeta else ""
    ahora = datetime.now(ZoneInfo("Europe/Madrid")).replace(hour=23, minute=59)
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "output/top5_bento.jpg")
    print(crear(ejemplo, ahora, out))
    if "--video" in sys.argv:
        print(crear_video(ejemplo, ahora, out.with_suffix(".mp4")))
