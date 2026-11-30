"""Borra de tu chat privado con el bot los mensajes recientes del bot cuyo texto o pie contenga alguna de las
frases de muestras/borrar.json (30/11/2026: quitar las muestras de la tarjeta manual antigua).

La API de bots no deja leer el historial, así que cada mensaje reciente se reenvía al propio chat para leer su
texto, se borra ese reenvío al momento y solo se borra el original si coincide. No toca nada que no coincida.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import privado  # noqa: E402
from scanner import Telegram  # noqa: E402


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = privado.admin_id()
    if not (token and chat):
        print("Falta TELEGRAM_BOT_TOKEN o ADMIN_CHAT_ID", file=sys.stderr)
        return 2
    spec = json.loads((ROOT / "muestras" / "borrar.json").read_text(encoding="utf-8"))
    frases = [f.lower() for f in spec.get("frases", []) if f]
    hacia_atras = int(spec.get("revisar", 80))
    tg = Telegram(token)
    sonda = tg.call("sendMessage", {"chat_id": chat, "text": "🧹 Limpiando muestras antiguas…", "disable_notification": True})
    ultimo = sonda["message_id"]
    borrados = []
    for mid in range(ultimo - 1, max(ultimo - 1 - hacia_atras, 0), -1):
        try:
            copia = tg.call("forwardMessage", {"chat_id": chat, "from_chat_id": chat, "message_id": mid,
                                                "disable_notification": True})
        except RuntimeError:
            continue  # no existe, ya borrado o no se puede reenviar
        texto = (copia.get("caption") or copia.get("text") or "").lower()
        try:
            tg.call("deleteMessage", {"chat_id": chat, "message_id": copia["message_id"]})
        except RuntimeError:
            pass
        if any(f in texto for f in frases):
            try:
                tg.call("deleteMessage", {"chat_id": chat, "message_id": mid})
                borrados.append(mid)
            except RuntimeError as exc:
                print(f"No pude borrar {mid}: {exc}")
    tg.call("deleteMessage", {"chat_id": chat, "message_id": ultimo})
    print(f"Borrados {len(borrados)} mensajes: {borrados}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
