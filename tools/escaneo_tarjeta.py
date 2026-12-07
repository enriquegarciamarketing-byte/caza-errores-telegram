"""Prueba del lector de la tarjeta de Kevin (07/12/2026, diagnóstico): foto completa (cuenta) y miniatura (web)."""
import io, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import espejo_canales as ec, precios_kevin as pk
from PIL import Image

lector = ec.LectorCuenta.from_env()
for arg in sys.argv[1:]:
    canal, pid = arg.split("/")
    cuenta = next((p for p in lector.leer(canal, 40) if str(p["id"]) == pid), None) if lector else None
    web = next((p for p in (ec.leer_canal(canal) or []) if str(p["id"]) == pid), None)
    full = pk.leer_tarjeta(cuenta["foto_bytes"]()) if cuenta and cuenta.get("foto_bytes") else "sin foto"
    mini = pk.desde_post(web) if web and web.get("foto") else "sin vista web"
    print(f"{arg}\n   completa: {full}\n   miniatura: {mini}")
    if full is None and cuenta:  # tarjeta que no se entiende: texto que ve RapidOCR, para ver su formato
        im = Image.open(io.BytesIO(cuenta["foto_bytes"]())).convert("RGB")
        for c in pk._cajas_rapid(im.resize((1170, round(im.height * 1170 / im.width)))):
            print(f"      {int(c['x'])},{int(c['y'])} h{int(c['h'])} {c['t']}")
    if cuenta:
        print("   texto:", (cuenta.get("texto") or "")[:300].replace("\n", " / "), "| enlaces:", cuenta.get("enlaces"))
