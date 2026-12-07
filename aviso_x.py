"""Tweet para X de cada post de @caza_errores (29/11/2026, Enrique): cada vez que sale algo en el premium, le llega
a su chat privado con el bot el GIF de la etiqueta de precio y el copy de X, para subir él el tweet a mano.
Desde el 29/11/2026 los posts de X de @cazachollos_com usan este mismo formato (canal="cazachollos": marco de
Caza Chollos con t.me/cazachollos_com).

Formato del copy (el que aprobó):

    💎 #CHOLLO #HOGAR (-65%)

    Amazon la baja de 199,00€ ➡️ 69,99€

    🛒 https://www.amazon.es/dp/ASIN?tag=cazaerroresx-21   (Caza Chollos: cazachollosx-21)

02/12/2026 (Enrique): sin la línea del nombre del producto («NOMBRE POR MENOS DE N€ 🚨»), para generar más clics.
Con -70% o más la cabecera es ❗️ #ERRORDEPRECIO. Si falla, no toca el post del canal: solo se avisa en el log.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "aviso_x"


def eur(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + "€"


def umbral(precio: float) -> int:
    """69,99 → 70; 1.579,99 → 1.600; 380,17 → 390: el número redondo justo por encima del precio."""
    paso = 1 if precio < 20 else 5 if precio < 100 else 10 if precio < 500 else 50 if precio < 2000 else 100
    tope = math.ceil(precio / paso) * paso
    return int(tope + paso if tope <= precio else tope)


def _mayus(texto: str) -> str:
    return re.sub(r"\s+", " ", texto or "").strip().upper()


def titulo_x(titulo: str, limite: int = 48) -> str:
    """Nombre corto en mayúsculas: corta en el primer separador de la ficha y a palabra entera."""
    titulo = re.sub(r"\s+", " ", titulo or "").strip()
    for sep in (" | ", " - ", " – ", ", ", " (", ": "):
        i = titulo.find(sep)
        if i >= 15:
            titulo = titulo[:i]
            break
    # fuera las referencias de modelo tipo «Lv04d3178g» (letras y números mezclados, 7+): no venden y alargan
    titulo = " ".join(w for w in titulo.split()
                      if not (len(w) >= 7 and re.search(r"\d", w) and re.search(r"[A-Za-z]", w)))
    if len(titulo) > limite:
        titulo = titulo[:limite].rsplit(" ", 1)[0].rstrip(" ,;-–|(")
    return _mayus(titulo)


def _hashtag(seccion: str | None) -> str:
    if not seccion:
        return ""
    plano = "".join(c for c in unicodedata.normalize("NFKD", seccion) if not unicodedata.combining(c))
    return " " + plano.upper()


# 02/12/2026 (Enrique): cada red y canal con su ID de seguimiento, para ver en Amazon Afiliados cuál vende más.
# Los tweets de Caza Errores llevan cazaerroresx-21 y los de Caza Chollos cazachollosx-21.
TAGS_X = {"caza_errores": "cazaerroresx-21", "cazachollos": "cazachollosx-21"}
TAG = TAGS_X["caza_errores"]


def tag_x(canal: str = "caza_errores") -> str:
    return TAGS_X.get(canal, TAG)


def enlace_con_tag(link: str, asin: str = "", resolve=None, canal: str = "caza_errores") -> str:
    """29/11/2026 (Enrique): el enlace del tweet SIEMPRE con su tag (el de X del canal, ver TAGS_X). El corto
    (link.amazon…) se deja solo si al abrirlo lleva ese tag y ningún otro; si no, o si no se puede comprobar,
    va el largo limpio https://www.amazon.es/dp/ASIN?tag=<tag de X del canal>."""
    import urllib.parse
    import affiliate
    TAG = tag_x(canal)
    link = (link or "").strip()
    host = urllib.parse.urlparse(link).netloc.lower()
    if not (affiliate.is_short_link(link) or "amazon." in host):
        return link
    final = link
    if affiliate.is_short_link(link):
        try:
            final = (resolve or affiliate.resolve_redirects)(link)
        except Exception:  # noqa: BLE001 — no se puede comprobar: mejor el largo con tu tag
            final = ""
    tags = urllib.parse.parse_qs(urllib.parse.urlsplit(final).query).get("tag", [])
    if affiliate.is_short_link(link) and tags == [TAG]:
        return link
    asin = (affiliate.extract_asin(final) or asin or "").upper()
    if not asin:
        raise ValueError(f"no compruebo tu tag en {link}")
    return f"https://www.amazon.es/dp/{asin}?tag={TAG}"


