#!/usr/bin/env python3
"""GIF de la etiqueta de precio (skill caza-chollos-gif), para los tweets que Enrique sube a mano a X.
El precio baja desde el tachado hasta el actual, el descuento sube y se tacha el precio de referencia.
Uso suelto: python3 gif_precio.py spec.json  (ver aviso_x.py para el spec que usa el bot)
"""
import sys, json, math, os, subprocess
from PIL import Image, ImageDraw, ImageFont

# ---------- fuentes (Inter si existe, si no lo que haya) ----------
def _font_path(weight):
    cands = {
        "regular": ["/usr/share/fonts/opentype/inter/Inter-Regular.otf", "/usr/share/fonts/truetype/inter/Inter-Regular.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"],
        "light":   ["/usr/share/fonts/opentype/inter/Inter-Light.otf", "/usr/share/fonts/truetype/inter/Inter-Light.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-ExtraLight.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
        "bold":    ["/usr/share/fonts/opentype/inter/Inter-Bold.otf", "/usr/share/fonts/truetype/inter/Inter-Bold.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"],
    }[weight]
    repo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts",
                        {"regular": "Inter-Regular.otf", "light": "Inter-Light.otf", "bold": "Inter-Bold.otf"}[weight])
    for p in [repo] + cands:
        if os.path.exists(p): return p
    style = {"regular": "Regular", "light": "Light", "bold": "Bold"}[weight]
    try:
        return subprocess.check_output(["fc-match", "-f", "%{file}", f"sans:style={style}"]).decode().strip()
    except Exception:
        return None
_FP = {w: _font_path(w) for w in ("regular", "light", "bold")}
_cache = {}
def font(w, size):
    k = (w, int(size))
    if k not in _cache:
        p = _FP[w]
        _cache[k] = ImageFont.truetype(p, int(size)) if p else ImageFont.load_default()
    return _cache[k]

RED = (204, 12, 57); INK = (15, 17, 17); GREY = (86, 89, 89); BLUE = (33, 98, 161)
SEP = (190, 190, 190); WHITE = (255, 255, 255)
FPS = 20

def ease(t): t = max(0, min(1, t)); return 1 - (1 - t) ** 3
def back(t):
    t = max(0, min(1, t)); c = 1.7; return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2
def blend(c, a): return tuple(int(255 + (x - 255) * a) for x in c)
def eur(c):
    e, cc = divmod(int(c), 100); return f"{e:,}".replace(",", ".") + f",{cc:02d} €"
def euros_int(e): return f"{e:,}".replace(",", ".")

def info(d, cx, cy, col, r=15):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    d.text((cx, cy + 1), "i", font=font("bold", 26), fill=WHITE, anchor="mm")

def price_width(d, cents, big=124, small=50):
    e, cc = divmod(cents, 100)
    return d.textlength(euros_int(e), font=font("regular", big)) + 4 + d.textlength(f"{cc:02d} €", font=font("regular", small))

def draw_price(d, x, base, cents, col, s=1.0, big=124, small=50):
    e, cc = divmod(cents, 100)
    fp = font("regular", big * s); fs = font("regular", small * s)
    t = euros_int(e)
    d.text((x, base), t, font=fp, fill=col, anchor="ls")
    d.text((x + d.textlength(t, font=fp) + 4 * s, base - int(small * 1.28 * s)), f"{cc:02d} €", font=fs, fill=col, anchor="ls")

def draw_line(d, x0, y, tr, ln, link_after=None):
    """Línea tipo '-50 % Precio mediano: 159,99 € (i) | Historial'."""
    fL = font("regular", 40)
    ra = ease(tr / 0.4); q = ease(tr / 1.0); col = blend(GREY, ra)
    x = x0
    if ln.get("disc") is not None:
        d.text((x, y), f"-{round(ln['disc'] * q)} %", font=fL, fill=blend(RED, ra), anchor="ls")
        x += d.textlength(f"-{ln['disc']} %", font=fL) + 14
    d.text((x, y), ln["label"], font=fL, fill=col, anchor="ls"); x += d.textlength(ln["label"], font=fL)
    old = eur(ln["old"]); d.text((x, y), old, font=fL, fill=col, anchor="ls")
    ow = d.textlength(old, font=fL); sp = ease((tr - 0.7) / 0.4)
    if sp > 0: d.line([(x - 2, y - 14), (x - 2 + (ow + 4) * sp, y - 14)], fill=col, width=3)
    info(d, x + ow + 30, y - 14, col)
    if link_after and tr > 0.3:
        la = ease((tr - 0.3) / 0.4); sx = x + ow + 30 + 36
        d.line([(sx, y - 38), (sx, y + 8)], fill=blend(SEP, la), width=2)
        d.text((sx + 22, y), link_after, font=fL, fill=blend(BLUE, la), anchor="ls")

def line_width(d, ln, link_after=None):
    fL = font("regular", 40); w = 0
    if ln.get("disc") is not None: w += d.textlength(f"-{ln['disc']} %", font=fL) + 14
    w += d.textlength(ln["label"] + eur(ln["old"]), font=fL) + 50
    if link_after: w += 58 + d.textlength(link_after, font=fL)
    return w

