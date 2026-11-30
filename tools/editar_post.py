"""Rehace el texto de un post manual ya publicado en el canal free (@cazachollos_com) con datos nuevos.

Uso: python tools/editar_post.py '{"mensaje": 827, "datos": {<mismo JSON que publicar-manual>}}' [--dry-run]

Sirve para corregir precio, referencia, líneas o título sin borrar el post: el texto se monta igual que en
publicar-manual (cabecera, PRECIO / Antes / Te ahorras, hora, 🛒 y hashtags) y las fotos se quedan como estaban.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import canal_nube  # noqa: E402
import scanner  # noqa: E402

CHANNEL = "@cazachollos_com"


def main() -> int:
    spec = json.loads(sys.argv[1])
    dry = "--dry-run" in sys.argv
    mid = int(spec["mensaje"])
    cfg = canal_nube.load_json(canal_nube.CONFIG_PATH, {})
    rules = canal_nube.rules_from(cfg)
    state = canal_nube.load_json(canal_nube.STATE_PATH, {"posts": []})
    post = next((p for p in state.get("posts") or [] if int(p.get("message_id") or 0) == mid), None)
    if not post:
        print(f"Mensaje {mid}: no está en la memoria del canal, no lo toco.")
        return 2
    try:
        deal = canal_nube.manual_deal(spec["datos"], rules)
    except (ValueError, KeyError, TypeError) as exc:
        print(f"Edición: datos no válidos ({exc}).")
        return 2
    if deal["asin"] != post.get("asin"):
        print(f"Mensaje {mid}: es de {post.get('asin')}, no de {deal['asin']}. No lo toco.")
        return 2
    url = post.get("url") or f"https://www.amazon.es/dp/{deal['asin']}?tag={rules['tag']}"
    caption = canal_nube.build_caption(deal, url, rules)
    if dry:
        print("[prueba, no se edita]\n" + caption)
        return 0
    tg = scanner.Telegram(os.environ["TELEGRAM_BOT_TOKEN"])
    markup = canal_nube.buttons(url, rules.get("button_style", "success"), canal_nube.whatsapp_button(rules),
                                canal_nube.vote_counts(post))
    chat = post.get("chat") or CHANNEL
    try:
        if post.get("slides"):
            keys = [f"s{n}" for n in range(len(post["slides"]))]
            slides = "".join(f'<img src="tg://photo?id={k}"/>' for k in keys)
            tg.call("editMessageText", {"chat_id": chat, "message_id": mid, "rich_message": {
                "html": f"<tg-slideshow>{slides}</tg-slideshow>" + canal_nube.caption_to_rich_html(caption),
                "media": [{"id": k, "media": {"type": "photo", "media": f}}
                          for k, f in zip(keys, post["slides"])]}, "reply_markup": markup})
        else:
            tg.call("editMessageCaption", {"chat_id": chat, "message_id": mid, "caption": caption[:1024],
                                           "parse_mode": "HTML", "reply_markup": markup})
    except RuntimeError as exc:
        print(f"Mensaje {mid}: no he podido editarlo ({exc}).")
        return 1
    post.update({"caption": caption, "price": deal["price"], "reference": deal["reference"],
                 "title": deal["title"][:140]})
    canal_nube.save_state(state)
    print(f"Post manual editado en {chat} (mensaje {mid}): {canal_nube.euro(deal['price'])} · -{round(deal['discount'])} %")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
