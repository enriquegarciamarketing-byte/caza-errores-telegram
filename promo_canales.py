"""Promos animadas entre canales (06/12/2026, Enrique): vídeos cortos en bucle (se ven como GIF en Telegram) con
la misma línea gráfica que las tarjetas: el marco y la pestaña del canal donde se publican, y dentro la marca del
canal al que se invita.

Piezas:
- Caza Errores: «sígueme en X» (@Huntzenn), «únete a Caza Chollos» (Telegram) y «únete a Caza Chollos en WhatsApp».
- Caza Chollos: «sígueme en X» (@Huntzenn), «únete a Caza Errores» y «únete a WhatsApp» (06/12/2026).
Cada una sale sola, con su copy corto y un botón que lleva al sitio.

    python promo_canales.py --privado            # todas las piezas a tu chat con el bot
    python promo_canales.py --pieza x --canal caza_errores   # publica esa pieza en ese canal
    python promo_canales.py --videos out/        # solo genera los vídeos
    python promo_canales.py --programado         # cron: el banner del día de cada canal, a su hora

X (07/12/2026): además, un banner al día en X (@Huntzenn) vía Buffer, rotando unirse a Caza Errores, a Caza
Chollos y a WhatsApp (programado_x).

Calendario (06/12/2026, Enrique: «que vayan saliendo durante la semana, esporádicos entre los errores y los
chollos, a modo banner publicitario»): todos los días (también el domingo, 06/12/2026), un banner al día en cada canal, a una hora al azar entre
las 11:00 y las 21:59 (distinta cada día y en cada canal), rotando las piezas de ese canal.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import marco_canal as mc

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "promo"
FIG = ROOT / "fonts" / "Figtree[wght].ttf"
W, H = 1208, 570          # hueco blanco del marco (el vídeo final queda en 1280×720, como los GIF de X)
FPS = 25
DUR = 4.4

INK, GRIS, BLANCO = (20, 20, 22), (110, 110, 116), (255, 255, 255)
ROJO = mc.ROJO
X_HANDLE = "Huntzenn"
WHATSAPP = "https://whatsapp.com/channel/0029VbE063mEwEk5M7m9Xe17"
CHATS = {"caza_errores": os.environ.get("PREMIUM_CHAT_ID", "").strip() or "-1004494143183",
         "cazachollos": "@cazachollos_com"}
NOMBRES = {"caza_errores": "Caza Errores", "cazachollos": "Caza Chollos"}

# pieza → lo que se ve dentro (marca del destino), copy y botón. El marco es siempre el del canal donde sale.
PIEZAS = {
    "x": {
        "kicker": "SÍGUEME EN X", "titulo": "Sígueme en X", "handle": f"@{X_HANDLE}",
        "lineas": ["Chollos, errores y cómo funciona", "todo esto por dentro"],
        "cta": "SEGUIR EN X", "logo": "x",
        "copy": (f"𝕏 <b>Ahora también en X</b>\n\n"
                 f"Allí comparto los chollos más bestias, errores que vuelan y cómo funciona todo esto por dentro 👀\n\n"
                 f"👉 x.com/{X_HANDLE}"),
        "boton": ("𝕏 Seguir a @" + X_HANDLE, f"https://x.com/{X_HANDLE}"),
        "canales": ["caza_errores", "cazachollos"],
    },
    "chollos": {
        "kicker": "CANAL GRATIS DE TELEGRAM", "titulo": "Caza Chollos", "handle": "t.me/cazachollos_com",
        "lineas": ["Chollos para el día a día", "y cada noche, el top 5"],
        "cta": "UNIRME GRATIS", "logo": "aguila_rojo",
        "copy": ("🛒 <b>¿Y los chollos del día a día?</b>\n\n"
                 "Aquí van los errores que vuelan, pero para comprar más barato lo que ya necesitáis tenemos "
                 "Caza Chollos, con ofertas todo el día y el top 5 cada noche 🌙\n\n"
                 "👉 t.me/cazachollos_com"),
        "boton": ("🛒 Únete a Caza Chollos", "https://t.me/cazachollos_com"),
        "canales": ["caza_errores"],
    },
    "whatsapp": {
        "kicker": "CANAL GRATIS DE WHATSAPP", "titulo": "Caza Chollos", "sub": "en WhatsApp",
        "handle": "Gratis y sin spam", "lineas": ["Lo mejor del día sin saturarte", "Perfecto para la familia"],
        "cta": "UNIRME GRATIS", "logo": "whatsapp",
        "copy": ("📲 <b>También estamos en WhatsApp</b>\n\n"
                 "Lo mejor del día sin llenaros el móvil de mensajes. Perfecto para pasárselo a la familia o a quien "
                 "no use Telegram 🎁\n\n"
                 f'👉 <a href="{WHATSAPP}">Únete al canal de WhatsApp</a>'),
        "boton": ("📲 Únete a WhatsApp", WHATSAPP),
        "canales": ["caza_errores", "cazachollos"],
    },
    "errores": {
        "kicker": "CANAL GRATIS DE TELEGRAM", "titulo": "Caza Errores", "handle": "t.me/caza_errores",
        "lineas": ["Errores de precio que duran", "minutos. Activa las notificaciones"],
        "cta": "UNIRME GRATIS", "logo": "aguila_negro",
        "copy": ("⚡ <b>¿Queréis ir un paso por delante?</b>\n\n"
                 "Los errores de precio salen en Caza Errores y vuelan en minutos. Entrad y activad las "
                 "notificaciones 🔔\n\n"
                 "👉 t.me/caza_errores"),
        "boton": ("⚡ Únete a Caza Errores", "https://t.me/caza_errores"),
        "canales": ["cazachollos"],
    },
}
ORDEN = [("caza_errores", "x"), ("caza_errores", "chollos"), ("caza_errores", "whatsapp"),
         ("cazachollos", "x"), ("cazachollos", "errores"), ("cazachollos", "whatsapp")]


# 07/12/2026 (Enrique): los banners también en X (@Huntzenn) vía Buffer, uno al día a su hora al azar, rotando.
# En X no tiene sentido «sígueme en X»: van los de unirse a los canales. Siempre con el marco de Caza Errores, que es
# la marca del perfil (con el de Caza Chollos, la pestaña decía otro canal que el del copy y confundía).
X_PIEZAS = ["errores", "chollos", "whatsapp"]
X_MARCO = {"errores": "caza_errores", "chollos": "caza_errores", "whatsapp": "caza_errores"}
X_COPY = {
    "errores": ("⚡ Los errores de precio duran minutos\n\n"
                "Por eso los mando al momento a mi canal de Telegram, gratis. Entrad y activad las notificaciones 🔔"
                "\n\n👉 t.me/caza_errores"),
    "chollos": ("🛒 ¿Buscáis chollos para el día a día?\n\n"
                "En Caza Chollos van ofertas todo el día y cada noche el top 5, gratis en Telegram 🌙"
                "\n\n👉 t.me/cazachollos_com"),
    "whatsapp": ("📲 ¿No usáis Telegram?\n\n"
                 "También tenemos canal de WhatsApp con lo mejor del día, sin llenaros el móvil de mensajes 🎁"
                 f"\n\n👉 {WHATSAPP}"),
}


def publicar_x(pieza: str) -> bool:
    import buffer_x
    mp4 = video(X_MARCO[pieza], pieza, OUT / f"x_{pieza}.mp4")
    return buffer_x.publicar_extra(X_COPY[pieza], mp4, f"banner {pieza}")


# ---------------------------------------------------------------- dibujo

_fc: dict = {}


def _f(size: float, peso: bytes = b"Bold") -> ImageFont.FreeTypeFont:
    k = (round(size), peso)
    if k not in _fc:
        f = ImageFont.truetype(str(FIG), round(size))
        f.set_variation_by_name(peso)
        _fc[k] = f
    return _fc[k]


def ease(t): t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3
def back(t, s=1.9): t = max(0.0, min(1.0, t)); t -= 1; return t * t * ((s + 1) * t + s) + 1
def mezcla(c, a): return tuple(int(255 + (x - 255) * a) for x in c)


def _logo_x(lado: int) -> Image.Image:
    """Máscara (L) de la X de la red social: banda gruesa de arriba-izquierda a abajo-derecha y trazo fino en la
    otra diagonal, cortado por la banda (dibujado a 4x)."""
    S = lado * 4
    m = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(m)
    g = S * 0.30   # ancho de la banda
    d.polygon([(0, 0), (g, 0), (S, S), (S - g, S)], fill=255)
    hueco = Image.new("L", (S, S), 0)
    ImageDraw.Draw(hueco).polygon([(0, 0), (g, 0), (S, S), (S - g, S)], fill=255)
    hueco = hueco.filter(ImageFilter.MaxFilter(int(S * 0.06) | 1))
    fino = Image.new("L", (S, S), 0)
    t = S * 0.085
    ImageDraw.Draw(fino).polygon([(S - t, 0), (S, 0), (t, S), (0, S)], fill=255)
    from PIL import ImageChops
    fino = ImageChops.subtract(fino, hueco)
    m = ImageChops.lighter(m, fino)
    # la banda gruesa va hueca por dentro, como el logo
    inner = Image.new("L", (S, S), 0)
    k = S * 0.075
    ImageDraw.Draw(inner).polygon([(k * 1.6, k * 0.9), (g - k * 0.9, k * 0.9), (S - k * 1.6, S - k * 0.9),
                                   (S - g + k * 0.9, S - k * 0.9)], fill=255)
    m = ImageChops.subtract(m, inner)
    return m.resize((lado, lado), Image.LANCZOS)


def _icono(logo: str, r: int) -> tuple[Image.Image, Image.Image]:
    """Círculo del canal de destino (RGBA) y su sombra (L)."""
    D = 2 * r
    if logo == "x":
        fondo = Image.new("RGB", (D, D), (0, 0, 0))
        glifo, color = _logo_x(round(r * 0.95)), BLANCO
    elif logo == "aguila_negro":
        fondo = mc._degradado(D, D, *mc.PALETAS["negro"]["marco"])
        glifo, color = mc._aguila(round(r * 0.78)), ROJO
    elif logo == "whatsapp":
        fondo = mc._degradado(D, D, *mc.PALETAS["rojo"]["marco"])
        glifo, color = mc._glifo("whatsapp_completo", round(r * 1.0)), BLANCO
    else:
        fondo = mc._degradado(D, D, *mc.PALETAS["rojo"]["marco"])
        glifo, color = mc._aguila(round(r * 0.78)), BLANCO
    im = Image.new("RGBA", (D, D), (0, 0, 0, 0))
    mk = Image.new("L", (D * 4, D * 4), 0)
    ImageDraw.Draw(mk).ellipse((0, 0, D * 4 - 1, D * 4 - 1), fill=255)
    mk = mk.resize((D, D), Image.LANCZOS)
    im.paste(fondo, (0, 0), mk)
    im.paste(Image.new("RGBA", glifo.size, (*color, 255)), ((D - glifo.width) // 2, (D - glifo.height) // 2), glifo)
    # Insignia de Telegram en los canales de Telegram
    if logo.startswith("aguila"):
        S = 4  # a 4x para que los bordes salgan finos
        rb = round(r * 0.3)
        ins = Image.new("RGBA", ((rb + 6) * 2 * S, (rb + 6) * 2 * S), (0, 0, 0, 0))
        bd = ImageDraw.Draw(ins)
        bd.ellipse((0, 0, ins.width - 1, ins.height - 1), fill=(*BLANCO, 255))
        bd.ellipse((6 * S, 6 * S, ins.width - 1 - 6 * S, ins.height - 1 - 6 * S), fill=(42, 171, 238, 255))
        g = mc._glifo("telegram", round(rb * S))
        ins.paste(Image.new("RGBA", g.size, (255, 255, 255, 255)),
                  (ins.width // 2 - g.width // 2 - 2 * S, ins.height // 2 - g.height // 2), g)
        ins = ins.resize((ins.width // S, ins.height // S), Image.LANCZOS)
        c = round(D * 0.84)
        im.alpha_composite(ins, (c - ins.width // 2, c - ins.height // 2))
    sombra = Image.new("L", (D + 80, D + 80), 0)
    ImageDraw.Draw(sombra).ellipse((40, 52, 40 + D, 52 + D), fill=70)
    return im, sombra.filter(ImageFilter.GaussianBlur(18))


def frames(pieza: str) -> list[Image.Image]:
    p = PIEZAS[pieza]
    r = 172
    icono, sombra = _icono(p["logo"], r)
    cx, cy = 250, 290
    X0 = 488
    f_kick, f_tit, f_sub = _f(24, b"ExtraBold"), _f(86, b"Black"), _f(46, b"ExtraBold")
    f_handle, f_lin, f_cta = _f(40, b"ExtraBold"), _f(29, b"SemiBold"), _f(30, b"Black")
    # Pila vertical centrada
    alto = 46 + 24 + 86 + (52 if p.get("sub") else 0) + 20 + 40 + 24 + 2 * 38 + 30 + 74
    top = (H - alto) // 2 + 4
    y_kick = top
    base_tit = y_kick + 46 + 24 + 68
    base_sub = base_tit + 54
    base_handle = (base_sub if p.get("sub") else base_tit) + 20 + 44
    y_lin = base_handle + 24
    y_cta = y_lin + 2 * 38 + 30
    out = []
    for i in range(int(DUR * FPS)):
        t = i / FPS
        im = Image.new("RGB", (W, H), BLANCO)
        d = ImageDraw.Draw(im)
        # Ondas que salen del icono (en bucle, tras la entrada)
        for k in range(2):
            tw = (t - 0.6 - k * 0.9) % 1.8
            if t > 0.6 + k * 0.9:
                q = tw / 1.8
                rr = r + 14 + 62 * ease(q)
                a = (1 - q) * 0.55
                col = mezcla((0, 0, 0) if p["logo"] in ("x", "aguila_negro") else ROJO, a)
                d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=col, width=5)
        # Icono: entra rebotando y luego late suave
        k = back(t / 0.55)
        if t > 0.55:
            k = 1 + 0.035 * math.sin((t - 0.55) * 2 * math.pi / 1.8)
        if k > 0.02:
            D = max(2, round(2 * r * k))
            sm = sombra.resize((max(2, round(sombra.width * k)), max(2, round(sombra.height * k))))
            im.paste((60, 60, 60), (round(cx - sm.width / 2), round(cy - sm.height / 2)), sm)
            ic = icono.resize((D, D), Image.LANCZOS)
            im.paste(ic, (round(cx - D / 2), round(cy - D / 2)), ic)
        d = ImageDraw.Draw(im)
        # Kicker
        a = ease((t - 0.25) / 0.35)
        if a > 0:
            kw = d.textlength(p["kicker"], font=f_kick) + 36
            x = X0 + (1 - a) * 30
            d.rounded_rectangle((x, y_kick, x + kw, y_kick + 46), 23, outline=mezcla(ROJO, a), width=3)
            d.text((x + kw / 2, y_kick + 23.5), p["kicker"], font=f_kick, fill=mezcla(ROJO, a), anchor="mm")
        # Título y subtítulo
        a = ease((t - 0.4) / 0.4)
        if a > 0:
            d.text((X0 + (1 - a) * 60, base_tit), p["titulo"], font=f_tit, fill=mezcla(INK, a), anchor="ls")
            if p.get("sub"):
                d.text((X0 + (1 - a) * 60, base_sub), p["sub"], font=f_sub, fill=mezcla(INK, a), anchor="ls")
        # Handle que se escribe letra a letra
        tt = t - 0.75
        if tt > 0:
            n = min(len(p["handle"]), int(tt / 0.035) + 1)
            txt = p["handle"][:n]
            d.text((X0, base_handle), txt, font=f_handle, fill=ROJO, anchor="ls")
            if n < len(p["handle"]) or int(t * 3) % 2 == 0:
                cxr = X0 + d.textlength(txt, font=f_handle) + 4
                d.line((cxr, base_handle - 32, cxr, base_handle + 4), fill=ROJO, width=3)
        # Líneas de beneficio
        for j, linea in enumerate(p["lineas"]):
            a = ease((t - 1.35 - j * 0.12) / 0.35)
            if a > 0:
                d.text((X0, y_lin + 6 + j * 38 + (1 - a) * 12), linea, font=f_lin, fill=mezcla(GRIS, a), anchor="lt")
        # Botón: aparece y luego late, con flecha que rebota hacia el botón del post
        a = back((t - 1.8) / 0.45)
        if t > 1.8:
            pulso = 1 + 0.045 * math.sin((t - 2.25) * 2 * math.pi / 0.9) if t > 2.25 else max(0.05, a)
            tw = d.textlength(p["cta"], font=f_cta)
            bw, bh = (tw + 110) * pulso, 74 * pulso
            x0, y0 = X0, y_cta + (74 - bh) / 2
            pill = mc._degradado(max(2, round(bw)), max(2, round(bh)), *mc.PALETAS["rojo"]["marco"])
            mk = Image.new("L", (pill.width * 4, pill.height * 4), 0)
            ImageDraw.Draw(mk).rounded_rectangle((0, 0, mk.width - 1, mk.height - 1), mk.height // 2, fill=255)
            im.paste(pill, (round(x0), round(y0)), mk.resize(pill.size, Image.LANCZOS))
            d = ImageDraw.Draw(im)
            d.text((x0 + 36 * pulso, y0 + bh / 2 + 1), p["cta"], font=_f(30 * pulso, b"Black"), fill=BLANCO,
                   anchor="lm")
            # flecha hacia abajo dentro del botón
            ax, ay = x0 + bw - 42 * pulso, y0 + bh / 2 + 4 * math.sin(t * 2 * math.pi / 0.9)
            s = 11 * pulso
            d.line((ax, ay - s, ax, ay + s), fill=BLANCO, width=5)
            d.line((ax - s * 0.8, ay + s * 0.2, ax, ay + s), fill=BLANCO, width=5)
            d.line((ax + s * 0.8, ay + s * 0.2, ax, ay + s), fill=BLANCO, width=5)
            if t > 2.25:
                d.text((x0 + bw + 22, y0 + bh / 2), "Toca el botón de abajo", font=_f(24, b"SemiBold"),
                       fill=mezcla(GRIS, ease((t - 2.25) / 0.4)), anchor="lm")
        out.append(im)
    return out


def _ffmpeg() -> str:
    """El ffmpeg del sistema o, si no hay (los runners de GitHub no lo traen), el de imageio-ffmpeg (pip)."""
    ruta = shutil.which("ffmpeg")
    if ruta:
        return ruta
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def video(canal: str, pieza: str, out: Path) -> Path:
    """MP4 sin sonido y en bucle (Telegram lo muestra como GIF, sin la compresión que mete a los .gif)."""
    import aviso_x
    cuadros = aviso_x.con_marco(frames(pieza), canal)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    try:
        for i, fr in enumerate(cuadros):
            fr.save(tmp / f"{i:04d}.png")
        cuadros[-1].save(out.with_suffix(".png"))
        subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(tmp / "%04d.png"),
                        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(out)], check=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# ---------------------------------------------------------------- envío

def enviar(token: str, chat, mp4: Path, caption: str, boton: tuple[str, str] | None) -> dict:
    boundary = "----promo" + uuid.uuid4().hex
    fields = {"chat_id": str(chat), "caption": caption, "parse_mode": "HTML", "width": "1280", "height": "720"}
    if boton:
        fields["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": boton[0], "url": boton[1]}]]},
                                            ensure_ascii=False)
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
             for k, v in fields.items()]
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"animation\"; filename=\"{mp4.name}\"\r\n"
                 "Content-Type: video/mp4\r\n\r\n".encode("utf-8") + mp4.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendAnimation", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        res = json.loads(exc.read().decode("utf-8") or "{}")
    if not res.get("ok"):
        raise RuntimeError(f"Telegram sendAnimation: {res.get('description')}")
    return res["result"]


def publicar(canal: str, pieza: str, privado: bool = False) -> int:
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    p = PIEZAS[pieza]
    destino = (os.environ.get("ADMIN_CHAT_ID") or "").strip() if privado else CHATS[canal]
    if not destino:
        print("Falta ADMIN_CHAT_ID", file=sys.stderr)
        return 2
    mp4 = video(canal, pieza, OUT / f"{canal}_{pieza}.mp4")
    texto = p["copy"]
    if privado:
        texto = f"🧪 <b>PRUEBA · así saldría en {NOMBRES[canal]}</b>\n\n" + texto
    msg = enviar(token, destino, mp4, texto, p["boton"])
    print(f"{NOMBRES[canal]} · {pieza}: enviado {'a tu chat privado' if privado else 'al canal'} "
          f"(mensaje {msg.get('message_id')})")
    return 0


# ---------------------------------------------------------------- calendario

import hashlib
import time
from datetime import datetime, timedelta

MARCA = ROOT / "state" / "promo.json"
ROTACION = {c: [pz for cc, pz in ORDEN if cc == c] for c in CHATS}
VENTANA = (11, 22)  # de 11:00 a 21:59


def _madrid() -> datetime:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Madrid"))


def hora_del_dia(canal: str, dia: datetime) -> datetime:
    """Hora al azar (pero fija para ese día y canal, así todas las ejecuciones coinciden)."""
    h = int(hashlib.sha256(f"{dia:%Y-%m-%d}-{canal}".encode()).hexdigest(), 16)
    minutos = h % ((VENTANA[1] - VENTANA[0]) * 60)
    return dia.replace(hour=VENTANA[0], minute=0, second=0, microsecond=0) + timedelta(minutes=minutos)


def _marca() -> dict:
    try:
        subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT, timeout=90, capture_output=True)
        raw = subprocess.run(["git", "show", "origin/main:state/promo.json"], cwd=ROOT, capture_output=True,
                             text=True, timeout=60).stdout
        if raw.strip():
            return json.loads(raw)
    except Exception:
        pass
    try:
        return json.loads(MARCA.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _guardar(m: dict) -> None:
    texto = json.dumps(m, ensure_ascii=False, indent=1) + "\n"
    MARCA.parent.mkdir(parents=True, exist_ok=True)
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
        git("add", "state/promo.json")
        if git("diff", "--cached", "--quiet").returncode == 0:
            return
        git("commit", "-qm", "Banner del día publicado [skip ci]")
        if git("push", "-q", "origin", "HEAD:main").returncode == 0:
            return
        time.sleep(2 ** (i + 1))


def programado() -> int:
    """Cada hora: si el banner de algún canal toca dentro de esta hora, espera a su minuto y lo publica; si una
    ejecución se saltó y la hora ya pasó, lo publica ahora (hasta las 22:30)."""
    ahora = _madrid()
    dia = ahora.date().isoformat()
    turnos = sorted((hora_del_dia(c, ahora), c) for c in CHATS)
    estado = 0
    for cuando, canal in turnos:
        m = _marca()
        if (m.get(canal) or {}).get("dia") == dia:
            print(f"{NOMBRES[canal]}: el banner de hoy ya salió.")
            continue
        ahora = _madrid()
        if cuando > ahora + timedelta(minutes=65):
            print(f"{NOMBRES[canal]}: toca a las {cuando:%H:%M}.")
            continue
        if ahora > ahora.replace(hour=22, minute=30):
            print(f"{NOMBRES[canal]}: se pasó la hora de hoy ({cuando:%H:%M}); mañana más.")
            continue
        espera = (cuando - ahora).total_seconds()
        if espera > 0:
            print(f"{NOMBRES[canal]}: espero hasta las {cuando:%H:%M}")
            time.sleep(espera)
        previo = m.get(canal) or {}
        piezas = ROTACION[canal]
        idx = (int(previo.get("indice", -1)) + 1) % len(piezas)
        try:
            publicar(canal, piezas[idx])
            m = _marca()
            m[canal] = {"dia": dia, "indice": idx, "pieza": piezas[idx], "hora": f"{_madrid():%H:%M}"}
            _guardar(m)
        except Exception as exc:
            print(f"{NOMBRES[canal]}: no he podido publicar el banner ({exc})", file=sys.stderr)
            estado = 1
    estado |= programado_x()
    return estado


def programado_x() -> int:
    """El banner del día en X (07/12/2026), con la misma lógica de hora al azar y rotación que los canales."""
    import buffer_x
    if not buffer_x.clave():
        return 0
    ahora = _madrid()
    dia = ahora.date().isoformat()
    cuando = hora_del_dia("x", ahora)
    m = _marca()
    if (m.get("x") or {}).get("dia") == dia:
        print("X: el banner de hoy ya salió.")
        return 0
    if cuando > ahora + timedelta(minutes=65):
        print(f"X: toca a las {cuando:%H:%M}.")
        return 0
    if ahora > ahora.replace(hour=22, minute=30):
        return 0
    espera = (cuando - _madrid()).total_seconds()
    if espera > 0:
        print(f"X: espero hasta las {cuando:%H:%M}")
        time.sleep(espera)
    idx = (int((m.get("x") or {}).get("indice", -1)) + 1) % len(X_PIEZAS)
    if not publicar_x(X_PIEZAS[idx]):
        return 1
    m = _marca()
    m["x"] = {"dia": dia, "indice": idx, "pieza": X_PIEZAS[idx], "hora": f"{_madrid():%H:%M}"}
    _guardar(m)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Promos animadas entre canales")
    ap.add_argument("--privado", action="store_true", help="las cinco piezas a tu chat privado")
    ap.add_argument("--pieza", choices=list(PIEZAS))
    ap.add_argument("--canal", choices=list(CHATS))
    ap.add_argument("--videos", help="solo generar los vídeos en esta carpeta")
    ap.add_argument("--programado", action="store_true", help="cron: el banner del día de cada canal, a su hora")
    ap.add_argument("--x-ahora", action="store_true", help="el siguiente banner de X ya (cuenta como el de hoy)")
    a = ap.parse_args()
    if a.x_ahora:
        m = _marca()
        idx = (int((m.get("x") or {}).get("indice", -1)) + 1) % len(X_PIEZAS)
        if not publicar_x(X_PIEZAS[idx]):
            raise SystemExit(1)
        m = _marca()
        m["x"] = {"dia": _madrid().date().isoformat(), "indice": idx, "pieza": X_PIEZAS[idx],
                  "hora": f"{_madrid():%H:%M}"}
        _guardar(m)
        raise SystemExit(0)
    if a.programado:
        raise SystemExit(programado())
    if a.videos:
        for canal, pieza in ORDEN:
            print(video(canal, pieza, Path(a.videos) / f"{canal}_{pieza}.mp4"))
        raise SystemExit(0)
    if a.privado:
        estado = 0
        for canal, pieza in ORDEN:
            if a.pieza and pieza != a.pieza:
                continue
            try:
                estado |= publicar(canal, pieza, privado=True)
            except Exception as exc:
                print(f"{canal} · {pieza}: {exc}", file=sys.stderr)
                estado = 1
        raise SystemExit(estado)
    if not (a.pieza and a.canal) or a.canal not in PIEZAS[a.pieza]["canales"]:
        ap.error("di --pieza y --canal (una combinación válida) o usa --privado")
    raise SystemExit(publicar(a.canal, a.pieza))
