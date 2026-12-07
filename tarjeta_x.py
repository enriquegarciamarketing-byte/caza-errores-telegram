"""GIF para tweets de X (08/12/2026, Enrique): errores en columnas (la distribución del primer fijado) con la línea
gráfica del resumen semanal: marco de Caza Errores con su pestaña, tarjetas blancas, % en rojo, precio de antes
tachado, píldora roja con el precio contando hacia abajo y pie rojo con Telegram. Sin fotos de Amazon (las normas de
afiliados no dejan collages; 08/12/2026, Enrique: «las tarjetas con foto del producto sí o sí», así que cada columna
lleva la foto recortada de la tarjeta del canal, la de vista_previa en state/premium_manual.json). Cambia ITEMS
(3 o 4), TITULO y SUB y ejecuta:
    python tarjeta_x.py carpeta_salida carpeta_con_las_tarjetas_jpg
Saca tarjeta_x.jpg (fija) y tarjeta_x.gif (animada, para subir a X como GIF, no como vídeo)."""
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import animacion
import marco_canal as mc
import resumen_imagen as ri
from resumen_semanal import Lienzo, _degradado_redondo, _icono

DARK, GREY, BORDER = ri.DARK, ri.GREY, ri.BORDER
PISTA = (240, 239, 235)
_f, _eur = ri._f, ri._eur

TITULO = "Errores de un solo día"
SUB = "Lo que saltó en Caza Errores el lunes 7 dic · precio al publicar"
KICK = "AL MOMENTO"
PIE, PIE_LINK = "Avisos gratis al momento", "t.me/caza_errores"
# (nombre corto, tarjeta del canal en JPG (vista_previa) o icono de assets/emoji, precio de antes, de hoy, % dto)
ITEMS = [
    ("Kärcher LTR 36-33", "B084KCMBRF-85e1be6c1c.jpg", 149.95, 16.33, 89),
    ("Casco Black Crevice", "B07XLRNJ5W-6793ed6465.jpg", 120.54, 10.65, 91),
    ("Placa MSI B850 WiFi", "B0DQBT2DZ8-8adc2f5fda.jpg", 233.40, 28.00, 88),
    ("Fellowes Lotus LT", "B0866858RM-8b0f9b3a8f.jpg", 319.19, 51.15, 84),
]
FOTOS = Path(".")  # carpeta donde están las tarjetas JPG (se cambia por argumento)
_cache = {}


def foto(ruta: Path, ancho: int, alto: int) -> Image.Image:
    """La foto del producto recortada de la tarjeta del canal (zona entre la pestaña y la gráfica, sin el blanco)."""
    k = (str(ruta), ancho, alto)
    if k not in _cache:
        im = Image.open(ruta).convert("RGB")
        u = im.width / 1060
        reg = im.crop((round(60 * u), round(118 * u), round(1000 * u), round(555 * u)))
        dif = ImageChops.difference(reg, Image.new("RGB", reg.size, "white")).convert("L").point(
            lambda v: 255 if v > 40 else 0)
        reg = reg.crop(dif.getbbox() or (0, 0, reg.width, reg.height))
        e = min(ancho / reg.width, alto / reg.height)
        _cache[k] = reg.resize((max(1, round(reg.width * e)), max(1, round(reg.height * e))), Image.LANCZOS)
    return _cache[k]


