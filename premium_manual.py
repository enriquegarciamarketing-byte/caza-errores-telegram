"""Post manual del premium @caza_errores: Enrique pasa el error, Claude prepara datos y copy, y el bot publica.

Lo lanza el workflow «Post manual premium @caza_errores» con un JSON:

  {"link": "https://link.amazon/…", "asin": "B0…", "image": "https://m.media-amazon.com/images/I/….jpg",
   "reference": 84.99, "current": 35.50, "when": "17/11 · 13:24", "copy": "💎 #Chollo · -58 %\n\n…"}

Opcionales para el tweet de X que le llega a tu privado tras publicar: "x_titulo" (p. ej. «ASPIRADORA SIN CABLE
VACTECHPRO») y "x_seccion" (p. ej. «#Hogar»); si no vienen, salen del título del copy.
Solo el tweet, sin publicar: {"solo_x": true, "link": …, "reference": …, "current": …, "x_titulo": …}.

- reference / current: precio recomendado y precio actual de la ficha de Amazon (solo datos de Amazon).
- when: fecha y hora a la que se leyó el precio (sale en la tarjeta).
- copy: el texto del post tal cual; en la línea 💸 el último precio sale tachado.

Con --privado va solo a tu chat (ADMIN_CHAT_ID); sin él, al canal (TELEGRAM_CHAT_ID).
Para marcar uno como agotado: {"agotado": <número de mensaje>} → tarjeta en blanco y negro con el sello AGOTADO.
Para corregir uno ya publicado: {"editar": <número de mensaje>, "reference": …, "current": …, "when": …, "copy": …,
  "ref_label": "nuevo"} → rehace tarjeta y texto del mismo mensaje (lo que no venga se queda como estaba).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import uuid
import urllib.request
from pathlib import Path

import imagen_publica
import privado
from scanner import Telegram, product_photo
from tarjeta_premium import crear_tarjeta

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state" / "premium_manual.json"
OUT = ROOT / "output" / "premium_manual"
TAG = "cazachollos0c-21"
PRICE = r"\d{1,3}(?:\.\d{3})*,\d{2}€"
JOIN = re.compile(r"(\d) +(€|%)")  # Enrique: el € y el % siempre pegados al número


def caption_html(copy: str, links: dict[str, str] | None = None) -> str:
    """El copy de Enrique en HTML de Telegram: título en negrita y el precio de antes tachado en la línea 💸.
    Con `links`, cada enlace se ve tal cual lo escribió y al pinchar lleva al enlace limpio con su tag."""
    lines = []
    texts = [i for i, line in enumerate(copy.strip().splitlines()) if line.strip()]
    raw = copy.strip().splitlines()
    texts = [i for i in texts if not raw[i].strip().startswith("#")]  # la línea de sección (#Moda…) no es el título
    title = texts[1] if len(texts) > 1 else -1  # la línea tras la cabecera (💎/❗️) es el título: en negrita
    for i, line in enumerate(copy.strip().splitlines()):
        line = JOIN.sub(r"\1\2", line)
        safe = html.escape(line, quote=False)
        if i == title:
            safe = f"<b>{safe.strip()}</b>"
        if line.lstrip().startswith("💸"):
            prices = list(re.finditer(PRICE, safe))
            if len(prices) >= 2:
                last = prices[-1]
                safe = f"{safe[:last.start()]}<s>{last.group(0)}</s>{safe[last.end():]}"
        # 01/12/2026: copy al estilo Caza Chollos — «💶 PRECIO: 21,99€» en negrita y «❌ (Antes: 89,99€)» tachado
        if line.lstrip().startswith(("💶", "❌")):
            m = re.search(PRICE, safe)
            if m:
                tag = "b" if line.lstrip().startswith("💶") else "s"
                safe = f"{safe[:m.start()]}<{tag}>{m.group(0)}</{tag}>{safe[m.end():]}"
        for shown, target in (links or {}).items():
            seen = html.escape(shown, quote=False)
            if seen in safe and shown != target:
                safe = safe.replace(seen, f'<a href="{html.escape(target)}">{seen}</a>')
        lines.append(safe)
    pie = pie_premium(copy)
    if pie:
        lines += ["", pie]
    return "\n".join(lines)


def pie_premium(copy: str) -> str:
    """Última línea de los posts de @caza_errores (26/11/2026, Enrique): «Visto en t.me/caza_errores #Publicidad
    #Chollo»; con #ErrorDePrecio si la cabecera es de error. Si ya está, no se repite."""
    if "Visto en " in copy:
        return ""
    cabecera = next((l for l in copy.strip().splitlines() if l.strip()), "")
    tag = "#ErrorDePrecio" if ("#ErrorDePrecio" in cabecera or "#ERROR" in cabecera) else "#Chollo"
    return f"Visto en t.me/caza_errores #Publicidad {tag}"


