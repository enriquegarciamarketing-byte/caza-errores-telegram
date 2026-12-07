"""Diagnóstico del OCR de la tarjeta de Kevin (07/12/2026). Uso: python tools/diagnostico_tarjeta.py canal/id [...]
Saca solo el texto que lee tesseract y en qué paso falla leer_tarjeta. No publica nada."""
import io, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import espejo_canales as ec, precios_kevin as pk
from PIL import Image

lector = ec.LectorCuenta.from_env()
for arg in sys.argv[1:]:
    canal, pid = arg.split("/")
    post = None
    if lector:  # foto a tamaño completo
        post = next((p for p in lector.leer(canal, 40) if str(p["id"]) == pid), None)
    if not post:
        post = next((p for p in (ec.leer_canal(canal) or []) if str(p["id"]) == pid), None)
    print(f"\n===== {arg}: {'web' if post and post.get('foto') else 'cuenta' if post else 'NO ENCONTRADO'}")
    if not post:
        continue
    data = post["foto_bytes"]() if post.get("foto_bytes") else pk.descargar(post["foto"]) if post.get("foto") else None
    if not data:
        print("sin foto"); continue
    im = Image.open(io.BytesIO(data)).convert("RGB")
    print("tamaño", im.size)
    if im.width < 1100:
        im = im.resize((1200, round(im.height * 1200 / im.width)), Image.LANCZOS)
    words = pk._palabras(im)
    print("PALABRAS:", " | ".join(f"{w['t']}@{w['x']},{w['y']}" for w in words))
    actual = next((w for w in words if w["t"].lower() == "actual"), None)
    ahorro = next((w for w in words if w["t"].lower().startswith("ahorr")), None)
    print("actual:", actual, "ahorro:", ahorro)
    if actual:
        print("precio actual (caja):", pk._precio_actual(im, actual))
    print("leer_tarjeta:", pk.leer_tarjeta(data))
