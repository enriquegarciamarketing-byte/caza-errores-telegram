"""Pone la marca de ahora (30/11/2026: rojo, Caza Errores negro y rojo, águila en la pestaña) en la imagen de los
últimos posts del premium @caza_errores y del free @cazachollos_com, sin tocar el texto ni los botones.

Uso:  python tools/rebrand_posts.py muestras/rebrand.json
      {"premium": 5, "free": 10, "privado": false}

- Premium: la tarjeta se rehace entera con los datos guardados del post (foto, precios, fecha y hora del precio).
- Free: se baja la imagen publicada, se saca la foto del producto y el «Precio a las …» tal cual, y se vuelve a montar
  con la píldora y el marco nuevos (el precio y el de antes salen de la memoria del post).
- Los posts sellados (AGOTADO / TERMINADA, en blanco y negro) se dejan como están.
- Con "privado": true no se toca ningún canal: te llega a tu chat una copia de cada post con la imagen nueva.
Deja el resultado en muestras/rebrand-resultado.json (qué se ha editado y la URL de cada imagen nueva).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

import marco_canal as mc  # noqa: E402

OUT = ROOT / "output" / "rebrand"
RESULTADO = ROOT / "muestras" / "rebrand-resultado.json"


def log(msg: str) -> None:
    print(msg, flush=True)


# ------------------------------------------------------------------ imagen del free

def rehacer_free(im: Image.Image, price: float, reference: float | None) -> Image.Image | None:
    """Imagen nueva de un post del free a partir de la publicada; None si no es una tarjeta enmarcada."""
    caja = mc.caja_tarjeta(im.size)
    if not caja:
        return None
    x, y, f = caja
    lado = round(1000 * f)
    viejo = im.convert("RGB").crop((x, y, x + lado, y + lado))
    if viejo.width < 1000:
        return None
    L = viejo.width
    nuevo = mc.lienzo_con_precio(Image.new("RGBA", (1, 1), (255, 255, 255, 0)), reference, price, "las 00:00", lado=L)
    # La foto del producto (de 70 a 710 sobre 1000) y el «Precio a las … / puede cambiar» (abajo a la izquierda,
    # gris) salen tal cual de la imagen publicada; la píldora, el tachado y el % se pintan nuevos.
    nuevo.paste(viejo.crop((0, round(0.03 * L), L, round(0.725 * L))), (0, round(0.03 * L)))
    nuevo.paste(viejo.crop((0, round(0.815 * L), round(0.47 * L), L)), (0, round(0.815 * L)))
    return mc.enmarcar_canal(nuevo, "cazachollos")


def jpeg(im: Image.Image) -> bytes:
    buf = BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=95, subsampling=0, optimize=True)
    return buf.getvalue()


# ------------------------------------------------------------------ editar

def editar_texto(tg, chat, mid: int, fwd: dict, nueva: str, markup: dict | None, destino=None) -> None:
    import free_vigilar
    from premium_vigilar import call_retry
    entities, options = free_vigilar.texto_con_nueva_imagen(fwd, nueva)
    params = {"text": fwd.get("text") or "", "entities": entities, "link_preview_options": options}
    if markup:
        params["reply_markup"] = markup
    if destino is None:
        call_retry(tg, "editMessageText", {"chat_id": chat, "message_id": mid, **params})
    else:
        call_retry(tg, "sendMessage", {"chat_id": destino, **params})


def editar_foto(token: str, chat, mid: int, fwd: dict, data: bytes, markup: dict | None, destino=None) -> None:
    import free_vigilar
    caption = fwd.get("caption") or ""
    if destino is None:
        media = {"type": "photo", "media": "attach://photo", "caption": caption}
        if fwd.get("caption_entities"):
            media["caption_entities"] = fwd["caption_entities"]
        if fwd.get("show_caption_above_media"):
            media["show_caption_above_media"] = True
        fields = {"chat_id": str(chat), "message_id": str(mid), "media": json.dumps(media, ensure_ascii=False)}
        method = "editMessageMedia"
    else:
        fields = {"chat_id": str(destino), "caption": caption}
        if fwd.get("caption_entities"):
            fields["caption_entities"] = json.dumps(fwd["caption_entities"], ensure_ascii=False)
        method = "sendPhoto"
    if markup:
        fields["reply_markup"] = json.dumps(markup, ensure_ascii=False)
    free_vigilar.enviar_foto_multipart(token, method, fields, data)


def leer(tg, admin: int, chat, mid: int) -> dict | None:
    """Reenvía el post a tu chat en silencio, lo lee y borra el reenvío."""
    from premium_vigilar import call_retry
    try:
        fwd = call_retry(tg, "forwardMessage", {"chat_id": admin, "from_chat_id": chat, "message_id": mid,
                                                "disable_notification": True})
    except RuntimeError as exc:
        log(f"  {mid}: no se puede leer ({exc})")
        return None
    try:
        call_retry(tg, "deleteMessage", {"chat_id": admin, "message_id": fwd["message_id"]})
    except RuntimeError:
        pass
    return fwd


def bajar(token: str, tg, fwd: dict) -> Image.Image:
    import free_vigilar
    return free_vigilar.bajar_imagen(token, tg, fwd)


def subir(data: bytes, nombre: str) -> str:
    import free_vigilar
    return free_vigilar.subir_imagen(data, nombre)


# ------------------------------------------------------------------ premium

def premium(n: int, token: str, tg, admin: int, privado_: bool) -> list[dict]:
    import botones_premium
    import premium_manual
    from premium_vigilar import PREMIUM, preview_url
    from tarjeta_premium import crear_tarjeta, es_blanco_y_negro
    chat = PREMIUM  # el mismo que usa el vigía
    state = premium_manual.load_state()
    vigilancia = json.loads((ROOT / "state" / "premium_vigilancia.json").read_text(encoding="utf-8")).get("posts", {})
    posts = sorted((p for p in state["posts"] if p.get("message_id")), key=lambda p: p["message_id"])[-n:]
    hechos = []
    for post in reversed(posts):
        mid = int(post["message_id"])
        r = {"canal": "premium", "message_id": mid, "asin": post.get("asin")}
        hechos.append(r)
        try:
            estado = (vigilancia.get(str(mid)) or {}).get("estado")
            if post.get("agotado") or estado in ("agotado", "terminada"):
                r["resultado"] = f"sellado ({estado or 'agotado'}), no se toca"
                log(f"  premium {mid}: {r['resultado']}")
                continue
            fwd = leer(tg, admin, chat, mid)
            if fwd is None:
                r["resultado"] = "no existe"
                continue
            try:
                actual = bajar(token, tg, fwd)
                if es_blanco_y_negro(actual):
                    r["resultado"] = "sellado en el canal, no se toca"
                    log(f"  premium {mid}: {r['resultado']}")
                    continue
            except Exception as exc:  # sin imagen legible se rehace igual
                log(f"  premium {mid}: no he podido bajar la imagen actual ({exc})")
            name = re.sub(r"[^A-Za-z0-9]", "", post.get("asin") or "") or str(mid)
            reference = float(post["reference"]) if post.get("reference") else None
            card = crear_tarjeta(premium_manual.photo_for(post, name), reference, float(post["current"]), post["when"],
                                 OUT / f"premium-{mid}.jpg", ref_label=post.get("ref_label", "recomendado"))
            data = card.read_bytes()
            markup = fwd.get("reply_markup") or botones_premium.teclado(post["link"])
            destino = admin if privado_ else None
            if preview_url(fwd):
                nueva = subir(data, f"{name}-marca")
                editar_texto(tg, chat, mid, fwd, nueva, markup, destino)
                r["imagen"] = nueva
                if not privado_:
                    post["vista_previa"] = nueva
            else:
                editar_foto(token, chat, mid, fwd, data, markup, destino)
            if not privado_:
                post["rebrand"] = int(time.time())
            r["resultado"] = "copia a tu privado" if privado_ else "editado"
            log(f"  premium {mid} ({post.get('asin')}): {r['resultado']} {r.get('imagen', '(foto)')}")
            time.sleep(1.5)
        except Exception as exc:  # un post que falla no para los demás
            r["resultado"] = f"error: {exc}"
            log(f"  {r['canal']} {mid}: ERROR {exc}")

    if not privado_:
        premium_manual.save_state(state)
    return hechos


# ------------------------------------------------------------------ free

def free(n: int, token: str, tg, admin: int, privado_: bool) -> list[dict]:
    import canal_nube
    import free_vigilar
    from premium_vigilar import preview_url
    from tarjeta_premium import es_blanco_y_negro
    data_state = json.loads(canal_nube.STATE_PATH.read_text(encoding="utf-8"))
    sellados = set((json.loads((ROOT / "state" / "free_vigilancia.json").read_text(encoding="utf-8"))
                    .get("sellados") or {}).keys())
    posts = [p for p in data_state.get("posts") or []
             if str(p.get("chat")) == free_vigilar.FREE and p.get("message_id") and p.get("asin")]
    posts = sorted(posts, key=lambda p: int(p["message_id"]))[-n:]
    hechos = []
    for post in reversed(posts):
        mid = int(post["message_id"])
        r = {"canal": "free", "message_id": mid, "asin": post.get("asin")}
        hechos.append(r)
        try:
            if str(mid) in sellados or post.get("ended"):
                r["resultado"] = "sellado o terminado, no se toca"
                log(f"  free {mid}: {r['resultado']}")
                continue
            if post.get("slides"):
                r["resultado"] = "carrusel, no se toca"
                continue
            fwd = leer(tg, admin, free_vigilar.FREE, mid)
            if fwd is None or not (fwd.get("photo") or preview_url(fwd)):
                r["resultado"] = "sin imagen o no existe"
                continue
            actual = bajar(token, tg, fwd)
            if es_blanco_y_negro(actual):
                r["resultado"] = "sellado en el canal, no se toca"
                continue
            ref = float(post["reference"]) if post.get("reference") else None
            nueva_im = rehacer_free(actual, float(post["price"]), ref)
            if nueva_im is None:
                r["resultado"] = "no es una tarjeta enmarcada, no se toca"
                log(f"  free {mid}: {r['resultado']} ({actual.size})")
                continue
            OUT.mkdir(parents=True, exist_ok=True)
            mc.guardar(nueva_im, OUT / f"free-{mid}.jpg", quality=95)
            data = jpeg(nueva_im)
            markup = free_vigilar.teclado(fwd, post)
            destino = admin if privado_ else None
            if preview_url(fwd):
                nueva = subir(data, f"{post['asin']}-marca")
                editar_texto(tg, free_vigilar.FREE, mid, fwd, nueva, markup, destino)
                r["imagen"] = nueva
                if not privado_:
                    post["vista_previa"] = nueva
                    post["vista_t"] = int(time.time())  # gana al juntar memorias (canal_nube.merge_states)
            else:
                editar_foto(token, free_vigilar.FREE, mid, fwd, data, markup, destino)
            r["resultado"] = "copia a tu privado" if privado_ else "editado"
            log(f"  free {mid} ({post['asin']}): {r['resultado']} {r.get('imagen', '(foto)')}")
            time.sleep(1.5)
        except Exception as exc:  # un post que falla no para los demás
            r["resultado"] = f"error: {exc}"
            log(f"  {r['canal']} {mid}: ERROR {exc}")

    if not privado_:
        canal_nube.STATE_PATH.write_text(json.dumps(data_state, ensure_ascii=False, indent=1) + "\n",
                                         encoding="utf-8")
    return hechos


def main() -> int:
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")) if len(sys.argv) > 1 else {}
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    import privado
    admin = privado.admin_id()
    if not token or not admin:
        print("Faltan TELEGRAM_BOT_TOKEN o ADMIN_CHAT_ID", file=sys.stderr)
        return 2
    from scanner import Telegram
    tg = Telegram(token)
    privado_ = bool(spec.get("privado"))
    hechos: list[dict] = []
    if spec.get("premium"):
        log(f"Premium: últimos {spec['premium']}")
        hechos += premium(int(spec["premium"]), token, tg, admin, privado_)
    if spec.get("free"):
        log(f"Free: últimos {spec['free']}")
        hechos += free(int(spec["free"]), token, tg, admin, privado_)
    RESULTADO.parent.mkdir(parents=True, exist_ok=True)
    RESULTADO.write_text(json.dumps({"t": int(time.time()), "privado": privado_, "posts": hechos},
                                    ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
