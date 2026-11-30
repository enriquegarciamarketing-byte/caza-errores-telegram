"""GIF de venta para X con la marca de Caza Errores (29/11/2026, Enrique: «precio más grande, fuera el historial,
que se vea como un chollo que hay que comprar sí o sí»).

Diseño (hueco blanco del marco de canal, 1208×570):
- Izquierda, de arriba abajo: etiqueta (CHOLLO / MITAD DE PRECIO / ERROR DE PRECIO), precio de antes en gris que se
  tacha (ancla), precio de hoy ENORME en el rojo-naranja de la marca que baja contando (el ojo sigue la bajada),
  píldora verde «AHORRAS X€» (ganancia en euros, concreta) y la hora del precio con «puede cambiar en cualquier
  momento» (urgencia, y la hora la pide Amazon).
- Derecha: sello estrellado con el -% que entra rebotando y gira un poco (el clásico «oferta» que se reconoce
  sin leer).
Solo datos de Amazon (precio de hoy y precio de referencia de la ficha); nada de historial.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
FIGTREE = ROOT / "fonts" / "Figtree[wght].ttf"
W, H = 1208, 570
FPS = 20

INK = (17, 17, 17)
GRIS = (128, 128, 128)
ROJO = (214, 52, 14)          # precio de hoy (rojo-naranja de la marca)
NAR_A, NAR_B = (255, 74, 94), (212, 18, 46)  # 30/11/2026: rojo de marca
VERDE = (22, 150, 72)
BLANCO = (255, 255, 255)

_fc: dict = {}


def font(size: float, peso: bytes = b"Black") -> ImageFont.FreeTypeFont:
    k = (round(size), peso)
    if k not in _fc:
        f = ImageFont.truetype(str(FIGTREE), round(size))
        f.set_variation_by_name(peso)
        _fc[k] = f
    return _fc[k]


def eur(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + "€"


def ease(t): t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3
def back(t):
    t = max(0.0, min(1.0, t)); c = 1.9; return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2
def mezcla(c, a): return tuple(int(255 + (x - 255) * a) for x in c)


def etiqueta(pct: int | None) -> str:
    if pct is None:
        return "PRECIO DE HOY"
    if pct >= 70:
        return "ERROR DE PRECIO"
    if 48 <= pct <= 55:
        return "MITAD DE PRECIO"
    return "CHOLLO"


def _sello(pct: int, r: int = 168) -> Image.Image:
    """Sello estrellado naranja con el -% en blanco, dibujado a 3x para bordes finos."""
    S = 3; R = r * S; n = 22
    size = 2 * R + 40 * S
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    c = size / 2
    pts = []
    for k in range(2 * n):
        rad = R if k % 2 == 0 else R * 0.88
        a = math.pi * k / n - math.pi / 2
        pts.append((c + rad * math.cos(a), c + rad * math.sin(a)))
    mask = Image.new("L", im.size, 0); ImageDraw.Draw(mask).polygon(pts, fill=255)
    sombra = mask.filter(ImageFilter.GaussianBlur(10 * S)).point(lambda v: int(v * 0.35))
    im.paste((120, 30, 0, 255), (0, 6 * S), sombra)
    grad = Image.new("RGB", (size, 1))
    for x in range(size):
        t = x / (size - 1); grad.putpixel((x, 0), tuple(int(a + (b - a) * t) for a, b in zip(NAR_A, NAR_B)))
    grad = grad.resize(im.size).rotate(-35)
    im.paste(grad, (0, 0), mask)
    ImageDraw.Draw(im).ellipse((c - R * 0.74, c - R * 0.74, c + R * 0.74, c + R * 0.74),
                               outline=(255, 255, 255, 120), width=3 * S)
    d = ImageDraw.Draw(im)
    t = f"-{pct}%"
    fs = 150 * S
    while font(fs).getlength(t) > R * 1.3: fs -= 4
    d.text((c, c - 18 * S), t, font=font(fs), fill=BLANCO, anchor="mm")
    d.text((c, c + fs * 0.48), "DE DESCUENTO", font=font(25 * S, b"ExtraBold"), fill=(255, 236, 225), anchor="mm")
    return im.resize((size // S, size // S), Image.LANCZOS)


def _partes(v: float) -> tuple[str, str]:
    return eur(v)[:-1], "€"


def ancho_precio(v: float, fp: float) -> float:
    num, _ = _partes(v)
    return font(fp).getlength(num) + fp * 0.06 + font(fp * 0.72).getlength("€")


def pintar_precio(d, x, base, v, fp, color) -> None:
    """Número enorme y el € algo más pequeño y separado (se lee antes la cifra)."""
    num, sim = _partes(v)
    d.text((x, base), num, font=font(fp), fill=color, anchor="ls")
    d.text((x + font(fp).getlength(num) + fp * 0.06, base), sim, font=font(fp * 0.72), fill=color, anchor="ls")


def frames(current: float, reference: float | None, when: str) -> list[Image.Image]:
    pct = round((reference - current) / reference * 100) if reference and reference > current else None
    X0 = 64
    zona = 640 if pct else 1080            # ancho para el precio grande (a la derecha va el sello)
    fp = 230 if pct else 200
    while ancho_precio(max(current, reference or 0), fp) > zona and fp > 90: fp -= 4
    # pila vertical centrada en el hueco: etiqueta · antes · HOY · ahorro · hora
    alto_hoy = round(fp * 0.73)
    pila = 50 + 26 + (48 + 34 if pct else 0) + alto_hoy + (30 + 66 + 46 if pct else round(fp * 0.2) + 40) + 10
    top = max(36, (H - 14 - pila) // 2)
    y_lbl = top
    base_old = y_lbl + 50 + 26 + 48
    base_hoy = (base_old + 34 if pct else y_lbl + 50 + 30) + alto_hoy
    y_ahorro = base_hoy + 30
    base_hora = (y_ahorro + 66 + 46) if pct else (base_hoy + round(fp * 0.2) + 40)
    sello = _sello(pct) if pct else None
    lbl = etiqueta(pct)
    ahorro = f"AHORRAS {eur(reference - current)}" if pct else None
    # tiempos (s)
    T_LBL, T_OLD, T_TACHA, T_CUENTA, T_SELLO, T_AHORRO, T_HORA = 0.0, 0.25, 0.75, 0.9, 1.9, 2.3, 2.6
    dur = 3.4
    out = []
    for i in range(int(dur * FPS)):
        t = i / FPS
        im = Image.new("RGB", (W, H), BLANCO); d = ImageDraw.Draw(im)
        # 1. etiqueta en píldora negra
        a = ease((t - T_LBL) / 0.35)
        if a > 0:
            f = font(30, b"ExtraBold"); tw = f.getlength(lbl)
            x = X0 - int((1 - a) * 40)
            d.rounded_rectangle((x, y_lbl, x + tw + 44, y_lbl + 50), 25, fill=mezcla(INK, a))
            d.text((x + 22, y_lbl + 26), lbl, font=f, fill=BLANCO, anchor="lm")
        # 2. precio de antes, gris, y se tacha
        if pct:
            a = ease((t - T_OLD) / 0.35)
            if a > 0:
                f = font(64, b"Bold"); txt = eur(reference); tw = f.getlength(txt)
                d.text((X0, base_old), txt, font=f, fill=mezcla(GRIS, a), anchor="ls")
                s = ease((t - T_TACHA) / 0.3)
                if s > 0:
                    d.line((X0 - 4, base_old - 22, X0 - 4 + (tw + 8) * s, base_old - 22), fill=ROJO, width=7)
        # 3. precio de hoy, enorme, contando hacia abajo con un pulso al llegar
        tt = t - T_CUENTA
        if tt >= 0:
            q = ease(tt / 1.0)
            v = (reference or current * 1.6) - ((reference or current * 1.6) - current) * q
            v = round(v, 2) if q < 1 else current
            pulso = 1 + 0.07 * math.sin((tt - 1.0) / 0.45 * math.pi) if 1.0 < tt < 1.45 else 1.0
            pintar_precio(d, X0 - 6, base_hoy, v, fp * pulso, mezcla(ROJO, ease(tt / 0.2)))
        # 4. píldora verde de ahorro
        if ahorro:
            a = ease((t - T_AHORRO) / 0.35)
            if a > 0:
                f = font(38, b"ExtraBold"); tw = f.getlength(ahorro)
                y = y_ahorro + int((1 - a) * 18)
                d.rounded_rectangle((X0, y, X0 + tw + 52, y + 66), 33, fill=mezcla(VERDE, a))
                d.text((X0 + 26, y + 34), ahorro, font=f, fill=BLANCO, anchor="lm")
        # 5. hora del precio + urgencia
        a = ease((t - T_HORA) / 0.4)
        if a > 0:
            d.text((X0, base_hora), f"Precio a {when} · puede cambiar en cualquier momento", font=font(25, b"SemiBold"),
                   fill=mezcla((110, 110, 110), a), anchor="ls")
        # 6. sello del descuento: entra rebotando y girando
        if sello is not None:
            ts = t - T_SELLO
            if ts >= 0:
                k = max(0.05, back(ts / 0.45)); ang = -14 + 6 * ease(ts / 0.45)
                if ts > 0.45: ang = -8 + 2.5 * math.sin((ts - 0.45) * 5) * math.exp(-(ts - 0.45) * 2.5)
                sz = max(1, int(sello.width * k))
                s2 = sello.resize((sz, sz), Image.LANCZOS).rotate(ang, resample=Image.BICUBIC, expand=False)
                cx, cy = 925, 268
                im.paste(s2, (cx - sz // 2, cy - sz // 2), s2)
        out.append(im)
    return out
