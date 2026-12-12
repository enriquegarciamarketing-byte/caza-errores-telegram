"""Posts que Enrique sube a mano en @caza_errores → el bot los rehace al momento con el formato del canal.

12/12/2026, Enrique: «Muchas veces paso yo links a mano, como este del canal de caza errores

    ⚡️ ERROR DE PRECIO (-77%)

    37,10 € (antes 158,24 €)

    🛒https://link.amazon/B0ihp8Gt5

quiero que el bot lo detecte al instante y edite ese mismo mensaje pero con el formato que tenemos ya. copy + imagen»

Cómo funciona (dentro del vigía de canales, espejo_canales.py, que da una vuelta cada ~20 s):
- Lee la vista pública t.me/s/caza_errores. Un post nuevo es «a mano» si lleva un enlace de Amazon y NO es del bot
  (sin «Visto en t.me/caza_errores» y sin estar en la memoria de posts del bot).
- Precios: los que escribe Enrique en su post («37,10 € (antes 158,24 €)»); si no pone ninguno, los de la API.
  Foto, título y stock salen de la API oficial de Amazon. Enlace limpio con su tag cazaerrorestg-21.
- Copy y tarjeta: los mismos del vigía (espejo_canales.hacer_copy + tarjeta_premium), con reventa estimada,
  botones «Comprar en Amazon» / Caza Chollos / 🦅 Cazado · ⛔️ Agotado y el pie «Visto en t.me/caza_errores».
  Lo que sube él a mano sale siempre: no pasa por el filtro de reventa.
- Edita ESE MISMO mensaje: texto con la imagen dentro (como Chollometro). Si su post era una foto, cambia la foto
  por la tarjeta. Si Telegram no deja editarlo, publica el bueno y borra el suyo (y te avisa si no puede).
- Queda en state/premium_manual.json para la vigilancia de AGOTADO y los botones, y te llega el tweet de X.
- Si falla algo (sin ASIN, sin foto…), deja su post como está y le avisa al privado.
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

CANAL = "caza_errores"
MADRID = ZoneInfo("Europe/Madrid")
PRECIO = r"(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?|\d+\.\d{1,2})"
PRECIO_RE = re.compile(PRECIO + r"\s*€")
REF_RE = re.compile(r"(antes|pvp|precio (?:habitual|normal|recomendado)|normal|habitual|nuevo)\W{0,6}" + PRECIO
                    + r"\s*€", re.I)
DEL_BOT = re.compile(r"Visto en (t\.me/caza_errores|@caza_errores)", re.I)


def log(msg: str) -> None:
    print(f"[{datetime.now(MADRID):%H:%M:%S}] {msg}", flush=True)


def _num(txt: str) -> float:
    txt = txt.strip()
    if "," in txt or re.fullmatch(r"\d{1,3}(?:\.\d{3})+", txt):
        txt = txt.replace(".", "").replace(",", ".")
    return float(txt)


def precios(texto: str) -> dict | None:
    """«37,10 € (antes 158,24 €)» → {"current": 37.10, "reference": 158.24}. None si no pone precio."""
    todos = [_num(m.group(1)) for m in PRECIO_RE.finditer(texto or "")]
    if not todos:
        return None
    ref_m = REF_RE.search(texto or "")
    reference = _num(ref_m.group(2)) if ref_m else None
    resto = list(todos)
    if reference is not None and reference in resto:
        resto.remove(reference)
    current = resto[0] if resto else todos[0]
    if reference is None:
        mayores = [p for p in todos if p > current]
        reference = max(mayores) if mayores else None
    if reference is not None and reference <= current:
        reference = None
    label = "nuevo" if ref_m and ref_m.group(1).lower() == "nuevo" else "recomendado"
    return {"current": current, "reference": reference, "ref_label": label}


def tipo_post(texto: str) -> str:
    low = (texto or "").lower()
    low = re.sub(r"en segunda mano ronda[^\n]*", "", low)  # la línea de reventa de nuestro copy no es segunda mano
    if re.search(r"segunda mano|reacondicionad|como nuevo|warehouse", low):
        return "warehouse"
    if re.search(r"\btallas?\b", low):
        return "ropa"
    return "general"


def es_a_mano(post: dict, ids_bot: set[int]) -> bool:
    """Post de Enrique por rehacer: con enlace de Amazon y sin nada que diga que es del bot."""
    import espejo_canales as ec
    if post["id"] in ids_bot or DEL_BOT.search(post.get("texto") or ""):
        return False
    return bool(ec.enlace_amazon(post))


def ids_del_bot(state: dict) -> set[int]:
    import premium_manual
    ids = {p.get("message_id") for p in premium_manual.load_state().get("posts", [])}
    ids |= {p.get("message_id") for p in state.get("publicados", [])}
    ids |= set(state.get("propios", {}).get("hechos", []))
    return {i for i in ids if i}


ASIN_EN_PAGINA = re.compile(r'(?:/dp/|/gp/product/|"asin"\s*:\s*"|data-asin=")([A-Z0-9]{10})')


def resolver(url: str) -> str:
    """El enlace corto (link.amazon…) → enlace de Amazon con el ASIN. Primero como siempre; si Amazon no contesta al
    bot, como un navegador y, si hace falta, buscando el ASIN en la página (12/12/2026: link.amazon no resolvía)."""
    import affiliate
    import urllib.request
    try:
        final = affiliate.resolve_redirects(url)
        if affiliate.extract_asin(final):
            return final
        log(f"  {url} → {final} (sin ASIN), pruebo como navegador")
    except Exception as exc:
        log(f"  {url}: {exc}, pruebo como navegador")
    import espejo_canales as ec
    req = urllib.request.Request(url, headers={"User-Agent": ec.UA, "Accept-Language": "es-ES,es;q=0.9",
                                               "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        final = resp.geturl() or url
        if affiliate.extract_asin(final):
            return final
        page = resp.read(2_000_000).decode("utf-8", "replace")
    m = ASIN_EN_PAGINA.search(page)
    if m:
        log(f"  {url}: ASIN {m.group(1)} sacado de la página ({final})")
        return f"https://www.amazon.es/dp/{m.group(1)}"
    log(f"  {url}: la página ({final}) no trae el ASIN")
    return final


def rehacer(post: dict, api, tg, state: dict, privado_: bool, seco: bool, tweet: bool = True) -> str:
    """Rehace un post a mano de @caza_errores. Devuelve qué ha pasado (para el log)."""
    import espejo_canales as ec
    import premium_manual
    from premium_manual import clean_link, caption_html, photo_for, OUT
    from tarjeta_premium import crear_tarjeta
    import botones_premium
    import cupones
    import filtro_reventa
    import imagen_publica
    import privado

    origen = f"https://t.me/{CANAL}/{post['id']}"
    texto = post.get("texto") or ""
    raw = ec.enlace_amazon(post)
    try:
        link = clean_link(raw, resolve=resolver)
    except ValueError as exc:
        if seco:
            log(f"  {exc}")
            return "sin ASIN"
        ec.avisar(tg, f"⚠️ Tu post {origen}: no saco el producto del enlace ({exc}). Lo dejo como está.")
        return "sin ASIN"
    asin = link.split("/dp/")[1][:10]
    tipo = tipo_post(texto)

    live = None
    if api:
        try:
            live = ec.segunda_mano(api, asin) if tipo == "warehouse" else api.get_item(asin)
        except Exception as exc:  # sin API se usan sus precios, pero hace falta la foto
            log(f"  {asin}: la API falla ({exc})")
    live = dict(live or {})
    suyos = precios(texto)
    if suyos:  # sus precios mandan (los ha mirado él)
        live["price"], live["reference"] = suyos["current"], suyos["reference"]
        live["ref_label"] = "nuevo" if tipo == "warehouse" and suyos["reference"] else suyos["ref_label"]
    elif live.get("price"):
        basis = live.get("saving_basis")
        live["reference"] = basis if basis and basis > live["price"] else None
    if not live.get("price"):
        ec.avisar(tg, f"⚠️ Tu post {origen} ({asin}): no tengo precio (ni en tu texto ni en la API). Lo dejo como está.")
        return "sin precio"
    if not live.get("image"):
        ec.avisar(tg, f"⚠️ Tu post {origen} ({asin}): la API no me da la foto, no puedo hacer la tarjeta. "
                      "Lo dejo como está.")
        return "sin foto"
    if api and live.get("in_stock") is False and not live.get("envio_tardio"):
        ec.avisar(tg, f"ℹ️ Tu post {origen} ({asin}): la API lo da sin stock ahora mismo. Lo formateo igual.")

    extra = ec.datos_post(texto)
    if re.search(r"error", texto, re.I):
        extra["etiqueta"] = "ERROR DE PRECIO"
    cupon = cupones.desde_texto(texto)
    if cupon:  # su precio ya es el final: solo la línea del cupón
        extra["cupon"] = cupones.linea(cupon)
    if live.get("envio_tardio") and not live.get("in_stock"):
        extra["envio"] = live["envio_tardio"]
    nombre = extra.get("nombre") or ec.titulo_corto(live.get("title") or "") or "Error de precio en Amazon"

    title = live.get("title") or ""
    venta = None
    if not filtro_reventa.no_revendible(nombre, title, filtro_reventa.reglas()):
        venta = ec.reventa(nombre, title, float(live["price"]), live.get("reference"))
    donde = filtro_reventa.plataforma(nombre, title, tipo) if venta else None
    copy = ec.hacer_copy(nombre, live, extra, tipo, link, venta, donde)
    if seco:
        log(f"  [seco] {origen} → lo rehacería así:\n{copy}")
        return "seco"

    when = f"{datetime.now(MADRID):%d/%m · %H:%M}"
    ref_label = live.get("ref_label") or "recomendado"
    card = crear_tarjeta(photo_for({"image": live["image"]}, asin), live.get("reference"), float(live["price"]),
                         when, OUT / f"{asin}_mano.jpg", ref_label=ref_label)
    caption = caption_html(copy, {ec.enlace_visible(link): link})

    if privado_:  # prueba: te llega cómo quedaría, sin tocar el canal
        chat = privado.admin_id()
        imagen_publica.enviar(tg, chat, card, caption, botones_premium.teclado(link), asin) \
            or tg.send_photo(chat, card, caption, {"reply_markup": botones_premium.teclado(link)})
        return "prueba en tu privado"

    chat = ec.PREMIUM
    markup = botones_premium.teclado(link, post["id"])
    message_id, vista = post["id"], ""
    como = ""
    if not post.get("foto"):  # post de texto: se edita el mismo mensaje con la imagen incrustada
        try:
            vista = imagen_publica.subir(card, f"{asin}-mano-{int(time.time())}", log) or ""
            if not vista:
                raise RuntimeError("no he podido subir la imagen")
            imagen_publica.editar(tg, chat, message_id, caption, vista, markup)
            como = "editado"
        except Exception as exc:
            log(f"  No puedo editar {origen} ({exc}); publico el bueno y borro el tuyo")
    else:  # 12/12/2026: un post con foto no se puede pasar a texto con la imagen incrustada (límite de Telegram)
        log(f"  {origen} es una foto: publico el bueno con la imagen incrustada y borro el tuyo")
    if not como:
        msg = imagen_publica.enviar(tg, chat, card, caption, botones_premium.teclado(link), asin) \
            or tg.send_photo(chat, card, caption, {"reply_markup": botones_premium.teclado(link)})
        message_id, vista = msg["message_id"], msg.get("vista_previa") or ""
        try:
            tg.call("deleteMessage", {"chat_id": chat, "message_id": post["id"]})
            como = "sustituido"
        except Exception as exc2:
            como = "publicado aparte"
            ec.avisar(tg, f"⚠️ No he podido borrar tu post {origen} ({exc2}). He publicado el bueno aparte: "
                          "bórralo tú.")

    propios = state.setdefault("propios", {})
    propios.setdefault("hechos", []).append(message_id)
    propios["hechos"] = propios["hechos"][-300:]
    ec.guardar_estado(state)
    manual = premium_manual.load_state()
    manual["posts"].append({"message_id": message_id, "asin": asin, "link": link, "image": live["image"],
                            "reference": live.get("reference"), "current": float(live["price"]), "when": when,
                            "ref_label": ref_label, "caption": caption, "t": int(time.time()),
                            "a_mano": origen, "vista_previa": vista})
    premium_manual.save_state(manual)
    ec.subir_memoria(f"Post a mano {asin} rehecho en el premium")
    if not tweet:
        return f"{como} → mensaje {message_id} ({ec.eur(float(live['price']))})"
    import aviso_x, secciones  # el tweet de X, como el resto de posts del canal
    aviso_x.avisar(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), nombre, float(live["price"]),
                   live.get("reference"), raw or link, ref_label,
                   secciones.seccion(f"{nombre} {title}", tipo), asin, when)
    return f"{como} → mensaje {message_id} ({ec.eur(float(live['price']))})"


def vuelta(api, tg, state: dict, privado_: bool, seco: bool) -> None:
    """Una pasada por @caza_errores: rehace los posts a mano nuevos."""
    import espejo_canales as ec
    try:
        posts = ec.leer_canal(CANAL)
    except Exception as exc:
        log(f"{CANAL}: no responde ({exc})")
        return
    if not posts:
        return
    propios = state.setdefault("propios", {})
    top = max(p["id"] for p in posts)
    ultimo = propios.get("ultimo")
    if ultimo is None:  # primera vez: solo apunto por dónde va
        propios["ultimo"] = top
        log(f"{CANAL}: vigilo tus posts a mano desde el {top}")
        ec.guardar_estado(state)
        return
    nuevos = sorted((p for p in posts if p["id"] > ultimo), key=lambda p: p["id"])
    if not nuevos:
        return
    bot = ids_del_bot(state)
    for post in nuevos:
        if es_a_mano(post, bot):
            log(f"{CANAL}: post a mano {post['id']}, lo rehago")
            try:
                log(f"  {rehacer(post, api, tg, state, privado_, seco)}")
            except Exception as exc:  # un post raro nunca para el vigía
                log(f"  Error con tu post {post['id']}: {exc}")
                ec.avisar(tg, f"⚠️ No he podido rehacer tu post https://t.me/{CANAL}/{post['id']} ({exc}).")
        propios["ultimo"] = max(propios.get("ultimo") or 0, post["id"])
        ec.guardar_estado(state)


def main() -> int:
    """Rehacer a mano un post tuyo que ya estaba en el canal (el vigía solo coge los nuevos).

    python manual_canal.py                 → el último post tuyo a mano (con enlace de Amazon) de los recientes
    python manual_canal.py --mensaje 1234  → ese post concreto
    --privado  te llega cómo quedaría, sin tocar el canal · --seco  solo lo dice en el log
    """
    import argparse
    import sys
    import urllib.request
    import espejo_canales as ec
    from scanner import Telegram
    from amazon_api import CreatorsAPI
    parser = argparse.ArgumentParser()
    parser.add_argument("--mensaje", type=int)
    parser.add_argument("--privado", action="store_true")
    parser.add_argument("--seco", action="store_true")
    parser.add_argument("--ver", action="store_true", help="diagnóstico: enseña el HTML del post en t.me/s")
    parser.add_argument("--forzar", action="store_true", help="rehacer aunque ya tenga el formato del canal")
    parser.add_argument("--texto", default="", help="con --forzar: tu texto original (precios, talla…)")
    args = parser.parse_args()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Falta TELEGRAM_BOT_TOKEN", file=sys.stderr)
        return 2
    url = f"https://t.me/s/{CANAL}" + (f"?before={args.mensaje + 1}" if args.mensaje else "")
    req = urllib.request.Request(url, headers={"User-Agent": ec.UA, "Accept-Language": "es-ES"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        pagina = resp.read().decode("utf-8", "replace")
    posts = [p for p in ec.parse_canal(pagina) if p["canal"].lower() == CANAL]
    if args.ver and args.mensaje:
        i = pagina.find(f'data-post="{CANAL}/{args.mensaje}"')
        j = pagina.find('data-post="', i + 20)
        print(pagina[i:j if j > 0 else i + 8000])
        return 0
    state = ec.cargar_estado()
    if args.mensaje:
        posts = [p for p in posts if p["id"] == args.mensaje]
    else:
        bot = ids_del_bot(state)
        posts = [p for p in sorted(posts, key=lambda p: -p["id"]) if es_a_mano(p, bot)][:1]
    if not posts:
        print("No encuentro ese post (o no hay ninguno tuyo a mano con enlace de Amazon entre los recientes).")
        return 1
    post = posts[0]
    if DEL_BOT.search(post.get("texto") or "") and not args.forzar:
        print(f"El post {post['id']} ya tiene el formato del canal.")
        return 0
    if args.texto:
        post["texto"] = args.texto
    log(f"Rehago el post {post['id']}:\n{post['texto']}")
    log(rehacer(post, CreatorsAPI.from_env(ec.TAG), Telegram(token), state, args.privado, args.seco,
                tweet=not args.forzar))  # al forzar (ya rehecho antes) no se repite el tweet
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
