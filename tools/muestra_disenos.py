"""Manda a tu chat privado con el bot las muestras de muestras/disenos/*.jpg (30/11/2026: marca en rojo).

Lo lanza el workflow «Muestra de diseños» cuando se suben imágenes nuevas a muestras/disenos/.
Solo va a tu privado (ADMIN_CHAT_ID), nunca a los canales.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import privado  # noqa: E402
from scanner import Telegram  # noqa: E402

PIES = {
    "1-caza-chollos": "🛒 Caza Chollos · nuevo diseño en rojo y blanco",
    "2-caza-errores": "⚡ Caza Errores · nuevo diseño en negro y rojo",
    "3-whatsapp": "📲 WhatsApp · mismo diseño que Caza Chollos",
    "4-caza-errores-agotado": "Caza Errores · así queda un error agotado",
    "5-domingo-caza_errores": "📅 Post del domingo · Caza Errores",
    "5-domingo-cazachollos": "📅 Post del domingo · Caza Chollos",
    "5-domingo-whatsapp": "📅 Post del domingo · WhatsApp",
    "6-resumen-noche-cazachollos": "🌙 Resumen de las 23:59 · top 5",
    "7-gif-x-caza_errores-ultimo-fotograma": "🎞️ GIF de X · Caza Errores (último fotograma)",
    "7-gif-x-cazachollos-ultimo-fotograma": "🎞️ GIF de X · Caza Chollos (último fotograma)",
    "8-tarjeta-manual-caza-errores": "🃏 Tarjeta manual con el logo nuevo · Caza Errores",
    "8-tarjeta-manual-caza-chollos": "🃏 Tarjeta manual con el logo nuevo · Caza Chollos",
}


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = privado.admin_id()
    if not (token and chat):
        print("Falta TELEGRAM_BOT_TOKEN o ADMIN_CHAT_ID", file=sys.stderr)
        return 2
    tg = Telegram(token)
    fotos = sorted((ROOT / "muestras" / "disenos").glob("*.jpg"))
    for foto in fotos:
        tg.send_photo(chat, foto, PIES.get(foto.stem, foto.stem), {})
        print(f"Enviada {foto.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
