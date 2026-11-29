"""Post libre (imagen + texto + botones) en @cazachollos_com o en tu privado (29/11/2026: recopilaciones
tipo «Black Friday relojes de hombre por presupuesto» que no son un solo producto).

Lo lanza el workflow «Post libre» con un JSON:

  {"destino": "free" | "privado", "imagen": "images/manual/bf_relojes.jpg", "texto": "…",
   "botones": [[{"text": "⌚ Menos de 50€", "url": "https://www.amazon.es/s?…&tag=cazachollos0c-21"}], …],
   "whatsapp": true, "como_archivo": false}

- texto: texto plano (se escapa); los enlaces se ven tal cual y Telegram los hace clicables.
- whatsapp: añade debajo el botón «📲 Únete a WhatsApp» del free (config amazon_channel.whatsapp_button).
- como_archivo: la imagen va como archivo, sin recomprimir (para subirla luego a X).
Antes de mandar nada comprueba que TODOS los enlaces de Amazon llevan solo tu tag, sin subtags ni rastreos.
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

import privado
from scanner import Telegram

ROOT = Path(__file__).resolve().parent
TAG = "cazachollos0c-21"
CANALES = {"free": "@cazachollos_com"}
PERMITIDOS = {"k", "i", "rh", "tag", "th", "psc", "s", "node", "bbn", "rnid", "fs", "keywords"}
URL = re.compile(r"https?://[^\s<>\"']+")


def problema_enlace(url: str) -> str | None:
    """None si el enlace de Amazon es solo tuyo; si no, qué le pasa."""
    partes = urllib.parse.urlsplit(url)
    host = partes.netloc.lower()
    if host.endswith("link.amazon") or host in ("amzn.to", "amzn.eu"):
        return f"enlace corto sin comprobar: {url} (pasa el largo)"
    if "amazon." not in host:
        return None
    q = urllib.parse.parse_qs(partes.query)
    if q.get("tag") != [TAG]:
        return f"no lleva solo tu tag {TAG}: {url}"
    ajenos = sorted(k for k in q if k not in PERMITIDOS)
    if ajenos:
        return f"lleva parámetros de rastreo ({', '.join(ajenos)}): {url}"
    return None


def enlaces(spec: dict) -> list[str]:
    urls = URL.findall(spec.get("texto") or "")
    for fila in spec.get("botones") or []:
        urls += [b.get("url", "") for b in fila]
    return urls


def teclado(spec: dict) -> dict | None:
    filas = [[{"text": b["text"], "url": b["url"]} for b in fila] for fila in spec.get("botones") or []]
    if spec.get("whatsapp"):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        wa = (cfg.get("amazon_channel") or {}).get("whatsapp_button") or {}
        if wa.get("text") and str(wa.get("url", "")).startswith("https://"):
            filas.append([{"text": wa["text"], "url": wa["url"]}])
    return {"inline_keyboard": filas} if filas else None


def main() -> int:
    spec = json.loads(sys.argv[1])
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    destino = spec.get("destino", "privado")
    chat = {"free": CANALES["free"], "privado": privado.admin_id()}.get(destino)
    if not (token and chat):
        print(f"Falta el token o el chat de «{destino}»", file=sys.stderr)
        return 2
    fallos = [p for p in (problema_enlace(u) for u in enlaces(spec)) if p]
    if fallos:
        print("No publico:\n- " + "\n- ".join(fallos), file=sys.stderr)
        return 2
    texto = spec.get("texto") or ""
    if len(texto) > 1024:
        print(f"No publico: el texto tiene {len(texto)} caracteres y el pie de foto admite 1024", file=sys.stderr)
        return 2
    imagen = ROOT / spec["imagen"]
    tg = Telegram(token)
    extra = {}
    kb = teclado(spec)
    if kb:
        extra["reply_markup"] = kb
    if spec.get("como_archivo"):
        from aviso_x import enviar
        res = enviar(token, chat, imagen, texto)
    else:
        res = tg.send_photo(chat, imagen, html.escape(texto, quote=False), extra)
    print(f"Post libre enviado a {destino} (mensaje {res['message_id']}) · {len(enlaces(spec))} enlaces, todos con tu tag")
    return 0


if __name__ == "__main__":
    sys.exit(main())
