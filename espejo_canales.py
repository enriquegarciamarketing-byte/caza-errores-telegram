"""Vigía de canales: lo que salga en los canales de @kevincrestt sale al momento en el premium @caza_errores.

21/11/2026: Enrique quiere que los posts de
  t.me/erroresychollos · t.me/erroresycholloswarehouse · t.me/erroresychollosropa
se detecten al instante y se publiquen en su premium con su formato.

Cómo funciona
- Mira la vista pública de cada canal (t.me/s/<canal>) cada ~20 s. No hace falta cuenta ni sesión de Telegram.
  23/11/2026: los canales que tienen la vista web desactivada (erroresychollosropa, erroresychollosbasicos) se leen
  con una cuenta de Telegram (Telethon) si están los secretos TG_API_ID, TG_API_HASH y TG_SESSION
  (la sesión se saca una vez en el Mac con tools/sesion_telegram.py). Sin esos secretos, esos canales no se copian.
- De cada post nuevo saca el ASIN del botón «Comprar en Amazon» (le quita el tag kevincrestt-21).
- Stock y foto salen de la API oficial de Amazon. Los precios, desde el 23/11/2026, son SIEMPRE los de la tarjeta
  de Kevin (Enrique: «pon los datos de Kevin, tenlo en cuenta para las próximas veces»): precio actual, ahorro y
  -% leídos con OCR (precios_kevin.py) y el normal = actual + ahorro. Si su tarjeta no se puede leer o no cuadra,
  se usan los de la API como antes. En el canal warehouse el precio es el de segunda mano y el nuevo va tachado.
- Monta la tarjeta del premium (tarjeta_premium.py) y el copy de Enrique, con su enlace cazachollos0c-21,
  y lo publica en el canal. Queda en state/premium_manual.json para que la vigilancia lo pase a AGOTADO.
- Si algo falla (sin ASIN, sin precio, agotado), no publica y avisa a Enrique en su privado con el enlace.
- La primera vez que ve un canal solo apunta por dónde va: no republica lo antiguo.

12/12/2026: en cada vuelta mira también tu canal @caza_errores y los posts que subas a mano con un enlace de
Amazon los rehace en el mismo mensaje con la tarjeta y el copy del canal (manual_canal.py).

Uso:  python espejo_canales.py --minutos 345 [--privado] [--seco]
  --privado  manda los posts a tu chat (prueba) en vez de al canal
  --seco     solo lee los canales y dice qué publicaría
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state" / "espejo_canales.json"
from affiliate import TAG_ERRORES_TG as TAG  # 02/12/2026: cazaerrorestg-21 (Telegram Caza Errores)
MADRID = ZoneInfo("Europe/Madrid")
PREMIUM = os.environ.get("PREMIUM_CHAT_ID", "").strip() or "-1004494143183"  # Caza Errores | PREMIUM
CANALES = {
    "erroresychollos": "general",
    "erroresycholloswarehouse": "warehouse",
    "erroresychollosropa": "ropa",
    "ErroresRutaYChollos": "general",  # 22/11/2026: lo pidió Enrique
    "erroresychollosbasicos": "basicos",  # 23/11/2026: lo pidió Enrique (Errores y Chollos Básicos de Kevin)
    "ZorroAhorrador": "general",  # 01/12/2026: lo pidió Enrique (errores de precio → Caza Errores)
}
# 01/12/2026: canales con «Precio habitual» en el texto (precio actual siempre de la API)
HABITUAL_EN_TEXTO = {"ZorroAhorrador"}
CADA = 20          # segundos entre vueltas
REPETIDO_DIAS = 3  # un mismo ASIN no se vuelve a publicar en estos días
ERROR_PCT = 70     # desde -70% es #ErrorDePrecio (umbral del premium)
# 23/11/2026: en estos canales el copy lleva la reventa y el ROI (Enrique los quiere para revender)
# 25/11/2026: también ErroresRutaYChollos, con el mismo formato que erroresychollos
SIN_FREE = False  # True en los repasos (--repasar): solo premium
REVENTA_CANALES = {"erroresychollos", "erroresycholloswarehouse", "ErroresRutaYChollos"}
# 25/11/2026: canales con su propia tarjeta (precio real de estos meses) y los precios también en el texto
PRECIOS_EN_TEXTO = {"ErroresRutaYChollos"}
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def log(msg: str) -> None:
    print(f"[{datetime.now(MADRID):%H:%M:%S}] {msg}", flush=True)


# ------------------------------------------------------------------ leer los canales

POST_RE = re.compile(r'data-post="([A-Za-z0-9_]+)/(\d+)"')
HREF_RE = re.compile(r'href="([^"]+)"')
TEXT_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
FOTO_RE = re.compile(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)")


def html_a_texto(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    return html.unescape(fragment).strip()


def parse_canal(page: str) -> list[dict]:
    """Posts de la vista pública t.me/s/<canal>: id, texto y enlaces (botones incluidos)."""
    marks = list(POST_RE.finditer(page))
    posts = []
    for i, m in enumerate(marks):
        chunk = page[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(page)]
        text = TEXT_RE.search(chunk)
        posts.append({
            "canal": m.group(1),
            "id": int(m.group(2)),
            "texto": html_a_texto(text.group(1)) if text else "",
            "enlaces": [html.unescape(h) for h in HREF_RE.findall(chunk)],
            "foto": (lambda f: html.unescape(f.group(1)) if f else None)(FOTO_RE.search(chunk)),  # su tarjeta
        })
    return posts


def leer_canal(canal: str) -> list[dict]:
    req = urllib.request.Request(f"https://t.me/s/{canal}", headers={"User-Agent": UA, "Accept-Language": "es-ES"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        page = resp.read().decode("utf-8", "replace")
    return [p for p in parse_canal(page) if p["canal"].lower() == canal.lower()]


class LectorCuenta:
    """Lee los canales sin vista web pública con una cuenta de Telegram (solo lectura, sesión en TG_SESSION)."""

    def __init__(self, api_id: int, api_hash: str, session: str):
        from telethon.sync import TelegramClient
        from telethon.sessions import StringSession
        self.client = TelegramClient(StringSession(session), api_id, api_hash)
        self.client.connect()
        if not self.client.is_user_authorized():
            raise RuntimeError("la sesión TG_SESSION ya no vale (hay que sacarla otra vez)")

    @classmethod
    def from_env(cls) -> "LectorCuenta | None":
        api_id = os.environ.get("TG_API_ID", "").strip()
        api_hash = os.environ.get("TG_API_HASH", "").strip()
        session = os.environ.get("TG_SESSION", "").strip()
        if not (api_id and api_hash and session):
            return None
        try:
            lector = cls(int(api_id), api_hash, session)
        except Exception as exc:  # sin cuenta el vigía sigue con la vista web
            log(f"Cuenta de Telegram no disponible ({exc})")
            return None
        log("Cuenta de Telegram lista para los canales sin vista web")
        return lector

    def leer(self, canal: str, limite: int = 20) -> list[dict]:
        posts = []
        for m in self.client.get_messages(canal, limit=limite):
            enlaces = []
            for ent, txt in (m.get_entities_text() or []):
                url = getattr(ent, "url", None) or (txt if type(ent).__name__ == "MessageEntityUrl" else None)
                if url:
                    enlaces.append(url)
            for row in getattr(m.reply_markup, "rows", None) or []:  # botón «Comprar en Amazon»
                for button in row.buttons:  # según la versión: button.url o button.type.url
                    url = getattr(button, "url", None) or getattr(getattr(button, "type", None), "url", None)
                    if url:
                        enlaces.append(url)
            foto = (lambda msg=m: self.client.download_media(msg, file=bytes)) if getattr(m, "photo", None) else None
            posts.append({"canal": canal, "id": m.id, "texto": m.message or "", "enlaces": enlaces,
                          "fecha": m.date.timestamp() if getattr(m, "date", None) else None, "foto_bytes": foto})
        return posts


def leer_posts(canal: str, lector: "LectorCuenta | None", state: dict) -> list[dict]:
    """Vista web t.me/s/ y, si el canal la tiene desactivada, la cuenta de Telegram."""
    if lector and canal in state.get("por_cuenta", []):
        return lector.leer(canal)
    posts = leer_canal(canal)
    if posts or not lector:
        return posts
    posts = lector.leer(canal)
    if posts:
        state.setdefault("por_cuenta", []).append(canal)
        log(f"{canal}: sin vista web, lo leo con la cuenta de Telegram")
    return posts


def enlace_amazon(post: dict) -> str | None:
    import affiliate
    for url in post["enlaces"]:
        host = urllib.parse.urlparse(url).netloc.lower()
        if ("amazon." in host and "/dp/" in url) or "/gp/product/" in url or affiliate.is_short_link(url):
            return url
    return None


# ------------------------------------------------------------------ datos que aporta su post

ETIQUETAS = re.compile(r"(SEGUNDA MANO|SUPER ?OFERTA|PRECIAZO|ERROR(?: DE PRECIO)?|CHOLLAZO|CHOLLO|OFERTA FLASH|MÍNIMO HISTÓRICO)", re.I)


# 01/12/2026: líneas de sus posts que no son el producto («Quedaban 3 unidades al verificar», «Envío gratis»…)
NO_ES_NOMBRE = re.compile(
    r"^(quedaba|quedan|solo queda|sólo queda|últimas|ultimas|unidades|env[ií]o|entrega|llega|stock|cup[oó]n|precio|"
    r"antes|ahorr|descuento|rebaja|oferta (flash|rel[aá]mpago)|prime|valoraci|opiniones|\d+([.,]\d+)?\s*(estrellas|"
    r"opiniones|valoraciones)|#|link|enlace|compra|ver en|disponible|agotad|v[aá]lido|c[oó]digo)", re.I)


def _sin_emoji_inicial(line: str) -> str:
    return re.sub(r"^[^\wÁÉÍÓÚÑáéíóúñ¡¿(]+", "", line).strip()


def datos_post(texto: str) -> dict:
    """Del texto del post saca la etiqueta (SUPEROFERTA…), el nombre corto, quién lo vende, estado y talla."""
    lines = [l.strip() for l in texto.splitlines() if l.strip()]
    out: dict = {}
    for line in lines:
        clean = _sin_emoji_inicial(line)
        low = clean.lower()
        base = re.split(r"\s*·\s*", clean)[0]  # «CHOLLAZO · -60%» (ErroresRutaYChollos)
        if "etiqueta" not in out and ETIQUETAS.fullmatch(base.upper().strip("!¡ ")):
            out["etiqueta"] = clean.upper()
            continue
        if low.startswith("precio en amazon") or re.search(r"pueden? cambiar", low) or low.startswith("en calidad de") \
                or re.match(r"\d{1,2}/\d{1,2}(/\d{2,4})?\s+\d{1,2}:\d{2}", low):  # «01/12 13:55 · Los precios…»
            continue
        if line.startswith("⚠") or "embalaje" in low:
            out.setdefault("aviso", clean)
        elif "vendido por" in low or "enviado por" in low:
            out.setdefault("vendedor", clean)
        elif re.match(r"(estado|condici[oó]n)\b", low) or "reacondicionado" in low or "como nuevo" in low:
            out.setdefault("estado", re.sub(r"^(estado|condici[oó]n)\s*:?\s*", "", clean, flags=re.I))
        elif re.match(r"tallas?\b", low):
            out.setdefault("talla", re.sub(r"^tallas?\s*:?\s*", "", clean, flags=re.I))
        elif "nombre" not in out and "etiqueta" in out and 3 <= len(clean) <= 120 \
                and not re.search(r"\d,\d{2}\s*€", clean) and not NO_ES_NOMBRE.match(clean):  # nunca el precio
            out["nombre"] = clean
    return out


# ------------------------------------------------------------------ copy y publicación

def eur(value: float) -> str:
    whole, dec = f"{value:,.2f}".split(".")
    return f"{whole.replace(',', '.')},{dec}€"


def titulo_corto(title: str, limite: int = 70) -> str:
    """Nombre limpio para el móvil: corta en el primer separador de la ficha (| - , «(») y a palabra entera."""
    title = re.sub(r"\s+", " ", title or "").strip()
    for sep in (" | ", " - ", " – ", ", ", " ("):
        i = title.find(sep)
        if i >= 25:
            title = title[:i]
            break
    if len(title) <= limite:
        return title
    cut = title[:limite].rsplit(" ", 1)[0].rstrip(" ,;-–|(")
    # 01/12/2026: que no acabe en «con», «de», «para»…
    while re.search(r"\s(con|de|del|para|y|e|en|la|el|los|las|por|sin|a|al|pack)$", cut, re.I):
        cut = cut.rsplit(" ", 1)[0].rstrip(" ,;-–|(")
    return cut


def enlace_visible(link: str) -> str:
    """Lo que se ve en el copy: el enlace corto amazon.es/dp/ASIN, sin https ni tag (21/11/2026, Enrique).
    Al pinchar lleva al enlace largo con su tag (caption_html lo convierte en hipervínculo)."""
    m = re.search(r"/dp/([A-Z0-9]{10})", link or "")
    return f"amazon.es/dp/{m.group(1)}" if m else link


def reventa(nombre: str, title: str, current: float, reference: float | None) -> dict | None:
    """Reventa ESTIMADA por fórmula (01/12/2026, Enrique: «en vez de buscar en Vinted o Wallapop, hacer siempre la
    estimación de ROI tú y ponerlo como ROI estimado»): precio normal × factor de su categoría
    (config.json → resale.estimate) y, si la marca no es conocida (PVP que suele estar inflado), la mitad.
    ROI = (reventa - precio) / precio. Sin beneficio, no se pone nada."""
    import premium
    import filtro_reventa
    if not reference or reference <= current:
        return None
    try:
        rules = json.loads((ROOT / "config.json").read_text(encoding="utf-8")).get("resale") or {}
    except (OSError, ValueError):
        rules = {}
    cand = {"brand": "", "name": nombre, "title": title or nombre, "price": current}
    est = (rules.get("estimate") or {})
    cat = premium.priority_info(cand, rules).get("id") or ""
    factor = float((est.get("factors") or {}).get(cat, est.get("default_factor", 0.6)))
    if not filtro_reventa.marca_conocida(nombre, title or ""):
        factor = round(factor / 2, 2)
    precio, fuente = round(reference * factor, 2), f"estimación {round(factor * 100)}% del normal"
    beneficio = precio - current
    log(f"  reventa ~{precio:.0f}€ ({fuente}) · beneficio {beneficio:.0f}€")
    if beneficio < 1:
        return None
    return {"precio": precio, "beneficio": beneficio, "roi": round(beneficio / current * 100), "fuente": fuente}


def hacer_copy(nombre: str, live: dict, extra: dict, tipo: str, link: str, venta: dict | None = None,
               plataforma: str | None = None) -> str:
    """Copy de Caza Errores (01/12/2026, versión final que pasó Enrique):

        ❗️ #ErrorPrecio #ReventaWallapop (-87%)   ← 💎 #Chollo por debajo de -70%; sin reventa, la sección (#Hogar…)
        Título corto                              ← negrita (premium_manual.caption_html)
        💶 Precio: 2,99€
        ♻️ En segunda mano ronda los 60€          ← sin reventa: «🔥 Ahorro: 20,43€»
        📈 +27€ por unidad · ROI +82%             ← «por par» en calzado
        👕 Talla M / 📦 Segunda mano · estado / 🎟️ cupón / ⚠️ aviso / 🚚 plazo / 🏷️ vendedor externo (si hay)
        🛒 enlace
    Botones «Comprar en Amazon» y Caza Chollos debajo (botones_premium.py)."""
    current, reference = live["price"], live.get("reference")
    pct = round((reference - current) / reference * 100) if reference else None
    error = (pct is not None and pct >= ERROR_PCT) or "ERROR" in (extra.get("etiqueta") or "")
    if plataforma and venta:
        etiqueta = f"#Reventa{plataforma}"
    else:
        import secciones
        etiqueta = secciones.seccion(f"{nombre} {live.get('title') or ''}",
                                     "general" if tipo == "warehouse" else tipo) or ""
    cabecera = " ".join(x for x in ("❗️ #ErrorPrecio" if error else "💎 #Chollo", etiqueta) if x) \
        + (f" (-{pct}%)" if pct else "")
    lines = [cabecera, "", titulo_corto(nombre, 55), "", f"💶 Precio: {eur(current)}"]
    if venta:
        texto = f"{nombre} {live.get('title') or ''}".lower()
        unidad = "por par" if re.search(r"zapatill|zapato|bota|sandalia|deportiva|sneaker", texto) else "por unidad"
        lines.append(f"♻️ En segunda mano ronda los {venta['precio']:.0f}€")
        lines.append(f"📈 +{venta['beneficio']:.0f}€ {unidad} · ROI +{venta['roi']}%")
    elif reference:
        lines.append(f"🔥 Ahorro: {eur(reference - current)}")

    detalles = []
    if tipo == "ropa" and extra.get("talla"):
        detalles.append(f"👕 Talla {extra['talla']}")
    if tipo == "warehouse":
        estado = (extra.get("estado") or "").replace("Reacondicionado - ", "").strip()
        detalles.append("📦 Segunda mano" + (f" · {estado[:1].upper()}{estado[1:]}" if estado else ""))
    if extra.get("cupon"):  # 30/11/2026: «🎟️ Aplica el cupón de 10€» (el precio ya lo lleva descontado)
        detalles.append(extra["cupon"])
    if extra.get("aviso"):
        detalles.append(f"⚠️ {extra['aviso']}")
    if extra.get("envio"):  # 01/12/2026: «🚚 Envío en 1 a 3 meses»
        detalles.append(f"🚚 {extra['envio']}")
    vendedor = vendedor_corto(extra.get("vendedor") or "")
    if vendedor:  # 11/11/2026: si no lo vende Amazon, se dice quién
        detalles.append(f"🏷️ {vendedor}")
    if detalles:
        lines += [""] + detalles
    lines += ["", f"🛒 {enlace_visible(link)}"]
    return "\n".join(lines)


def vendedor_corto(vendedor: str) -> str:
    """«Amazon España · Gorgeri, enviado por Amazon · 92% positivas (431 valoraciones)» → «Vendido por Gorgeri».
    Vacío si lo vende Amazon."""
    if not vendedor or re.search(r"vendido (y enviado )?por amazon\b", vendedor, re.I):
        return ""
    partes = [p.strip() for p in re.split(r"\s*·\s*", vendedor)
              if p.strip() and not re.search(r"positiv|valoraci|^amazon(\.es| españa)?$", p.strip(), re.I)]
    if not partes:
        return ""
    nombre = re.sub(r"^vendido por\s*", "", re.split(r"(,| y)\s*enviado por", partes[0], flags=re.I)[0], flags=re.I).strip()
    if not nombre or nombre.lower().startswith("amazon"):
        return ""
    return f"Vendido por {nombre}"


def cargar_estado() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"ultimo": {}, "publicados": []}


def guardar_estado(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    state["publicados"] = state["publicados"][-300:]
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def subir_memoria(msg: str) -> None:
    """Guarda la memoria en el repo tras cada publicación (si el job se corta, no repite posts)."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    script = ROOT / "tools" / "guardar_espejo.sh"
    subprocess.run(["bash", str(script), msg], cwd=ROOT, check=False)


def ya_publicado(asin: str, state: dict) -> bool:
    limite = time.time() - REPETIDO_DIAS * 86400
    if any(p["asin"] == asin and p["t"] > limite for p in state["publicados"]):
        return True
    import premium_manual  # también los que Enrique ha subido a mano
    return any(p.get("asin") == asin and p.get("t", 0) > limite and not p.get("agotado")
               for p in premium_manual.load_state().get("posts", []))


def avisar(tg, texto: str) -> None:
    import privado
    admin = privado.admin_id()
    if not admin:
        return
    try:
        tg.call("sendMessage", {"chat_id": admin, "text": texto, "disable_web_page_preview": True})
    except Exception as exc:  # el aviso nunca tumba el vigía
        log(f"  No he podido avisarte: {exc}")


def segunda_mano(api, asin: str) -> dict | None:
    """Canal warehouse: SIEMPRE el precio de segunda mano (22/11/2026, Enrique: «de ese canal siempre pilla los
    precios de segunda mano»). El precio nuevo de la ficha solo sirve de referencia tachada («Nuevo precio»),
    igual que en la tarjeta de @kevincrestt (p. ej. Lefant M3 MAX: 214,58€ como nuevo frente a 899,99€ nuevo).
    Antes se cogía la oferta nueva si había stock y salió a 899,99€."""
    from amazon_api import ApiError
    nuevo = api.get_item(asin)
    try:
        used = api.get_item(asin, condition="Used")
    except ApiError as exc:
        log(f"  {asin}: la API no me da la oferta de segunda mano ({exc})")
        used = None
    if not (used and used.get("in_stock") and used.get("price")):
        log(f"  {asin}: sin oferta de segunda mano en la API, no lo publico con el precio nuevo")
        return {**(used or {}), "price": None, "in_stock": False, "title": (nuevo or {}).get("title"),
                "image": (nuevo or {}).get("image")}
    out = dict(used)
    out.setdefault("title", (nuevo or {}).get("title"))
    out["title"] = out.get("title") or (nuevo or {}).get("title")
    out["image"] = out.get("image") or (nuevo or {}).get("image")
    precio_nuevo = (nuevo or {}).get("price")
    if precio_nuevo and precio_nuevo > used["price"]:
        out["saving_basis"] = precio_nuevo
        out["ref_label"] = "nuevo"
    log(f"  {asin}: segunda mano {used.get('condition') or '?'} a {used['price']} (nuevo {precio_nuevo})")
    return out


def procesar(post: dict, tipo: str, api, tg, state: dict, privado_: bool, seco: bool) -> None:
    from premium_manual import clean_link, caption_html, load_state, save_state, photo_for, OUT
    from tarjeta_premium import crear_tarjeta
    import premium_manual

    origen = f"https://t.me/{post['canal']}/{post['id']}"
    import vetados
    veto = vetados.vetado(post.get("texto") or "")
    if veto:  # 25/11/2026: nada de Funko en ningún canal
        log(f"  {origen}: vetado («{veto}»), no lo publico")
        return
    raw = enlace_amazon(post)
    if not raw:
        log(f"  {origen}: sin enlace de Amazon, lo salto")
        return
    try:
        link = clean_link(raw)  # https://www.amazon.es/dp/ASIN?tag=cazaerrorestg-21, sin rastro de su tag
    except ValueError as exc:
        avisar(tg, f"⚠️ Vigía: no saco el producto de {origen} ({exc})")
        return
    asin = link.split("/dp/")[1][:10]
    if f"tag={TAG}" not in link or "kevincrestt" in link:
        avisar(tg, f"⚠️ Vigía: el enlace de {origen} no queda con tu tag, no lo publico")
        return
    try:
        al_premium(post, tipo, api, tg, state, privado_, seco, origen, link, asin)
    finally:  # 01/12/2026: en Caza Chollos sale todo, vaya o no al premium
        al_free(post, tipo, asin, api, tg, state, privado_, seco)


def al_free(post: dict, tipo: str, asin: str, api, tg, state: dict, privado_: bool, seco: bool) -> None:
    """Lo de los canales de Kevin, también en Caza Chollos con su formato normal y sus reglas (01/12/2026).
    Los canales que ya lee el vigía free (erroresychollos…) los publica él. Warehouse (segunda mano) también va,
    con #REACONDICIONADO y el precio de segunda mano (01/12/2026, Enrique: «sí que quiero que salgan en Caza Chollos»)."""
    import espejo_free as ef
    conf = ef.reglas()
    if SIN_FREE or post["canal"].lower() in {c.lower() for c in conf.get("fuentes") or []}:
        return
    fstate = state.setdefault("free", {"publicados": []})
    try:
        res = ef.publicar_asin(asin, post, api, tg, fstate, conf, privado_, seco, guardar=_guardar_free(state),
                               segunda=tipo == "warehouse",
                               cola=None if (privado_ or seco) else fstate.setdefault("cola", []))
    except Exception as exc:  # Caza Chollos nunca tumba el vigía del premium
        res = f"fallo ({exc})"
    log(f"  Caza Chollos: {res}")


def _guardar_free(state: dict):
    def guardar(msg: str) -> None:
        guardar_estado(state)
        if os.environ.get("GITHUB_ACTIONS"):
            subprocess.run(["bash", str(ROOT / "tools" / "guardar_memoria.sh"), msg, "state/canal_nube.json"],
                           cwd=ROOT, check=False)
            subir_memoria(msg)
    return guardar


def cola_free(api, tg, state: dict, privado_: bool, seco: bool) -> None:
    """Lo que esperaba turno para Caza Chollos (ritmo del canal), en cuanto haya hueco (01/12/2026)."""
    cola = (state.get("free") or {}).get("cola")
    if not cola or privado_ or seco:
        return
    import espejo_free as ef
    try:
        ef.vaciar_cola(cola, api, tg, state["free"], ef.reglas(), guardar=_guardar_free(state), log_=log)
    except Exception as exc:
        log(f"Cola de Caza Chollos: fallo ({exc})")
    guardar_estado(state)


def al_premium(post: dict, tipo: str, api, tg, state: dict, privado_: bool, seco: bool, origen: str, link: str,
               asin: str) -> None:
    from premium_manual import caption_html, load_state, save_state, photo_for, OUT
    from tarjeta_premium import crear_tarjeta
    import vetados
    import filtro_reventa

    if ya_publicado(asin, state) and not (privado_ or seco):  # en prueba (privado o seco) se enseña igual
        log(f"  {origen}: {asin} ya está en el premium, lo salto")
        return

    live = segunda_mano(api, asin) if (api and tipo == "warehouse") else (api.get_item(asin) if api else None)
    if live and live.get("price") and not live.get("in_stock") and live.get("envio_tardio"):
        log(f"  {origen}: {asin} sin stock inmediato ({live['envio_tardio']}), lo publico con el plazo")
    elif not live or not live.get("price") or not live.get("in_stock"):
        motivo = "sin datos en la API" if not live else ("agotado" if not live.get("in_stock") else "sin precio")
        log(f"  {origen}: {asin} {motivo}, no lo publico")
        avisar(tg, f"⚠️ Vigía: {origen} ({asin}) {motivo} en Amazon, no lo he publicado.\n{link}")
        return
    veto = vetados.vetado(live.get("title") or "")
    if veto:
        log(f"  {origen}: {asin} vetado («{veto}»), no lo publico")
        return
    basis = live.get("saving_basis")
    api_price_raw = live["price"]  # el de la API (sin cupón), antes de que lo cambien los precios de Kevin
    live["reference"] = basis if basis and basis > live["price"] else None
    import precios_kevin
    if post["canal"] in PRECIOS_EN_TEXTO:  # 25/11/2026: sus precios van en el texto, no en una tarjeta
        # precio actual: su tarjeta (cuadrada con el ahorro) o, si no se lee, su texto
        tarjeta = precios_kevin.desde_post_ruta(post)
        en_texto = precios_kevin.desde_texto(post["texto"])
        texto = tarjeta or en_texto
        if texto:
            current = texto["current"]
            # 25/11/2026 (Enrique: «quiero que llame el PVP siempre»): tachado = PVP. El «PVP ~~X~~» de su post o
            # el recomendado de la ficha de Amazon, el más alto; sin PVP, su precio real/habitual.
            pvps = [x for x in ((en_texto or {}).get("reference") if (en_texto or {}).get("ref_label") == "recomendado"
                                else None, live["reference"]) if x and x > current]
            otros = [x for x in (texto["reference"], (en_texto or {}).get("reference")) if x and x > current]
            ref, label = (max(pvps), "recomendado") if pvps else ((max(otros), texto["ref_label"]) if otros
                                                                  else (None, "recomendado"))
            log(f"  {asin}: precio del post {current} · tachado {ref} ({label})"
                f" · API {live['price']} / {live['reference']}")
            live["price"], live["reference"], live["ref_label"] = current, ref, label
        else:
            log(f"  {asin}: no leo los precios del texto, uso los de la API")
        kevin = None
    elif post["canal"] in HABITUAL_EN_TEXTO:
        # 01/12/2026 (@ZorroAhorrador): precio actual de la API (el de ahora mismo) y tachado su «precio habitual»
        hab = precios_kevin.habitual_libre(post.get("texto") or "")
        if hab and hab["reference"] > live["price"]:
            log(f"  {asin}: precio del post {hab['current']} · habitual {hab['reference']} · API {live['price']}")
            live["reference"], live["ref_label"] = hab["reference"], "habitual"
        kevin = None
    else:
        kevin = precios_kevin.desde_post(post)  # 23/11/2026: los precios, siempre los de la tarjeta de Kevin
    if kevin:
        log(f"  {asin}: precios de Kevin {kevin['current']} / {kevin['reference']} (-{kevin['pct']}%)"
            f" · API {live['price']} / {live['reference']}")
        live["price"], live["reference"] = kevin["current"], kevin["reference"]
        # warehouse: el tachado de su tarjeta es el precio nuevo (07/12/2026: la API daba el mismo de nuevo y usado)
        live["ref_label"] = "nuevo" if tipo == "warehouse" else "normal"
    elif post["canal"] not in PRECIOS_EN_TEXTO | HABITUAL_EN_TEXTO:
        log(f"  {asin}: no leo los precios de la tarjeta de Kevin, uso los de la API")

    # 30/11/2026 (Enrique): con cupón de Amazon, precio final con el cupón aplicado y la línea «🎟️ Aplica el
    # cupón de X€». La API no da cupones: se lee del texto del post. Si el precio que da el post ya es más bajo
    # que el de la API, el cupón ya viene descontado y solo se añade la línea.
    import cupones
    cupon = cupones.desde_texto(post.get("texto") or "")
    if cupon:
        api_price = float(api_price_raw) if api_price_raw else None
        if api_price is None or live["price"] >= api_price - 0.009:
            final = cupones.aplicar(float(live["price"]), cupon)
            if final < live["price"]:
                log(f"  {asin}: cupón → {live['price']} pasa a {final}")
                live["price"] = final
            else:
                cupon = None
        if cupon and live.get("reference") and live["reference"] <= live["price"]:
            live["reference"] = None
    extra = datos_post(post["texto"])
    if live.get("envio_tardio") and not live.get("in_stock"):
        extra["envio"] = live["envio_tardio"]
    if cupon:
        extra["cupon"] = cupones.linea(cupon)
    nombre = extra.get("nombre") or titulo_corto(live.get("title") or "")
    # 01/12/2026 (Enrique): en Caza Errores solo lo que sirve para revender con buen ROI (filtro_reventa.py)
    reglas_rv = filtro_reventa.reglas()
    # 01/12/2026 (Enrique, «con que tenga un dto del 70% mínimo podría salir como error»): desde -70% sale en
    # Caza Errores como #ErrorDePrecio aunque no pase el filtro de reventa (Funko y vetados siguen fuera).
    ref_ = live.get("reference")
    pct_ = round((ref_ - live["price"]) / ref_ * 100) if ref_ and ref_ > live["price"] else 0
    directo = pct_ >= float(reglas_rv.get("error_directo_pct", ERROR_PCT))
    fuera = filtro_reventa.no_revendible(nombre, live.get("title") or "", reglas_rv)
    if fuera and not directo:
        log(f"  {origen}: {asin} no es de reventa («{fuera}»), solo va a Caza Chollos")
        return
    venta = reventa(nombre, live.get("title") or "", live["price"], live["reference"])
    # 01/12/2026 (Enrique, con un KIMISS a 7,69€: «no sirve para reventa, en AliExpress está más barato»): lo barato
    # y las marcas genéricas con PVP inflado nunca van a Caza Errores, ni con -70%.
    poca = filtro_reventa.motivo_poca_cosa(nombre, live.get("title") or "", float(live["price"]), venta, reglas_rv)
    if poca:
        log(f"  {origen}: {asin} {poca}, solo va a Caza Chollos")
        return
    flojo = fuera or filtro_reventa.motivo_sin_roi(venta, reglas_rv)
    if flojo and not directo:
        log(f"  {origen}: {asin} {flojo}, solo va a Caza Chollos")
        return
    if flojo:  # error de precio directo: la reventa estimada se enseña si hay (salvo lo que no es de reventa)
        log(f"  {origen}: {asin} -{pct_}%, error de precio directo aunque {flojo}")
        if fuera:
            venta = None
        donde = filtro_reventa.plataforma(nombre, live.get("title") or "", tipo) if venta else None
    else:
        donde = filtro_reventa.plataforma(nombre, live.get("title") or "", tipo)
    copy = hacer_copy(nombre, live, extra, tipo, link, venta, donde)
    if seco:
        log(f"  [seco] {origen} → publicaría:\n{copy}")
        return

    when = f"{datetime.now(MADRID):%d/%m · %H:%M}"
    image = live.get("image")
    if not image:
        avisar(tg, f"⚠️ Vigía: {asin} sin foto en la API, no lo he publicado.\n{link}")
        return
    spec = {"asin": asin, "image": image}
    ref_label = live.get("ref_label") or "recomendado"
    card = crear_tarjeta(photo_for(spec, asin), live["reference"], live["price"], when, OUT / f"{asin}.jpg",
                         ref_label=ref_label)
    caption = caption_html(copy, {enlace_visible(link): link})
    import privado
    chat = privado.admin_id() if privado_ else PREMIUM
    import botones_premium
    import imagen_publica  # 30/11/2026: la imagen dentro del texto, como Chollometro
    msg = imagen_publica.enviar(tg, chat, card, caption, botones_premium.teclado(link), asin) \
        or tg.send_photo(chat, card, caption, {"reply_markup": botones_premium.teclado(link)})
    pct = round((live["reference"] - live["price"]) / live["reference"] * 100) if live["reference"] else 0
    log(f"  PUBLICADO {asin} ({nombre}) · {eur(live['price'])} · -{pct}% → mensaje {msg['message_id']}"
        + (" [privado]" if privado_ else ""))
    if privado_:
        return
    state["publicados"].append({"asin": asin, "origen": origen, "message_id": msg["message_id"], "t": int(time.time())})
    guardar_estado(state)
    manual = load_state()  # así la vigilancia de cada hora y el sello AGOTADO lo tratan igual que los tuyos
    manual["posts"].append({"message_id": msg["message_id"], "asin": asin, "link": link, "image": image,
                            "reference": live["reference"], "current": live["price"], "when": when,
                            "ref_label": ref_label, "caption": caption, "t": int(time.time()),
                            "auto": origen, "vista_previa": msg.get("vista_previa") or ""})
    save_state(manual)
    subir_memoria(f"Vigía: {asin} publicado en el premium")
    import aviso_x, secciones  # 29/11/2026: GIF + copy de X a tu privado para subir el tweet a mano
    aviso_x.avisar(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), nombre, live["price"], live["reference"], link,
                   ref_label, secciones.seccion(f"{nombre} {live.get('title') or ''}", tipo), asin, when)