URL_IN_TEXT = re.compile(r"https?://[^\s<>\"']+")


def clean_link(link: str, asin: str | None = None, resolve=None) -> str:
    """Cualquier enlace de Amazon (corto o largo) → https://www.amazon.es/dp/ASIN?tag=TAG, sin subtags de nadie
    (18/11/2026: el corto de SiteStripe arrastraba el ascsubtag=ppr-es-… de Pepper). Si no es de Amazon, igual."""
    import affiliate
    link = (link or "").strip()
    if not (affiliate.is_short_link(link) or "amazon." in urllib.parse.urlparse(link).netloc.lower()):
        return link
    final = link
    if affiliate.is_short_link(link):
        try:
            final = (resolve or affiliate.resolve_redirects)(link)
        except (urllib.error.URLError, TimeoutError, ValueError):
            final = ""
    got = affiliate.extract_asin(final) or ""
    wanted = (asin or "").strip().upper()
    if wanted and got and got != wanted:
        raise ValueError(f"el enlace lleva al producto {got} y no a {wanted}")
    asin = got or wanted
    if not asin:
        raise ValueError(f"no saco el ASIN del enlace {link}")
    return f"https://www.amazon.es/dp/{asin}?tag={TAG}"


def clean_copy(copy: str, asin: str | None = None, resolve=None) -> str:
    """Los enlaces de Amazon que vayan dentro del copy salen limpios, solo con tu tag."""
    return URL_IN_TEXT.sub(lambda m: clean_link(m.group(0), asin, resolve), copy)


def copy_links(copy: str, asin: str | None = None, resolve=None) -> dict[str, str]:
    """Enlace visible del copy → enlace limpio al que lleva el clic (18/11/2026: Enrique quiere ver el corto
    link.amazon en el post, pero que al pinchar vaya a amazon.es/dp/ASIN?tag=TAG sin subtags)."""
    return {url: clean_link(url, asin, resolve) for url in dict.fromkeys(URL_IN_TEXT.findall(copy))}


def check_link(link: str) -> str | None:
    host = urllib.parse.urlparse(link).netloc.lower()
    if not host:
        return "enlace no válido"
    if host.endswith("link.amazon") or host in ("amzn.to", "amzn.eu"):
        return None  # enlace corto de Enrique: Claude comprueba el tag al abrirlo antes de lanzar esto
    if "amazon." in host and f"tag={TAG}" not in link:
        return f"el enlace de Amazon no lleva tu etiqueta {TAG}"
    return None


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"posts": []}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def edit_media(token: str, chat, message_id: int, card: Path, caption: str, markup: dict | None = None,
               post: dict | None = None) -> None:
    """Cambia la imagen (y el texto) de un post. Si el post lleva la imagen dentro del texto (30/11/2026), se sube
    la imagen nueva y se edita el texto con ella; si no, editMessageMedia como siempre."""
    if post and post.get("vista_previa"):
        nueva = imagen_publica.subir(card, f"{post.get('asin') or message_id}-{int(time.time())}")
        if not nueva:
            raise RuntimeError("no he podido subir la imagen nueva")
        imagen_publica.editar(Telegram(token), chat, message_id, caption, nueva, markup)
        post["vista_previa"] = nueva
        return
    boundary = "----premium" + uuid.uuid4().hex
    media = {"type": "photo", "media": "attach://photo", "caption": caption, "parse_mode": "HTML"}
    fields = {"chat_id": str(chat), "message_id": str(message_id), "media": json.dumps(media, ensure_ascii=False)}
    if markup:  # sin reply_markup Telegram quita los botones del post
        fields["reply_markup"] = json.dumps(markup, ensure_ascii=False)
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
             for k, v in fields.items()]
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"card.jpg\"\r\n"
                 "Content-Type: image/jpeg\r\n\r\n".encode("utf-8") + card.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/editMessageMedia", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        result = json.loads(exc.read().decode("utf-8") or "{}")
    if not result.get("ok"):
        raise RuntimeError(f"Telegram editMessageMedia: {result.get('description')}")


def photo_for(spec: dict, name: str) -> Path:
    src = OUT / f"{name}_foto.jpg"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(product_photo(spec["image"]))
    return src