def copy_x(titulo: str, current: float, reference: float | None, link: str, seccion: str | None = None) -> str:
    pct = round((reference - current) / reference * 100) if reference and reference > current else None
    cabecera = "❗️ #ERRORDEPRECIO" if pct and pct >= 70 else "💎 #CHOLLO"
    dto = f" (-{pct}%)" if pct else ""  # 29/11/2026 (Enrique): el descuento siempre después de los hashtags
    precio = f"Amazon la baja de {eur(reference)} ➡️ {eur(current)}" if pct else f"Amazon la deja a {eur(current)}"
    # 02/12/2026 (Enrique): sin el nombre del producto, para que haya que hacer clic (`titulo` ya no sale en el copy)
    return f"{cabecera}{_hashtag(seccion)}{dto}\n\n{precio}\n\n🛒 {link}"


# 29/11/2026 (Enrique): los posts de X de Caza Chollos salen con el mismo formato que los de Caza Errores (mismo GIF
# y mismo copy); solo cambia el marco, con la marca y el t.me de cada canal.
MARCOS = {
    "caza_errores": ("Caza Errores", "t.me/caza_errores"),
    "cazachollos": ("Caza Chollos", "t.me/cazachollos_com"),
}


def gif(current: float, reference: float | None, when: str, nombre: str, canal: str = "caza_errores") -> Path:
    """GIF de venta propio (gif_x.py) dentro del marco del canal, guardado con la paleta limpia."""
    import gif_precio
    import gif_x
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{canal}_{re.sub(r'[^A-Za-z0-9]', '', nombre) or 'precio'}_{round(current * 100)}e.gif"
    gif_precio.save(con_marco(gif_x.frames(current, reference, when), canal), str(out))
    return out


# 29/11/2026 (Enrique): el GIF con la marca de Caza Errores y su t.me para llevar tráfico al canal. Mismo marco
# con pestaña que las tarjetas; el hueco blanco está calculado para que el GIF final quede en 1280×720.
HUECO = (1208, 570)


def con_marco(frames: list, canal: str = "caza_errores") -> list:
    import numpy as np
    from PIL import Image
    import marco_canal
    plantilla = marco_canal.enmarcar(Image.new("RGB", HUECO, "white"), *MARCOS.get(canal, MARCOS["caza_errores"]),
                                     "telegram", "negro" if canal == "caza_errores" else "rojo")
    u = HUECO[0] / 1000
    x, y = round(marco_canal.BORDE * u), round((marco_canal.BORDE + marco_canal.AIRE) * u)
    base = np.array(plantilla)
    # costura clara donde la pestaña se une al marco (fila suelta más clara): se rellena con el naranja de encima
    y0 = round(marco_canal.BORDE * u)
    for fila in range(y0 - 3, y0 + 3):
        clara = (base[fila].astype(int).sum(axis=1) - base[y0 - 4].astype(int).sum(axis=1)) > 12
        naranja = (base[fila, :, 0] > 190) & (base[fila, :, 2] < 120)
        base[fila][clara & naranja] = base[y0 - 4][clara & naranja]
    blanco = (base == 255).all(axis=2)
    blanco[:y] = False  # la franja de arriba es la del marco y la pestaña
    salida = []
    for f in frames:
        lienzo = Image.new("RGB", plantilla.size, "white"); lienzo.paste(f, (x, y))
        a = np.array(lienzo)
        res = base.copy(); res[blanco] = a[blanco]
        salida.append(Image.fromarray(res))
    return salida