def lienzo(t=None):
    def k(a, dur):
        return 1.0 if t is None else animacion.ease((t - a) / dur)

    W, H, mx = 1000, 472, 40
    rojo = mc.PALETAS["rojo"]["marco"]
    L = Lienzo(Image.new("RGB", (W, H), "white"))
    L.contenedores["lienzo"] = (0, 0, W, H)

    # ---- Cabecera: rayo + título, subtítulo y kicker
    rx, ly = mx + 2, 8
    L.d.polygon([(rx + 19, ly), (rx, ly + 26), (rx + 13, ly + 26), (rx + 7, ly + 45), (rx + 28, ly + 16),
                 (rx + 15, ly + 16)], fill=mc.ROJO)
    L.marca("rayo", "lienzo", (rx, ly, rx + 28, ly + 45))
    L.texto("titulo", "lienzo", (mx + 42, 46), TITULO, _f(42, b"Black"), DARK)
    L.texto("sub", "lienzo", (mx, 78), SUB, _f(20, b"SemiBold"), GREY)
    fk = _f(16, b"ExtraBold")
    kw = L.d.textlength(KICK, font=fk) + 30
    kick = (W - mx - kw, 14, W - mx, 48)
    L.d.rounded_rectangle(kick, 17, outline=mc.ROJO, width=3)
    L.d.text(((kick[0] + kick[2]) / 2, 31.5), KICK, font=fk, fill=mc.ROJO, anchor="mm")
    L.marca("kick", "lienzo", kick)

    # ---- Columnas
    n, gap = len(ITEMS), 18
    cw = (W - 2 * mx - (n - 1) * gap) / n
    y0, y1 = 94, 388
    fn = _f(21, b"ExtraBold")
    for i, (nombre, icono, ref, final, dto) in enumerate(ITEMS):
        a = k(0.15 + 0.2 * i, 0.5)
        if a <= 0:
            continue
        x0 = mx + i * (cw + gap)
        dy = (1 - a) * 28
        caja = (x0, y0 + dy, x0 + cw, y1 + dy)
        m = Image.new("L", L.im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((caja[0], caja[1] + 10, caja[2], caja[3] + 10), 26, fill=round(34 * a))
        L.im.paste((70, 70, 70), (0, 0), m.filter(ImageFilter.GaussianBlur(14)))
        L.d.rounded_rectangle(caja, 26, fill="white", outline=BORDER, width=2)
        nc = f"col_{i}"
        L.contenedores[nc] = caja
        cx = (caja[0] + caja[2]) / 2
        # foto del producto (o icono si no hay tarjeta)
        if icono.endswith(".jpg"):
            fh, fw = 124, cw - 28
            ph_ = foto(FOTOS / icono, round(fw), fh)
            L.im.paste(ph_, (round(cx - ph_.width / 2), round(caja[1] + 12 + (fh - ph_.height) / 2)))
            L.marca(f"foto_{i}", nc, (cx - fw / 2, caja[1] + 12, cx + fw / 2, caja[1] + 12 + fh))
            ty = caja[1] + 12 + fh + 12
            maxl = 1
        else:
            r, cyi = 30, caja[1] + 22 + 30
            L.d.ellipse((cx - r, cyi - r, cx + r, cyi + r), fill=PISTA)
            ic = _icono(icono, 32)
            L.im.paste(ic, (round(cx - ic.width / 2), round(cyi - ic.height / 2)), ic)
            L.marca(f"icono_{i}", nc, (cx - r, cyi - r, cx + r, cyi + r))
            ty = cyi + r + 12
            maxl = 2
        fni = fn
        if maxl == 1:  # una sola línea: se encoge la letra antes que cortar el nombre
            sz = 21
            while L.d.textlength(nombre, font=_f(sz, b"ExtraBold")) > cw - 24 and sz > 16:
                sz -= 1
            fni = _f(sz, b"ExtraBold")
        lineas = ri._lineas(L.d, nombre, fni, cw - 24, maxl)
        for j, lin in enumerate(lineas):
            L.texto(f"nombre_{i}_{j}", nc, (cx, ty + j * 27), lin, fni, DARK, "mt")
        # % y antes tachado
        ym = caja[1] + (186 if maxl == 1 else 160)
        pct = f"-{dto}%"
        fd = _f(19, b"ExtraBold")
        bw = L.d.textlength(pct, font=fd) + 22
        fa = _f(19, b"Bold")
        antes = _eur(ref)
        aw = L.d.textlength(antes, font=fa)
        xm = cx - (bw + 10 + aw) / 2
        kd = 1.0 if t is None else animacion.back((t - (1.3 + 0.2 * i)) / 0.35)
        if t is None or t >= 1.3 + 0.2 * i:
            ccx, ccy = xm + bw / 2, ym + 13
            hw, hh = bw / 2 * kd, 13 * kd
            if hw > 6:
                L.d.rounded_rectangle((ccx - hw, ccy - hh, ccx + hw, ccy + hh), max(1, hh), fill=mc.ROJO)
                L.d.text((ccx, ccy + 1), pct, font=_f(max(6, round(19 * kd)), b"ExtraBold"), fill="white",
                         anchor="mm")
        L.marca(f"dto_{i}", nc, (xm, ym, xm + bw, ym + 26))
        xa = xm + bw + 10
        L.texto(f"antes_{i}", nc, (xa, ym + 14), antes, fa, (120, 120, 120), "lm")
        L.d.line((xa - 2, ym + 15, xa + aw + 2, ym + 15), fill=(90, 90, 90), width=2)
        # píldora con el precio de hoy, que baja contando
        ph = 54
        p0, p1 = caja[0] + 16, caja[2] - 16
        pcy = caja[3] - 14 - ph / 2
        _degradado_redondo(L.im, (p0, pcy - ph / 2, p1, pcy + ph / 2), ph / 2, rojo, (150, 20, 40))
        L.marca(f"pildora_{i}", nc, (p0, pcy - ph / 2, p1, pcy + ph / 2))
        q = k(0.5 + 0.2 * i, 1.0)
        val = final if q >= 1 else ref - (ref - final) * q
        size = 38
        while _f(size, b"Black", True).getlength(_eur(ref)) > (p1 - p0) - 28 and size > 18:
            size -= 2
        L.d.text(((p0 + p1) / 2, pcy + 2), _eur(val), font=_f(size, b"Black", True), fill="white", anchor="mm")

    # ---- Pie rojo con Telegram
    fy0, fy1 = 408, 458
    _degradado_redondo(L.im, (mx, fy0, W - mx, fy1), 27, rojo)
    L.contenedores["pie"] = (mx, fy0, W - mx, fy1)
    r = 18
    cx, cy = mx + 14 + r, (fy0 + fy1) / 2
    L.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill="white")
    g = mc._glifo("telegram", 19)
    L.im.paste(rojo[1], (round(cx - g.width / 2 - 1), round(cy - g.height / 2)), g)
    L.marca("pie_icono", "pie", (cx - r, cy - r, cx + r, cy + r))
    L.texto("pie_texto", "pie", (cx + r + 14, cy), PIE, _f(25, b"ExtraBold"), (255, 255, 255), "lm")
    L.texto("pie_link", "pie", (W - mx - 26, cy), PIE_LINK, _f(23, b"Bold"), (255, 255, 255), "rm")
    # 16:9 como el primer fijado (08/12/2026, Enrique: «que no sea cuadrado»): 1060×596 → 1280×720
    return mc.enmarcar_canal(L.im, "caza_errores").resize((1280, 720), Image.LANCZOS), L


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    im, L = lienzo()
    fallos = ri.revisar_top(L)
    print("revisión:", "; ".join(fallos) if fallos else "ok", im.size)
    mc.guardar(im, out / "tarjeta_x.jpg", quality=95)
    fps, dur = 15, 2.6
    frames = [lienzo(i / fps)[0].convert("RGB") for i in range(int(dur * fps) + 1)]
    pal = frames[-1].quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    q = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    tiempos = [round(1000 / fps)] * (len(q) - 1) + [4000]
    q[0].save(out / "tarjeta_x.gif", save_all=True, append_images=q[1:], duration=tiempos, loop=0, optimize=True,
              disposal=1)
    print(out / "tarjeta_x.gif", (out / "tarjeta_x.gif").stat().st_size)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        FOTOS = Path(sys.argv[2])
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "output"))
