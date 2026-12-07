"""GIF para tweets de X (08/12/2026, Enrique): lista de errores con la línea gráfica del resumen semanal (marco de
Caza Errores, filas blancas, píldora roja con el precio contando hacia abajo, pie rojo con Telegram). Sin fotos de
Amazon (las normas de afiliados no dejan collages). Cambia ITEMS, el título y el subtítulo y ejecuta:
    python tarjeta_x.py carpeta_salida
Saca tarjeta_x.jpg (fija) y tarjeta_x.gif (animada, para subir a X como GIF, no como vídeo)."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter
sys.path.insert(0, ".")
import marco_canal as mc, animacion, resumen_imagen as ri
from resumen_semanal import Lienzo, _caja, _degradado_redondo, _icono
DARK, GREY, BORDER = ri.DARK, ri.GREY, ri.BORDER
_f, _eur = ri._f, ri._eur
ITEMS = [
    ("Cortabordes Kärcher LTR 36-33", "bricolaje", 149.95, 16.33, 89),
    ("Casco de esquí Black Crevice Vail con visera", "deporte", 120.54, 10.65, 91),
    ("Placa base MSI B850 Gaming Plus WiFi", "tecnologia", 233.40, 28.00, 88),
    ("Estación de trabajo Fellowes Lotus LT", "otros", 319.19, 51.15, 84),
]
def lienzo(t=None):
    k = lambda a, dur: 1.0 if t is None else animacion.ease((t - a) / dur)
    W = H = 1000; mx = 48; rojo = mc.PALETAS["rojo"]["marco"]
    L = Lienzo(Image.new("RGB", (W, H), "white")); L.contenedores["lienzo"] = (0, 0, W, H)
    # cabecera: rayo + título + kicker
    rx, ly = mx + 2, 30
    L.d.polygon([(rx + 22, ly), (rx, ly + 30), (rx + 15, ly + 30), (rx + 8, ly + 52), (rx + 33, ly + 18), (rx + 17, ly + 18)], fill=mc.ROJO)
    L.marca("rayo", "lienzo", (rx, ly, rx + 33, ly + 52))
    L.texto("titulo", "lienzo", (mx + 50, 74), "Errores de un solo día", _f(52, b"Black"), DARK)
    L.texto("sub", "lienzo", (mx, 114), "Lo que saltó en Caza Errores el lunes 7 dic · precio al publicar", _f(24, b"SemiBold"), GREY)
    fk = _f(18, b"ExtraBold"); txt = "AL MOMENTO"; kw = L.d.textlength(txt, font=fk) + 34
    kick = (W - mx - kw, 36, W - mx, 74)
    L.d.rounded_rectangle(kick, 19, outline=mc.ROJO, width=3)
    L.d.text(((kick[0] + kick[2]) / 2, 55.5), txt, font=fk, fill=mc.ROJO, anchor="mm"); L.marca("kick", "lienzo", kick)
    # filas
    y_ini, y_fin, gap = 150, 900, 18
    n = len(ITEMS); alto = (y_fin - y_ini - (n - 1) * gap) / n
    ft = _f(28, b"ExtraBold")
    for i, (nombre, icono, ref, final, dto) in enumerate(ITEMS):
        y0 = y_ini + i * (alto + gap); y1 = y0 + alto
        a = k(0.15 + 0.22 * i, 0.5)
        if a <= 0: continue
        dx = (1 - a) * 140
        caja = (mx + dx, y0, W - mx + dx, y1)
        m = Image.new("L", L.im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((caja[0], y0 + 10, caja[2], y1 + 10), 30, fill=round(34 * a))
        L.im.paste((70, 70, 70), (0, 0), m.filter(ImageFilter.GaussianBlur(16)))
        L.d.rounded_rectangle(caja, 30, fill="white", outline=BORDER, width=2)
        nc = f"fila_{i}"; L.contenedores[nc] = caja
        cy = (y0 + y1) / 2; r = 34; cx = caja[0] + 28 + r
        L.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(240, 239, 235))
        ic = _icono(icono, 36); L.im.paste(ic, (round(cx - ic.width / 2), round(cy - ic.height / 2)), ic)
        L.marca(f"icono_{i}", nc, (cx - r, cy - r, cx + r, cy + r))
        pw, ph = 250, 76; px1 = caja[2] - 24; px0 = px1 - pw
        tx0, tx1 = cx + r + 22, px0 - 22
        lineas = ri._lineas(L.d, nombre, ft, tx1 - tx0, 2)
        alto_txt = len(lineas) * 34 + 40; ty = cy - alto_txt / 2
        for j, lin in enumerate(lineas):
            L.texto(f"nombre_{i}_{j}", nc, (tx0, ty + j * 34), lin, ft, DARK, "lt")
        ym = ty + len(lineas) * 34 + 10; xm = tx0
        pct = f"-{dto}%"; fd = _f(22, b"ExtraBold"); bw = L.d.textlength(pct, font=fd) + 26
        kd = 1.0 if t is None else animacion.back((t - (1.3 + 0.22 * i)) / 0.35)
        if t is None or t >= 1.3 + 0.22 * i:
            ccx, ccy = xm + bw / 2, ym + 15; hw, hh = bw / 2 * kd, 15 * kd
            if hw > 6:
                L.d.rounded_rectangle((ccx - hw, ccy - hh, ccx + hw, ccy + hh), max(1, hh), fill=mc.ROJO)
                L.d.text((ccx, ccy + 1), pct, font=_f(max(6, round(22 * kd)), b"ExtraBold"), fill="white", anchor="mm")
        L.marca(f"dto_{i}", nc, (xm, ym, xm + bw, ym + 30)); xm += bw + 12
        fa = _f(23, b"Bold"); antes = "antes " + _eur(ref)
        L.texto(f"antes_{i}", nc, (xm, ym + 16), antes, fa, (120, 120, 120), "lm")
        xt = xm + L.d.textlength("antes ", font=fa)
        L.d.line((xt - 2, ym + 17, xm + L.d.textlength(antes, font=fa) + 2, ym + 17), fill=(90, 90, 90), width=2)
        _degradado_redondo(L.im, (px0, cy - ph / 2, px1, cy + ph / 2), ph / 2, rojo, (150, 20, 40))
        L.marca(f"pildora_{i}", nc, (px0, cy - ph / 2, px1, cy + ph / 2))
        q = k(0.5 + 0.22 * i, 1.0); val = final if q >= 1 else ref - (ref - final) * q
        size = 46
        while _f(size, b"Black", True).getlength(_eur(ref)) > pw - 34 and size > 20: size -= 2
        L.d.text(((px0 + px1) / 2, cy + 2), _eur(val), font=_f(size, b"Black", True), fill="white", anchor="mm")
    # pie rojo con Telegram
    fy0, fy1 = 928, 984
    _degradado_redondo(L.im, (mx, fy0, W - mx, fy1), 28, rojo); L.contenedores["pie"] = (mx, fy0, W - mx, fy1)
    r = 19; cx, cy = mx + 14 + r, (fy0 + fy1) / 2
    L.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill="white")
    g = mc._glifo("telegram", 20); L.im.paste(rojo[1], (round(cx - g.width / 2 - 1), round(cy - g.height / 2)), g)
    L.marca("pie_icono", "pie", (cx - r, cy - r, cx + r, cy + r))
    L.texto("pie_texto", "pie", (cx + r + 16, cy), "Avisos gratis al momento", _f(27, b"ExtraBold"), (255, 255, 255), "lm")
    L.texto("pie_link", "pie", (W - mx - 28, cy), "t.me/caza_errores", _f(24, b"Bold"), (255, 255, 255), "rm")
    return mc.enmarcar_canal(L.im, "caza_errores"), L
D = Path(sys.argv[1])
im, L = lienzo(); print("revisión:", ri.revisar_top(L) or "ok", im.size)
mc.guardar(im, D / "tarjeta_x.jpg", quality=95)
FPS, DUR = 15, 2.8
frames = [lienzo(i / FPS)[0] for i in range(int(DUR * FPS) + 1)]
W2 = 720; H2 = round(im.height * W2 / im.width)
frames = [f.convert("RGB").resize((W2, H2), Image.LANCZOS) for f in frames]
# paleta común sacada del cuadro final (sin tramado para que no salga grano en los blancos)
pal = frames[-1].quantize(colors=255, method=Image.Quantize.MEDIANCUT)
q = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
dur = [round(1000 / FPS)] * (len(q) - 1) + [4000]
q[0].save(D / "tarjeta_x.gif", save_all=True, append_images=q[1:], duration=dur, loop=0, optimize=True, disposal=1)
print((D / "tarjeta_x.gif").stat().st_size)