def enviar(token: str, chat, animacion: Path, texto: str) -> dict:
    """GIF con el copy de X debajo, en texto plano para copiarlo tal cual. Va como archivo (sendDocument sin
    detección de tipo): con sendAnimation Telegram lo pasaba a un MP4 comprimido y en el iPhone se veía borroso."""
    boundary = "----avisox" + uuid.uuid4().hex
    fields = {"chat_id": str(chat), "caption": texto, "disable_content_type_detection": "true"}
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
             for k, v in fields.items()]
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{animacion.name}\"\r\n"
                 f"Content-Type: {'image/gif' if animacion.suffix == '.gif' else 'image/jpeg'}\r\n\r\n".encode("utf-8") + animacion.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendDocument", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        result = json.loads(exc.read().decode("utf-8") or "{}")
    if not result.get("ok"):
        raise RuntimeError(f"Telegram sendDocument: {result.get('description')}")
    return result["result"]


def _aviso_texto(token: str, chat, texto: str) -> None:
    """Aviso corto a tu privado (sin vista previa del enlace, para que no ocupe)."""
    try:
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                     data=json.dumps({"chat_id": chat, "text": texto,
                                                      "link_preview_options": {"is_disabled": True}}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as exc:  # noqa: BLE001
        print(f"Aviso al privado: no ha salido ({exc})")


def avisar(token: str, titulo: str, current: float, reference: float | None, link: str,
           ref_label: str = "recomendado", seccion: str | None = None, nombre: str = "", when: str = "",
           canal: str = "caza_errores", chat=None) -> bool:
    """Manda a tu privado el GIF y el copy de X de un post recién publicado. Nunca lanza error: devuelve si salió.
    canal: "caza_errores" (premium) o "cazachollos" (free), solo cambia el marco del GIF."""
    try:
        import privado
        chat = chat or privado.admin_id()
        if not (token and chat):
            print("Tweet X: falta ADMIN_CHAT_ID o el token, no lo mando")
            return False
        if seccion is None:
            import secciones
            seccion = secciones.seccion(titulo)
        enlace = enlace_con_tag(link, nombre, canal=canal)
        if f"tag={tag_x(canal)}" not in enlace and not enlace.startswith("https://link.amazon"):
            print(f"Tweet X: el enlace {enlace} no lleva tu tag, no lo mando")
            return False
        texto = copy_x(titulo_x(titulo), current, reference, enlace, seccion)
        if not when:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            when = f"{datetime.now(ZoneInfo('Europe/Madrid')):%d/%m · %H:%M}"
        animacion = gif(current, reference, when, nombre, canal)
        # 07/12/2026 (Enrique): con BUFFER_API_KEY el tweet sale solo en tu X (Buffer, plan gratis) y al privado
        # solo te llega el aviso; si Buffer falla, te llega el GIF + copy como siempre para subirlo a mano.
        import buffer_x
        if buffer_x.activo(canal):
            tweet = buffer_x.texto_x(texto, canal)
            try:
                post_id = buffer_x.publicar(tweet, animacion)
                print(f"Tweet X ({canal}) publicado en tu X vía Buffer ({post_id})")
                print(tweet)
                variante = post_id.split(" · ", 1)[1] if " · " in post_id else ""
                _aviso_texto(token, chat, f"✅ Publicado en X ({variante})\n\n{tweet}" if variante
                             else f"✅ Publicado en X\n\n{tweet}")
                return True
            except Exception as exc:  # noqa: BLE001
                print(f"Tweet X: Buffer no lo ha publicado ({exc}); te lo mando al privado")
                texto = f"⚠️ No ha salido solo en X ({exc}). Súbelo tú:\n\n{tweet}"
        res = enviar(token, chat, animacion, texto)
        tipo = "animación (Telegram lo pasó a MP4)" if "animation" in res else "archivo original"
        info = res.get("document") or {}
        print(f"Tweet X ({canal}) enviado a tu privado como {tipo} · {info.get('file_name')} {info.get('mime_type')} "
              f"{info.get('file_size')} B · enlace {enlace}")
        print(texto)
        return True
    except Exception as exc:  # noqa: BLE001 — el post del canal ya salió; esto es un extra
        print(f"Tweet X: no he podido mandarlo ({exc})")
        return False