# ---------- bloque de precio (sin producto) ----------
def block(spec):
    """Devuelve (W, H, render(t) -> Image RGB)."""
    tmp = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    layout = spec.get("layout", "inline")
    title = spec.get("title"); link = spec.get("link"); lines = spec.get("lines", [])
    price = int(spec["price"]); X0 = 40
    start = int(spec.get("start_price") or (lines[0]["old"] if lines else price * 2))
    y = 26; parts = {}
    if title: parts["title"] = y; y += 80
    if layout == "flash":
        badge = spec.get("badge", "Oferta flash"); fB = font("bold", 42)
        bw = int(tmp.textlength(badge, font=fB)) + 46; BH = 70
        parts["badge"] = y; y += BH + 8
    base = y + 112; y = base
    line_y = []
    for _ in lines: y += 78; line_y.append(y)
    H = y + 44
    # ancho
    widths = [X0 + (tmp.textlength(title, font=font("bold", 54)) if title else 0)]
    if layout == "inline":
        dw = tmp.textlength(f"-{spec['discount']} %", font=font("light", 96)) if spec.get("discount") is not None else -34
        px = X0 + dw + 34
        onl = spec.get("link_on_line") and lines
        widths.append(px + price_width(tmp, price) + (40 + tmp.textlength(link, font=font("regular", 56)) if link and not onl else 0))
        for k, ln in enumerate(lines): widths.append(X0 + line_width(tmp, ln, link if (onl and k == 0) else None))
    else:
        px = X0
        widths.append(X0 + bw + 80); widths.append(px + price_width(tmp, price))
        for k, ln in enumerate(lines): widths.append(X0 + line_width(tmp, ln, link if k == 0 else None))
    W = int(max(widths) + X0)

    def render(t):
        im = Image.new("RGB", (W, H), WHITE); d = ImageDraw.Draw(im)
        t0 = 0.0
        if title:
            a = ease(t / 0.4)
            d.text((X0, parts["title"] + int((1 - a) * 15)), title, font=font("bold", 54), fill=blend(INK, a), anchor="lt")
            t0 = 0.3
        if layout == "flash":
            tb = t - t0
            if tb > 0:
                sc = back(tb / 0.35)
                if 2.3 < tb < 2.8: sc = 1 + 0.08 * math.sin((tb - 2.3) / 0.5 * math.pi)
                lay = Image.new("RGBA", (bw, BH), (0, 0, 0, 0)); ld = ImageDraw.Draw(lay)
                ld.rounded_rectangle([0, 0, bw - 1, BH - 1], radius=12, fill=RED + (255,))
                ld.text((bw / 2, BH / 2 + 1), badge, font=fB, fill=WHITE, anchor="mm")
                if 0.4 < tb < 1.0:
                    sx = -60 + (bw + 120) * ((tb - 0.4) / 0.6)
                    sh = Image.new("RGBA", (bw, BH), (0, 0, 0, 0))
                    ImageDraw.Draw(sh).polygon([(sx, 0), (sx + 40, 0), (sx + 10, BH), (sx - 30, BH)], fill=(255, 255, 255, 110))
                    lay = Image.alpha_composite(lay, Image.composite(sh, Image.new("RGBA", (bw, BH), (0, 0, 0, 0)), lay.split()[3]))
                s = max(0.05, sc); lw_, lh_ = max(1, int(bw * s)), max(1, int(BH * s))
                l2 = lay.resize((lw_, lh_), Image.LANCZOS); a = ease(tb / 0.35)
                l2.putalpha(l2.split()[3].point(lambda v: int(v * a)))
                im.paste(l2, (int(X0 + bw / 2 - lw_ / 2), int(parts["badge"] + BH / 2 - lh_ / 2)), l2)
                if tb > 0.2: info(d, X0 + bw + 38, parts["badge"] + BH / 2, blend(GREY, ease((tb - 0.2) / 0.3)))
            t0 += 0.3
        tt = t - t0
        if tt >= 0:
            q = ease(tt / 1.2); da = ease(tt / 0.25)
            cents = round(start - (start - price) * q)
            ps = 1 + 0.06 * math.sin((tt - 1.2) / 0.6 * math.pi) if 1.2 < tt < 1.8 else 1.0
            if layout == "inline" and spec.get("discount") is not None:
                d.text((X0, base), f"-{round(spec['discount'] * q)} %", font=font("light", 96), fill=blend(RED, da), anchor="ls")
            draw_price(d, px, base, cents, blend(INK, da), ps)
        onl = spec.get("link_on_line") and lines
        if layout == "inline" and link and not onl and tt >= 0.9:
            la = ease((tt - 0.9) / 0.4)
            lx = px + price_width(d, price) + 34
            d.text((lx + int((1 - la) * 20), base - 18), link, font=font("regular", 56), fill=blend(BLUE, la), anchor="ls")
        for k, ln in enumerate(lines):
            tr = tt - (0.6 + 0.3 * k)
            if tr >= 0: draw_line(d, X0, line_y[k], tr, ln, link if ((layout == "flash" or onl) and k == 0) else None)
        return im
    return W, H, render