def publish(spec: dict, private: bool, token: str) -> int:
    for key in ("link", "image", "current", "when", "copy"):
        if not spec.get(key):
            print(f"Falta «{key}» en los datos.", file=sys.stderr)
            return 2
    import vetados
    veto = vetados.vetado(spec.get("copy") or "", spec.get("title") or "")
    if veto:  # 25/11/2026: nada de Funko en ningún canal
        print(f"No publico: producto vetado («{veto}»).", file=sys.stderr)
        return 2
    enlace_original = spec["link"]
    try:
        spec = dict(spec, link=clean_link(spec["link"], spec.get("asin")))
        spec["asin"] = spec.get("asin") or (re.search(r"/dp/([A-Z0-9]{10})", spec["link"]) or [None, None])[1]
        links = copy_links(spec["copy"], spec.get("asin"))  # el copy no cambia: se ve el corto, se pincha el limpio
        visible = re.search(r"(?<![/\w.])amazon\.es/dp/[A-Z0-9]{10}(?![?\w])", spec["copy"])  # formato del Vigía
        if visible:
            links[visible.group(0)] = spec["link"]
    except ValueError as exc:
        # "tal_cual": Enrique pide publicar con su enlace corto sin tocar aunque no salga el ASIN.
        import affiliate
        if not (spec.get("tal_cual") and affiliate.is_short_link(spec["link"])):
            print(f"No publico: {exc}.", file=sys.stderr)
            return 2
        print(f"Aviso: {exc}; publico con el enlace corto tal cual (tal_cual).")
        links = {}
    problem = check_link(spec["link"])
    if problem:
        print(f"No publico: {problem}.", file=sys.stderr)
        return 2
    # Sin «reference» (la ficha no da precio de referencia): tarjeta sin tachado ni %, solo el precio de hoy.
    reference = float(spec["reference"]) if spec.get("reference") else None
    current = float(spec["current"])
    if not (0 < current and (reference is None or current < reference)):
        print("No publico: el precio actual tiene que ser menor que el recomendado.", file=sys.stderr)
        return 2
    chat = privado.admin_id() if private else os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not chat:
        print("Falta ADMIN_CHAT_ID" if private else "Falta TELEGRAM_CHAT_ID (canal premium)", file=sys.stderr)
        return 2
    name = re.sub(r"[^A-Za-z0-9]", "", spec.get("asin") or "") or f"p{int(time.time())}"
    card = crear_tarjeta(photo_for(spec, name), reference, current, spec["when"], OUT / f"{name}.jpg",
                        ref_label=spec.get("ref_label", "recomendado"))
    caption = caption_html(spec["copy"], links)
    import botones_premium
    tg = Telegram(token)
    # 30/11/2026 (Enrique): la imagen dentro del texto, como Chollometro; si no se puede, la foto de siempre.
    msg = imagen_publica.enviar(tg, chat, card, caption, botones_premium.teclado(spec["link"]), name) \
        or tg.send_photo(chat, card, caption, {"reply_markup": botones_premium.teclado(spec["link"])})
    where = "tu chat privado (prueba)" if private else "el canal premium"
    pct = f" · -{round((reference - current) / reference * 100)}%" if reference else " · sin precio de referencia"
    print(f"Post manual premium enviado a {where} (mensaje {msg['message_id']}){pct}")
    if not private:
        state = load_state()
        state["posts"].append({"message_id": msg["message_id"], "asin": spec.get("asin"), "link": spec["link"],
                               "image": spec["image"], "reference": reference, "current": current,
                               "when": spec["when"], "ref_label": spec.get("ref_label", "recomendado"),
                               "caption": caption, "t": int(time.time()),
                               "vista_previa": msg.get("vista_previa") or ""})
        save_state(state)
        # 29/11/2026: GIF + copy de X a tu privado para subir el tweet a mano (con tu enlace corto tal cual)
        import aviso_x
        aviso_x.avisar(token, spec.get("x_titulo") or titulo_copy(spec["copy"]), current, reference,
                       enlace_original, spec.get("ref_label", "recomendado"), spec.get("x_seccion"),
                       spec.get("asin") or "", spec["when"])
    return 0


def titulo_copy(copy: str) -> str:
    """El título del copy: la primera línea con texto tras la cabecera (💎/❗️), sin la de sección (#Moda…)."""
    lines = [l.strip() for l in copy.strip().splitlines() if l.strip() and not l.strip().startswith("#")]
    return lines[1] if len(lines) > 1 else ""


def sold_out(message_id: int, token: str) -> int:
    state = load_state()
    post = next((p for p in state["posts"] if p.get("message_id") == message_id), None)
    if not post:
        print(f"No tengo guardado el mensaje {message_id} del premium.", file=sys.stderr)
        return 2
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    name = re.sub(r"[^A-Za-z0-9]", "", post.get("asin") or "") or str(message_id)
    card = crear_tarjeta(photo_for(post, name), post.get("reference"), post["current"], post["when"],
                         OUT / f"{name}_agotado.jpg", agotado=True,
                         ref_label=post.get("ref_label", "recomendado"))
    import botones_premium
    edit_media(token, chat, message_id, card, post["caption"], botones_premium.teclado_terminado(), post)
    post["agotado"] = int(time.time())
    save_state(state)
    print(f"Mensaje {message_id} del premium marcado como AGOTADO")
    return 0


