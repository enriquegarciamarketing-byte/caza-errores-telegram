"""Pasada de cada 30 minutos por el canal free @cazachollos_com: ¿siguen en stock los chollos publicados?

Pedido por Enrique el 30/11/2026: «en el canal free también quiero que las imágenes me pongas agotado, pero mantén el
botón de comprar por si un caso. Solo edita la imagen». Para cada post de los últimos días (los apunta canal_nube.py
en state/canal_nube.json) mira en la API oficial de Amazon si el producto sigue a la venta:
- sin stock / sin precio  → la imagen pasa a blanco y negro con el sello AGOTADO (el mismo del premium)
- cualquier otro caso     → no se toca (aunque haya subido de precio)
El texto, los enlaces y los botones (también «Comprar en Amazon») se quedan tal cual: solo cambia la imagen.

Seguridad para no marcar nada por error (igual que premium_vigilar.py):
- Antes de sellar se repite la consulta a Amazon un minuto después; solo se sella si sigue agotado.
- Si Amazon no devuelve el producto (API caída, ASIN raro) no se marca nada.
- Segunda mano / reacondicionados: se mira la oferta usada antes de sellar; si no se puede, no se sella.
- Un post ya sellado (state/free_vigilancia.json o imagen ya en blanco y negro) no se vuelve a tocar.
- Los carruseles (foto + Keepa) y los posts que canal_nube.py ya marcó como terminados no se tocan.

Uso: python free_vigilar.py [--prueba] [--ejemplo [MENSAJE]]
  --prueba        lo mira todo pero no edita nada
  --ejemplo [N]   manda a tu chat privado cómo quedaría el post N (por defecto el último) si se agotara
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

import marco_canal
import privado
from amazon_api import ApiError, CreatorsAPI
from premium_vigilar import call_retry, preview_url
from scanner import Telegram
from tarjeta_premium import es_blanco_y_negro, sellar

ROOT = Path(__file__).resolve().parent
POSTS = ROOT / "state" / "canal_nube.json"
STATE = ROOT / "state" / "free_vigilancia.json"
MADRID = ZoneInfo("Europe/Madrid")
TAG = "cazachollos0c-21"
FREE = os.environ.get("FREE_CHAT_ID", "").strip() or "@cazachollos_com"
MAX_AGE_DAYS = 7         # un chollo de hace más de una semana ya no se vigila
RECHECK_WAIT = 60
USED = re.compile(r"segunda mano|reacondicionad|renewed|warehouse", re.I)


def log(msg: str) -> None:
    print(msg, flush=True)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def free_posts() -> list[dict]:
    """Los posts del canal free que apunta canal_nube.py (manuales, del escáner y del espejo)."""
    data = load_json(POSTS, {})
    return [p for p in data.get("posts") or []
            if str(p.get("chat")) == FREE and p.get("message_id") and p.get("asin")]


# ------------------------------------------------------------------ leer y editar el post

def read_post(tg: Telegram, admin: int, message_id: int) -> dict | None:
    """Reenvía el post a tu chat en silencio, lo lee (texto, imagen, botones) y borra el reenvío."""
    try:
        fwd = call_retry(tg, "forwardMessage", {"chat_id": admin, "from_chat_id": FREE, "message_id": message_id,
                                                "disable_notification": True})
    except RuntimeError as exc:
        text = str(exc).lower()
        if "not found" in text or "can't be forwarded" in text or "message to forward" in text:
            return None
        raise
    try:
        call_retry(tg, "deleteMessage", {"chat_id": admin, "message_id": fwd["message_id"]})
    except RuntimeError as exc:
        log(f"  (no he podido borrar el reenvío {fwd['message_id']}: {exc})")
    return fwd


def teclado(fwd: dict, post: dict) -> dict | None:
    """Los botones del post tal cual (Comprar en Amazon, WhatsApp, votos). Si el reenvío no los trae, se rehacen
    como los pone canal_nube.py, con los votos que lleve."""
    markup = fwd.get("reply_markup")
    if markup and markup.get("inline_keyboard"):
        return markup
    import canal_nube
    rules = canal_nube.rules_from(load_json(ROOT / "config.json", {}))
    return canal_nube.buttons(post["url"], rules.get("button_style", "success"), canal_nube.whatsapp_button(rules),
                              canal_nube.vote_counts(post))


def bajar_imagen(token: str, tg: Telegram, fwd: dict) -> Image.Image:
    preview = preview_url(fwd)
    if preview:
        url = preview
    else:
        big = max(fwd["photo"], key=lambda p: p.get("width", 0) * p.get("height", 0))
        url = f"https://api.telegram.org/file/bot{token}/" + tg.call("getFile", {"file_id": big["file_id"]})["file_path"]
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "caza-chollos-bot"}),
                                timeout=60) as resp:
        im = Image.open(BytesIO(resp.read()))
        im.load()
    return im


def imagen_sellada(token: str, tg: Telegram, fwd: dict) -> bytes | None:
    """La imagen del post en blanco y negro con el sello AGOTADO; None si ya lo estaba."""
    im = bajar_imagen(token, tg, fwd)
    # Solo las tarjetas enmarcadas tienen la píldora de color con la que se ve si ya está sellada.
    if marco_canal.caja_tarjeta(im.size) and es_blanco_y_negro(im):
        return None
    buf = BytesIO()
    sellar(im.convert("RGB"), "agotado").save(buf, "JPEG", quality=95, subsampling=0)
    return buf.getvalue()


def subir_imagen(jpeg: bytes, nombre: str) -> str:
    import imagen_publica
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp.write(jpeg)
    url = imagen_publica.subir(Path(tmp.name), nombre)
    if not url:
        raise RuntimeError("no he podido subir la imagen sellada")
    return url


def texto_con_nueva_imagen(fwd: dict, nueva: str) -> tuple[list[dict], dict]:
    """Entidades del texto con el enlace invisible de la imagen apuntando a la nueva, y la vista previa."""
    import imagen_publica
    old = preview_url(fwd)
    entities = []
    for ent in fwd.get("entities") or []:
        ent = dict(ent)
        if ent.get("type") == "text_link" and ent.get("url") == old:
            ent["url"] = nueva
        entities.append(ent)
    options = imagen_publica.preview_options(nueva)
    if "show_above_text" in (fwd.get("link_preview_options") or {}):
        options["show_above_text"] = fwd["link_preview_options"]["show_above_text"]
    return entities, options


def enviar_foto_multipart(token: str, method: str, fields: dict, jpeg: bytes) -> dict:
    boundary = "----free" + uuid.uuid4().hex
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
             for k, v in fields.items()]
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"agotado.jpg\"\r\n"
                 "Content-Type: image/jpeg\r\n\r\n".encode("utf-8") + jpeg + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        result = json.loads(exc.read().decode("utf-8") or "{}")
    if not result.get("ok"):
        raise RuntimeError(f"Telegram {method}: {result.get('description')}")
    return result["result"]


def sellar_post(token: str, tg: Telegram, admin: int, post: dict, destino: str | int | None = None) -> str:
    """Sella la imagen del post. destino=None edita el post del canal; con un chat, manda ahí una copia (ejemplo).
    Devuelve «sellado», «ya estaba» o lanza RuntimeError."""
    mid = int(post["message_id"])
    fwd = read_post(tg, admin, mid)
    if fwd is None or not (fwd.get("photo") or preview_url(fwd)):
        raise RuntimeError("el post ya no existe o no tiene imagen")
    jpeg = imagen_sellada(token, tg, fwd)
    if jpeg is None:
        return "ya estaba"
    markup = teclado(fwd, post)
    log(f"    botones: {'del post' if fwd.get('reply_markup') else 'rehechos'} · "
        f"{[[b.get('text') for b in row] for row in (markup or {}).get('inline_keyboard') or []]}")

    if preview_url(fwd):  # post con la imagen dentro del texto (como Chollometro)
        nueva = subir_imagen(jpeg, f"{post['asin']}-agotado")
        entities, options = texto_con_nueva_imagen(fwd, nueva)
        params = {"text": fwd.get("text") or "", "entities": entities, "link_preview_options": options}
        if markup:
            params["reply_markup"] = markup
        if destino is None:
            call_retry(tg, "editMessageText", {"chat_id": FREE, "message_id": mid, **params})
        else:
            call_retry(tg, "sendMessage", {"chat_id": destino, **params})
        return "sellado"

    caption = fwd.get("caption") or ""
    if destino is None:
        media = {"type": "photo", "media": "attach://photo", "caption": caption}
        if fwd.get("caption_entities"):
            media["caption_entities"] = fwd["caption_entities"]
        if fwd.get("show_caption_above_media"):
            media["show_caption_above_media"] = True
        fields = {"chat_id": FREE, "message_id": str(mid), "media": json.dumps(media, ensure_ascii=False)}
        if markup:
            fields["reply_markup"] = json.dumps(markup, ensure_ascii=False)
        enviar_foto_multipart(token, "editMessageMedia", fields, jpeg)
    else:
        fields = {"chat_id": str(destino), "caption": caption}
        if fwd.get("caption_entities"):
            fields["caption_entities"] = json.dumps(fwd["caption_entities"], ensure_ascii=False)
        if fwd.get("show_caption_above_media"):
            fields["show_caption_above_media"] = "true"
        if markup:
            fields["reply_markup"] = json.dumps(markup, ensure_ascii=False)
        enviar_foto_multipart(token, "sendPhoto", fields, jpeg)
    return "sellado"


# ------------------------------------------------------------------ comprobar en Amazon

def agotado(live: dict | None) -> bool | None:
    """True si Amazon lo da sin precio o sin stock; False si se puede comprar; None si no se sabe."""
    if live is None:
        return None
    avail = str(live.get("availability") or "").upper()
    return live.get("price") is None or any(k in avail for k in ("OUT_OF_STOCK", "UNAVAILABLE", "DISCONTINUED"))


def check(api: CreatorsAPI, posts: dict[str, dict]) -> dict[str, tuple[bool | None, dict | None]]:
    live = api.get_items([p["asin"] for p in posts.values()])
    out = {}
    for mid, p in posts.items():
        item = live.get(p["asin"].upper())
        result = agotado(item)
        if result and USED.search(f"{p.get('title') or ''} {p.get('caption') or ''}"):
            try:  # reacondicionado / segunda mano: la oferta normal puede ser la nueva; se mira la usada
                item = api.get_item(p["asin"], condition="Used")
                result = agotado(item)
            except Exception as exc:
                log(f"  {p['asin']}: no compruebo la oferta de segunda mano ({exc}), no lo sello")
                item, result = None, None
        out[mid] = (result, item)
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prueba", action="store_true", help="Lo mira todo pero no edita nada")
    parser.add_argument("--ejemplo", nargs="?", const="ultimo", default=None,
                        help="Manda a tu chat cómo quedaría el post N (por defecto el último) si se agotara")
    args = parser.parse_args()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    admin = privado.admin_id()
    if not token or not admin:
        log("Falta TELEGRAM_BOT_TOKEN o ADMIN_CHAT_ID")
        return 2
    tg = Telegram(token)
    posts = free_posts()

    if args.ejemplo:
        cand = [p for p in posts if not p.get("slides")]
        if args.ejemplo != "ultimo":
            cand = [p for p in cand if str(p["message_id"]) == str(args.ejemplo)]
        if not cand:
            log(f"No encuentro el post {args.ejemplo} del canal free")
            return 1
        post = max(cand, key=lambda p: int(p["message_id"]))
        call_retry(tg, "sendMessage", {"chat_id": admin, "disable_notification": True, "text":
                   f"🧪 Ejemplo · así quedaría el post {post['message_id']} de @cazachollos_com si se agota "
                   f"(solo cambia la imagen; texto y botones, también Comprar, se quedan igual):"})
        result = sellar_post(token, tg, admin, post, destino=admin)
        log(f"Ejemplo del post {post['message_id']} ({post.get('title', '')[:60]}) enviado a tu privado: {result}")
        return 0

    api = CreatorsAPI.from_env(TAG)
    if api is None:
        log("Falta la API de Amazon (AMAZON_CREATORS_ID / AMAZON_CREATORS_SECRET)")
        return 2
    state = load_json(STATE, {"sellados": {}})
    now = time.time()
    alive = {str(p["message_id"]): p for p in posts
             if now - (p.get("t") or 0) < MAX_AGE_DAYS * 86400 and not p.get("ended") and not p.get("slides")
             and str(p["message_id"]) not in state["sellados"]}
    log(f"Compruebo {len(alive)} posts del canal free en Amazon")
    if not alive:
        return 0
    try:
        first = check(api, alive)
    except ApiError as exc:
        log(f"La API de Amazon no responde ({exc}); lo vuelvo a intentar en la próxima pasada")
        return 0
    suspects = {mid: alive[mid] for mid, (v, _) in first.items() if v}
    for mid, (v, live) in first.items():
        if not v:
            p = alive[mid]
            log(f"  {mid} {p.get('title', '')[:50]}: {'sin datos de Amazon' if v is None else 'en stock'}"
                f" ({live.get('price') if live else '-'}€, {live.get('availability') if live else '-'})")
    if not suspects:
        return 0

    log(f"{len(suspects)} parecen agotados; lo confirmo dentro de {RECHECK_WAIT}s")
    time.sleep(RECHECK_WAIT)
    try:
        second = check(api, suspects)
    except ApiError as exc:
        log(f"La API de Amazon no responde en la confirmación ({exc}); no marco nada")
        return 0
    stamped = []
    hora = datetime.now(timezone.utc).astimezone(MADRID).strftime("%H:%M")
    for mid, p in suspects.items():
        v, live = second.get(mid, (None, None))
        title = (p.get("title") or "")[:60]
        if not v:
            log(f"  {mid} {title}: en la segunda consulta sigue a la venta, no lo marco")
            continue
        log(f"  {mid} {title}: AGOTADO (disponibilidad {live.get('availability') if live else '-'})")
        if args.prueba:
            continue
        try:
            result = sellar_post(token, tg, admin, p)
        except RuntimeError as exc:
            log(f"    No he podido editar el post {mid}: {exc}")
            continue
        state["sellados"][mid] = {"asin": p["asin"], "t": int(time.time()), "titulo": title}
        if result == "sellado":
            stamped.append(f"🚫 AGOTADO · {title} ({hora})")
        else:
            log("    ya estaba en blanco y negro, no lo toco")
    save_state(state)
    if stamped:
        try:
            tg.call("sendMessage", {"chat_id": admin, "disable_notification": True,
                                    "text": "Caza Chollos free · pasada de cada 30 min\n\n" + "\n".join(stamped)})
        except RuntimeError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