# ---------- con producto ----------
def clean_product(path, crop=None, erase=None):
    im = Image.open(path).convert("RGB")
    for box in (erase or []): ImageDraw.Draw(im).rectangle(list(box), fill=WHITE)
    if crop: im = im.crop(tuple(crop))
    # fondo casi blanco -> blanco puro
    import numpy as np
    a = np.array(im).astype(int); a[a.min(axis=2) > 236] = 255
    im = Image.fromarray(a.astype("uint8"))
    from PIL import ImageChops
    diff = ImageChops.difference(im, Image.new("RGB", im.size, WHITE)).convert("L").point(lambda v: 255 if v > 18 else 0)
    bb = diff.getbbox()
    return im.crop(bb) if bb else im

def build(spec):
    W0, H0, rb = block(spec)
    dur = 3.4 if spec.get("layout") == "flash" or spec.get("title") else 3.2
    prod = None
    if spec.get("product"):
        prod = clean_product(spec["product"], spec.get("product_crop"), spec.get("product_erase"))
        W = max(1080, W0); PH = 1350 - H0 - 60
        PW = int(prod.width * PH / prod.height)
        if PW > W - 80: PW = W - 80; PH = int(prod.height * PW / prod.width)
        prod = prod.resize((PW, PH), Image.LANCZOS)
        H = max(1350, PH + H0 + 60); dur += 0.5
    frames = []; N = int(dur * FPS)
    for i in range(N):
        t = i / FPS
        if prod is None:
            fr = rb(t)
            if spec.get("canvas_wh"):            # tamaño fijo (p. ej. el hueco del marco de canal)
                CW, CH = spec["canvas_wh"]
                k = min(1.0, (CW - 80) / W0, (CH - 60) / H0)
                if k < 1: fr = fr.resize((int(W0 * k), int(H0 * k)), Image.LANCZOS)
                c = Image.new("RGB", (CW, CH), WHITE); c.paste(fr, ((CW - fr.width) // 2, (CH - fr.height) // 2)); fr = c
            elif spec.get("canvas", "x") == "x":   # 16:9 para que X no lo recorte en el móvil
                CW = max(1280, W0 + 120); CH = max(int(CW * 9 / 16), H0 + 120)
                c = Image.new("RGB", (CW, CH), WHITE); c.paste(fr, ((CW - W0) // 2, (CH - H0) // 2)); fr = c
            frames.append(fr); continue
        im = Image.new("RGB", (W, H), WHITE)
        pa = ease(t / 0.6)
        if pa > 0:
            s = 0.9 + 0.1 * pa
            p2 = prod if pa >= 1 else prod.resize((int(PW * s), int(PH * s)), Image.LANCZOS)
            if pa < 1: p2 = Image.blend(Image.new("RGB", p2.size, WHITE), p2, pa)
            im.paste(p2, ((W - p2.width) // 2, 40 + (PH - p2.height) // 2 + int((1 - pa) * 30)))
        im.paste(rb(t - 0.5), (max(0, (W - W0) // 2) if W0 < W - 120 else 0, 40 + PH + 10))
        frames.append(im)
    return frames

def save(frames, out):
    """29/11/2026 (Enrique: en el iPhone se veía con mala resolución): una sola paleta de 256 colores sacada de
    varios fotogramas y sin tramado, para que los bordes del texto salgan limpios y no granulados."""
    durs = [1000 // FPS] * len(frames); durs[-1] = 2300
    muestras = [frames[int(i * (len(frames) - 1) / 5)] for i in range(6)]
    w, h = frames[0].size
    mosaico = Image.new("RGB", (w, h * len(muestras)))
    for i, f in enumerate(muestras): mosaico.paste(f, (0, h * i))
    # 224 colores de la imagen + 32 grises neutros (sin ellos los textos grises salían marrones junto al naranja)
    ref = mosaico.quantize(colors=224, method=Image.MEDIANCUT, dither=Image.Dither.NONE)
    paleta = ref.getpalette()[:672]
    paleta += [v for k in range(32) for v in (round(k * 255 / 31),) * 3]
    i = 255  # el último gris es el blanco puro
    ref = Image.new("P", (1, 1)); ref.putpalette(paleta)
    import numpy as np

    def _q(f):  # Pillow redondea el blanco a un gris cercano: el blanco exacto se fuerza al índice del blanco
        q = f.quantize(palette=ref, dither=Image.Dither.NONE)
        a = np.array(q); a[(np.array(f) == 255).all(axis=2)] = i
        out = Image.fromarray(a, "P"); out.putpalette(paleta); return out
    pal = [_q(f) for f in frames]
    pal[0].save(out, save_all=True, append_images=pal[1:], duration=durs, loop=0, optimize=False, disposal=1)
    frames[-1].save(os.path.splitext(out)[0] + "_preview.png")

if __name__ == "__main__":
    spec = json.load(open(sys.argv[1]))
    out = spec.get("out", "chollo.gif")
    fr = build(spec); save(fr, out)
    print(out, fr[0].size, f"{os.path.getsize(out)/1e6:.2f} MB")