def vuelta(api, tg, state: dict, privado_: bool, seco: bool, lector: "LectorCuenta | None" = None) -> None:
    import manual_canal  # 12/12/2026: tus posts a mano en @caza_errores se rehacen con el formato del canal
    manual_canal.vuelta(api, tg, state, privado_, seco)
    cola_free(api, tg, state, privado_, seco)
    for canal, tipo in CANALES.items():
        try:
            posts = leer_posts(canal, lector, state)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log(f"{canal}: no responde ({exc})")
            continue
        except Exception as exc:  # p. ej. FloodWait de la cuenta: se reintenta en la siguiente vuelta
            log(f"{canal}: fallo leyendo con la cuenta ({exc})")
            continue
        if not posts:
            if canal not in state.setdefault("sin_vista", []):  # avisa una vez: la web t.me/s/ no enseña sus posts
                state["sin_vista"].append(canal)
                log(f"{canal}: la vista web t.me/s/{canal} no muestra posts, no puedo vigilarlo")
                avisar(tg, f"⚠️ Vigía: t.me/{canal} no tiene vista web pública y no hay cuenta de Telegram "
                           "(secretos TG_API_ID, TG_API_HASH y TG_SESSION), ese canal no se está copiando.")
                guardar_estado(state)
            continue
        if canal in state.get("sin_vista", []):
            state["sin_vista"].remove(canal)
        ultimo = state["ultimo"].get(canal)
        top = max(p["id"] for p in posts)
        if ultimo is None:  # primera vez: solo apunto por dónde va
            state["ultimo"][canal] = top
            log(f"{canal}: empiezo a vigilar desde el post {top}")
            guardar_estado(state)
            continue
        for post in sorted((p for p in posts if p["id"] > ultimo), key=lambda p: p["id"]):
            log(f"{canal}: post nuevo {post['id']}")
            try:
                procesar(post, tipo, api, tg, state, privado_, seco)
            except Exception as exc:  # un post raro nunca para el vigía
                log(f"  Error con {canal}/{post['id']}: {exc}")
                avisar(tg, f"⚠️ Vigía: fallo con https://t.me/{canal}/{post['id']} ({exc}). Súbelo a mano si vale.")
            state["ultimo"][canal] = post["id"]
            guardar_estado(state)