def editar(spec: dict, token: str) -> int:
    """Corrige un post ya publicado (tarjeta y texto) sin borrarlo (22/11/2026: el Lefant de segunda mano salió
    con el precio nuevo)."""
    message_id = int(spec["editar"])
    state = load_state()
    post = next((p for p in state["posts"] if p.get("message_id") == message_id), None)
    if not post:
        print(f"No tengo guardado el mensaje {message_id} del premium.", file=sys.stderr)
        return 2
    for key in ("reference", "current", "when", "image", "ref_label"):
        if key in spec:
            post[key] = spec[key]
    reference = float(post["reference"]) if post.get("reference") else None
    current = float(post["current"])
    if not (0 < current and (reference is None or current < reference)):
        print("No edito: el precio actual tiene que ser menor que el de referencia.", file=sys.stderr)
        return 2
    if spec.get("copy"):
        links = copy_links(spec["copy"], post.get("asin"))
        m = re.search(r"amazon\.es/dp/[A-Z0-9]{10}", spec["copy"])
        if m and m.group(0) not in links:
            links[m.group(0)] = post["link"]
        post["caption"] = caption_html(spec["copy"], links)
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    name = re.sub(r"[^A-Za-z0-9]", "", post.get("asin") or "") or str(message_id)
    card = crear_tarjeta(photo_for(post, name), reference, current, post["when"], OUT / f"{name}_editado.jpg",
                         ref_label=post.get("ref_label", "recomendado"))
    import botones_premium
    markup = botones_premium.teclado_terminado() if post.get("agotado") else botones_premium.teclado(post["link"])
    edit_media(token, chat, message_id, card, post["caption"], markup, post)
    post["editado"] = int(time.time())
    save_state(state)
    pct = f" · -{round((reference - current) / reference * 100)}%" if reference else ""
    print(f"Mensaje {message_id} del premium corregido{pct}")
    return 0


def consultar(asin: str) -> int:
    """Solo lee la ficha en la API oficial (precio, precio de referencia de Amazon y stock); no publica nada."""
    from amazon_api import CreatorsAPI
    api = CreatorsAPI.from_env(TAG)
    if api is None:
        print("Faltan las credenciales de la Creators API", file=sys.stderr)
        return 2
    asin = asin.strip()
    if asin.startswith("http"):  # 22/11/2026: también un enlace (corto o largo) → ASIN y tag de destino
        import affiliate
        final = affiliate.resolve_redirects(asin) if affiliate.is_short_link(asin) else asin
        print("Destino:", re.sub(r"(linkId|ref_|ascsubtag|btn_ref)=[^&]*", r"\1=…", final))
        print("Lleva tu tag:", f"tag={TAG}" in final)
        asin = affiliate.extract_asin(final) or ""
    asin = asin.upper()
    print("ASIN:", asin)
    print("API Amazon:", json.dumps(api.get_item(asin), ensure_ascii=False))
    try:
        print("API Amazon (segunda mano):", json.dumps(api.get_item(asin, condition="Used"), ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001
        print("API Amazon (segunda mano): sin datos", exc)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("datos", help="JSON del post (ver la cabecera del fichero)")
    parser.add_argument("--privado", action="store_true", help="Solo a tu chat privado, nunca al canal")
    args = parser.parse_args()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("Falta TELEGRAM_BOT_TOKEN", file=sys.stderr)
        return 2
    spec = json.loads(args.datos)
    if spec.get("consultar"):
        return consultar(str(spec["consultar"]))
    if spec.get("agotado"):
        return sold_out(int(spec["agotado"]), token)
    if spec.get("editar"):
        return editar(spec, token)
    if spec.get("solo_x"):  # solo el GIF + copy de X a tu privado (sin publicar nada en el canal)
        import aviso_x
        aviso_x.avisar(token, spec.get("x_titulo") or titulo_copy(spec.get("copy") or ""), float(spec["current"]),
                       float(spec["reference"]) if spec.get("reference") else None, spec["link"],
                       spec.get("ref_label", "recomendado"), spec.get("x_seccion"), spec.get("asin") or "",
                       spec.get("when") or "")
        return 0
    return publish(spec, args.privado, token)


if __name__ == "__main__":
    sys.exit(main())
