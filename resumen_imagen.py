"""Imagen del resumen de la noche (26/11/2026): el top 5 de chollos del día con la misma línea gráfica que las
tarjetas (marco del canal con su pestaña, fuente Figtree, píldora de precio con el degradado de la marca).

Sin fotos de Amazon: las normas de afiliados no dejan componerlas en un collage, y ya salen en cada post.
Se dibuja todo a 2x y se reduce para que el texto y las curvas salgan finos."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import marco_canal as mc

DARK, GREY, LIGHT, BORDER = (26, 26, 26), (130, 130, 130), (247, 246, 242), (232, 230, 226)
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def _eur(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + "€"


def _titulo(t: str) -> str:
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", t or "")
    t = re.split(r"\s[-–|,]\s|,\s", t)[0]
    return re.sub(r"\s+", " ", t).strip()


def _lineas(d: ImageDraw.ImageDraw, texto: str, font, ancho: float, maximo: int) -> list[str]:
    palabras, lineas, linea = texto.split(), [], ""
    for p in palabras:
        prueba = f"{linea} {p}".strip()
        if d.textlength(prueba, font=font) <= ancho:
            linea = prueba
        else:
            if linea:
                lineas.append(linea)
            linea = p
    if linea:
        lineas.append(linea)
    if len(lineas) > maximo:
        lineas = lineas[:maximo]
        while d.textlength(lineas[-1] + "…", font=font) > ancho and " " in lineas[-1]:
            lineas[-1] = lineas[-1].rsplit(" ", 1)[0]
        lineas[-1] = lineas[-1].rstrip(".,;:-") + "…"
    return lineas


def _f(size: float, peso: bytes = b"Bold", italic: bool = False):
    import resumen_semanal
    return resumen_semanal._f(round(size), peso, italic)


def _pegar_degradado(im: Image.Image, caja, radio: float, colores, sombra=None) -> None:
    import resumen_semanal
    resumen_semanal._degradado_redondo(im, caja, round(radio), colores, sombra)


def lienzo_top(items: list[dict], now: datetime, canal: str = "cazachollos", maximo: int = 5,
               t: float | None = None):
    """Top del día en lista vertical (06/12/2026, Enrique: «mejor distribuido»), 1000×1000 dentro del marco del
    canal. Con «t» (segundos) dibuja ese cuadro de la animación: las filas entran una tras otra, el precio baja
    desde el de antes hasta el de hoy y el descuento salta al final. Devuelve (imagen enmarcada, Lienzo)."""
    import animacion
    from resumen_semanal import Lienzo, _altura_cap

    def k(a, dur):
        return 1.0 if t is None else animacion.ease((t - a) / dur)

    picked = [i for i in items if i.get("price") is not None][:maximo]
    W = H = 1000
    L = Lienzo(Image.new("RGB", (W, H), "white"))
    L.contenedores["lienzo"] = (0, 0, W, H)
    mx = 48
    rojo = mc.PALETAS["rojo"]["marco"]

    # ---- Cabecera
    ic = Image.open(Path(__file__).resolve().parent / "assets" / "emoji" / "fuego.png").convert("RGBA")
    ic = ic.resize((round(ic.width * 46 / ic.height), 46), Image.LANCZOS)
    L.im.paste(ic, (mx, 30), ic)
    L.marca("fuego", "lienzo", (mx, 30, mx + ic.width, 76))
    titulo = f"Top {len(picked)} de hoy"
    L.texto("titulo", "lienzo", (mx + ic.width + 14, 74), titulo, _f(52, b"Black"), DARK)
    L.texto("sub", "lienzo", (mx, 114), f"Los chollos más bestias del día · precios a las {now:%H:%M}",
            _f(24, b"SemiBold"), GREY)
    fecha = f"{now.day} {MESES[now.month - 1].upper()}"
    fk = _f(20, b"ExtraBold")
    kw = L.d.textlength(fecha, font=fk) + 36
    kick = (W - mx - kw, 34, W - mx, 74)
    L.d.rounded_rectangle(kick, 20, outline=mc.ROJO, width=3)
    L.d.text(((kick[0] + kick[2]) / 2, 54.5), fecha, font=fk, fill=mc.ROJO, anchor="mm")
    L.marca("fecha", "lienzo", kick)

    # ---- Filas
    y_ini, y_fin, gap = 146, 902, 14
    n = max(1, len(picked))
    alto = min(140, (y_fin - y_ini - (n - 1) * gap) / n)
    y_ini += ((y_fin - y_ini) - (n * alto + (n - 1) * gap)) / 2
    ft = _f(27, b"ExtraBold")
    fpre = _f(42, b"Black", True)
    for i, item in enumerate(picked):
        y0 = y_ini + i * (alto + gap)
        y1 = y0 + alto
        a = k(0.2 + 0.16 * i, 0.45)
        if a <= 0:
            continue
        dx = (1 - a) * 120
        caja = (mx + dx, y0, W - mx + dx, y1)
        # sombra suave y tarjeta
        m = Image.new("L", L.im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((caja[0], y0 + 8, caja[2], y1 + 8), 26, fill=round(30 * a))
        L.im.paste((70, 70, 70), (0, 0), m.filter(ImageFilter.GaussianBlur(12)))
        L.d.rounded_rectangle(caja, 26, fill="white", outline=BORDER, width=2)
        nombre_caja = f"fila_{i}"
        L.contenedores[nombre_caja] = caja
        x = caja[0]
        cy = (y0 + y1) / 2
        # puesto: el 1 con el degradado de la marca, el resto en negro
        r = 30
        cx = x + 26 + r
        if i == 0:
            _pegar_degradado(L.im, (cx - r, cy - r, cx + r, cy + r), r, rojo)
        else:
            L.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=DARK)
        L.d.text((cx, cy + 1), str(i + 1), font=_f(32, b"Black"), fill="white", anchor="mm")
        L.marca(f"puesto_{i}", nombre_caja, (cx - r, cy - r, cx + r, cy + r))
        # columna de precio a la derecha
        pw, ph = 236, 64
        px1 = caja[2] - 22
        px0 = px1 - pw
        tx0, tx1 = cx + r + 22, px0 - 24
        # nombre (hasta 2 líneas) y debajo el precio de antes tachado + descuento
        lineas = _lineas(L.d, _titulo(item.get("title") or ""), ft, tx1 - tx0, 2)
        alto_txt = len(lineas) * 33 + 36
        ty = cy - alto_txt / 2
        for j, linea in enumerate(lineas):
            L.texto(f"nombre_{i}_{j}", nombre_caja, (tx0, ty + j * 33), linea, ft, DARK, "lt")
        y_meta = ty + len(lineas) * 33 + 8
        xm = tx0
        if item.get("discount"):
            pct = f"-{round(float(item['discount']))}%"
            fd = _f(21, b"ExtraBold")
            bw = L.d.textlength(pct, font=fd) + 24
            kd = 1.0 if t is None else animacion.back((t - (1.15 + 0.16 * i)) / 0.35)
            if t is None or t >= 1.15 + 0.16 * i:
                ccx, ccy = xm + bw / 2, y_meta + 14
                hw, hh = bw / 2 * kd, 14 * kd
                if hw > 6:
                    L.d.rounded_rectangle((ccx - hw, ccy - hh, ccx + hw, ccy + hh), max(1, hh), fill=mc.ROJO)
                    L.d.text((ccx, ccy + 1), pct, font=_f(max(6, 21 * kd), b"ExtraBold"), fill="white", anchor="mm")
            L.marca(f"dto_{i}", nombre_caja, (xm, y_meta, xm + bw, y_meta + 28))
            xm += bw + 12
        if item.get("reference"):
            fa = _f(22, b"Bold")
            antes = "antes " + _eur(float(item["reference"]))
            L.texto(f"antes_{i}", nombre_caja, (xm, y_meta + 15), antes, fa, (120, 120, 120), "lm")
            x_tach = xm + L.d.textlength("antes ", font=fa)
            L.d.line((x_tach - 2, y_meta + 16, xm + L.d.textlength(antes, font=fa) + 2, y_meta + 16),
                     fill=(90, 90, 90), width=2)
        # píldora con el precio de hoy, que baja contando desde el de antes
        pcy = cy
        _pegar_degradado(L.im, (px0, pcy - ph / 2, px1, pcy + ph / 2), ph / 2, rojo)
        L.marca(f"pildora_{i}", nombre_caja, (px0, pcy - ph / 2, px1, pcy + ph / 2))
        final = float(item["price"])
        ref = float(item.get("reference") or final)
        q = k(0.45 + 0.16 * i, 0.9)
        valor = final if q >= 1 else ref - (ref - final) * q
        precio = _eur(valor)
        size = 42
        while _f(size, b"Black", True).getlength(_eur(max(final, ref))) > pw - 34 and size > 20:
            size -= 2
        L.d.text(((px0 + px1) / 2, pcy + 2), precio, font=_f(size, b"Black", True), fill="white", anchor="mm")

    # ---- Pie: mañana más chollos
    fy0, fy1 = 928, 984
    pie = (mx, fy0, W - mx, fy1)
    _pegar_degradado(L.im, pie, 28, mc.PALETAS["negro"]["marco"])
    L.contenedores["pie"] = pie
    L.texto("pie_txt", "pie", (mx + 28, (fy0 + fy1) / 2), "Mañana a las 7:00 más chollos", _f(26, b"ExtraBold"),
            (255, 255, 255), "lm")
    L.texto("pie_link", "pie", (W - mx - 28, (fy0 + fy1) / 2), "Activa las notificaciones 🔔".replace(" 🔔", ""),
            _f(22, b"Bold"), mc.ROJO_IZQ, "rm")
    return mc.enmarcar_canal(L.im, canal), L


def revisar_top(L) -> list[str]:
    """Nada fuera de su caja ni del lienzo, y ningún texto pisando a otro (cajas reales de textbbox)."""
    fallos = []
    for n, padre, (x0, y0, x1, y1) in L.textos:
        px0, py0, px1, py1 = L.contenedores[padre]
        m = 0 if padre == "lienzo" else 6
        if x0 < px0 + m or y0 < py0 + m or x1 > px1 - m or y1 > py1 - m:
            fallos.append(f"{n} se sale de {padre}")
    for i, (a, _, ba) in enumerate(L.textos):
        for b, _, bb in L.textos[i + 1:]:
            if ba[0] < bb[2] and bb[0] < ba[2] and ba[1] < bb[3] and bb[1] < ba[3]:
                fallos.append(f"{a} pisa {b}")
    return fallos


def crear_resumen(items: list[dict], now: datetime, out: Path, canal: str = "cazachollos",
                  maximo: int = 5) -> Path | None:
    """Imagen fija del top (WhatsApp y respaldo). None con menos de 2 chollos o si algo se pisa."""
    if len([i for i in items if i.get("price") is not None]) < 2:
        return None
    im, L = lienzo_top(items, now, canal, maximo)
    fallos = revisar_top(L)
    if fallos:
        print(f"Resumen: la imagen no pasa la revisión ({'; '.join(fallos)})")
        return None
    return mc.guardar(im, out, quality=95)


ANIM_FPS, ANIM_DUR, ANIM_PAUSA = 20, 2.6, 3.0


def crear_video(items: list[dict], now: datetime, out: Path, canal: str = "cazachollos", maximo: int = 5) -> Path | None:
    """El mismo top animado en MP4 (en Telegram se ve como GIF). None si no se puede."""
    import animacion
    if crear_resumen(items, now, out.with_suffix(".jpg"), canal, maximo) is None:
        return None
    cuadros = (lienzo_top(items, now, canal, maximo, i / ANIM_FPS)[0] for i in range(int(ANIM_DUR * ANIM_FPS) + 1))
    return animacion.mp4(cuadros, out, ANIM_FPS, pausa=ANIM_PAUSA)


if __name__ == "__main__":
    ejemplo = [
        {"title": "Ring Videotimbre 2K con batería y Cámara interior", "price": 49.99, "reference": 149.98,
         "discount": 67},
        {"title": "Cecotec Cepillo moldeador de pelo con aire AirGlisse 8in1", "price": 59.00, "reference": 124.90,
         "discount": 53},
        {"title": "JBL Auriculares Tune 520 BT, inalámbricos por Bluetooth", "price": 29.99, "reference": 59.99,
         "discount": 50},
        {"title": "Logitech M705 Marathon Ratón inalámbrico", "price": 24.69, "reference": 44.99, "discount": 45},
        {"title": "Blink Outdoor 4 Cámara con Blink Mini 2K+ gratis", "price": 24.99, "reference": 124.98,
         "discount": 80},
    ]
    import sys
    from zoneinfo import ZoneInfo
    ahora = datetime(2026, 11, 25, 23, 59, tzinfo=ZoneInfo("Europe/Madrid"))
    if "--whatsapp" in sys.argv:  # prueba: el top animado a tu número de WhatsApp (nunca al canal)
        import os
        import whatsapp as wa
        token = os.environ["WHAPI_TOKEN"].strip()
        to = (os.environ.get("WHATSAPP_TEST_TO") or "").strip()
        if not to:
            raise SystemExit("Falta el secreto WHATSAPP_TEST_TO (tu número), no mando nada")
        for e in ejemplo:
            e["url"] = "https://www.amazon.es/dp/B000000000"
        texto = "🧪 PRUEBA · top animado\n\n" + wa.build_text(ejemplo, ahora)
        mp4 = crear_video(ejemplo, ahora, Path("output/prueba_top_wa.mp4"), "whatsapp")
        for gif in (True, False):
            try:
                r = wa.send_video(token, to, mp4, texto if gif else "🧪 La misma prueba como vídeo normal", gif=gif)
                print(f"WhatsApp ({'gif' if gif else 'vídeo'}): enviado ({str(r)[:160]})")
            except Exception as exc:
                print(f"WhatsApp ({'gif' if gif else 'vídeo'}): no ha salido ({exc})")
        raise SystemExit(0)
    if "--privado" in sys.argv:  # prueba: el top de ejemplo animado, con su texto, a tu chat con el bot
        import os
        import animacion
        import canal_nube
        for e in ejemplo:
            e["url"] = "https://www.amazon.es/dp/B000000000?tag=cazachollos0c-21"
        texto = canal_nube.build_summary(ejemplo, ahora, test=True)
        mp4 = crear_video(ejemplo, ahora, Path("output/prueba_top.mp4"))
        r = animacion.enviar(os.environ["TELEGRAM_BOT_TOKEN"].strip(), os.environ["ADMIN_CHAT_ID"].strip(), mp4, texto)
        print(f"Top de prueba enviado a tu chat privado (mensaje {r.get('message_id')}, "
              f"{canal_nube.visible_len(texto)} caracteres)")
        raise SystemExit(0)
    canal = sys.argv[2] if len(sys.argv) > 2 else "cazachollos"
    out = Path(sys.argv[1])
    print(crear_resumen(ejemplo, ahora, out, canal))
    if len(sys.argv) > 3:
        print(crear_video(ejemplo, ahora, out.with_suffix(".mp4"), canal))