class Callado:
    """Bot de Telegram que publica pero no te manda avisos al privado (para repasar posts antiguos)."""

    def __init__(self, tg):
        self.tg = tg
        self.saltados = 0

    def call(self, method, params=None):
        if method == "sendMessage" and not (params or {}).get("link_preview_options"):  # los posts con la imagen
            self.saltados += 1                                                             # dentro sí salen
            return {}
        return self.tg.call(method, params)

    def send_photo(self, *args, **kwargs):
        return self.tg.send_photo(*args, **kwargs)


def repasar(canal: str, dias: float, api, tg, state: dict, privado_: bool, seco: bool,
            lector: "LectorCuenta | None") -> int:
    """23/11/2026: publica en el premium lo que un canal ya tenía y siga en stock (sin avisos de agotados)."""
    tipo = CANALES.get(canal, "general")
    posts = lector.leer(canal, limite=200) if lector else leer_canal(canal)
    desde = time.time() - dias * 86400
    posts = sorted((p for p in posts if (p.get("fecha") or time.time()) >= desde), key=lambda p: p["id"])
    log(f"Repaso {canal}: {len(posts)} posts de los últimos {dias:g} días")
    callado = Callado(tg)
    global SIN_FREE
    SIN_FREE = True  # 01/12/2026: un repaso de posts viejos no se cuela en Caza Chollos
    antes = len(state["publicados"])
    for post in posts:
        try:
            procesar(post, tipo, api, callado, state, privado_, seco)
        except Exception as exc:
            log(f"  Error con {canal}/{post['id']}: {exc}")
        if not seco:
            time.sleep(3)  # sin ráfagas en el canal
    nuevos = len(state["publicados"]) - antes
    log(f"Repaso {canal} terminado: {nuevos} publicados, {callado.saltados} descartados (agotados, sin precio o sin ASIN)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutos", type=float, default=345)
    parser.add_argument("--privado", action="store_true", help="Posts a tu chat privado, no al canal")
    parser.add_argument("--seco", action="store_true", help="Solo leer y decir qué publicaría")
    parser.add_argument("--repasar", help="Canal cuyos posts ya publicados repasar (publica lo que siga en stock)")
    parser.add_argument("--dias", type=float, default=30, help="Con --repasar: posts de los últimos N días")
    args = parser.parse_args()

    from scanner import Telegram
    from amazon_api import CreatorsAPI
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Falta TELEGRAM_BOT_TOKEN", file=sys.stderr)
        return 2
    tg = Telegram(token)
    api = CreatorsAPI.from_env(TAG)
    if api is None and not args.seco:
        print("Faltan las credenciales de la Creators API", file=sys.stderr)
        return 2

    state = cargar_estado()
    lector = LectorCuenta.from_env()
    if lector is None:
        state["por_cuenta"] = []
    if args.repasar:
        return repasar(args.repasar, args.dias, api, tg, state, args.privado, args.seco, lector)
    fin = time.time() + args.minutos * 60
    log(f"Vigía en marcha {args.minutos:.0f} min sobre {', '.join(CANALES)}")
    import codigo_fresco
    fresco = codigo_fresco.Fresco(log=log)
    import disparador  # 01/12/2026: el cron horario de «Vigilar premium» no salta; lo lanza el vigía
    agotados = disparador.Disparador("vigilar-premium.yml", 60, log=log) if not (args.privado or args.seco) else None
    # 01/12/2026: y el supervisor que te avisa si algo se rompe (los dos vigías → una revisión cada ~15 min)
    supervisor = disparador.Disparador("supervisor.yml", 30, log=log) if not (args.privado or args.seco) else None
    # 07/12/2026: el cron horario de «Banners entre canales» casi no salta (1 vez en 24 h); lo lanzan los vigías
    banners = (disparador.Disparador("promo-canales.yml", 60, log=log, inputs={"modo": "programado"}, horas=(10, 23))
               if not (args.privado or args.seco) else None)
    while time.time() < fin:
        start = time.time()
        vuelta(api, tg, state, args.privado, args.seco, lector)
        if agotados:
            agotados.tick()
            supervisor.tick()
            banners.tick()
        if fresco.cambiado():
            break
        time.sleep(max(1.0, CADA - (time.time() - start)))
    log("Fin de la vigilancia, paso el relevo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
