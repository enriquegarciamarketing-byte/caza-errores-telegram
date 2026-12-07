"""Escaneo por zonas de la tarjeta de Kevin (07/12/2026, diagnóstico). Solo imprime texto OCR y colores medios."""
import io, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import espejo_canales as ec
import numpy as np, pytesseract
from PIL import Image

lector = ec.LectorCuenta.from_env()
CFG = "--psm 7 -c tessedit_char_whitelist=0123456789,.€%-"
for arg in sys.argv[1:]:
    canal, pid = arg.split("/")
    post = next((p for p in lector.leer(canal, 40) if str(p["id"]) == pid), None)
    im = Image.open(io.BytesIO(post["foto_bytes"]())).convert("RGB")
    a = np.array(im).astype(int)
    print(f"\n===== {arg} {im.size}")
    for name, (x0, x1) in {"izq": (60, 570), "der": (580, 1120), "badge": (480, 700)}.items():
        for y0 in range(560, 1060, 40):
            box = a[y0:y0 + 90, x0:x1]
            col = tuple(int(v) for v in box.reshape(-1, 3).mean(0))
            outs = []
            for tag, mask in (("osc", box.max(2) < 110), ("cla", box.min(2) > 200),
                              ("col", (box.max(2) - box.min(2)) > 90)):
                if mask.mean() < 0.01 or mask.mean() > 0.9:
                    continue
                img = Image.fromarray(np.where(mask, 0, 255).astype("uint8")).resize(((x1 - x0) * 2, 180))
                t = pytesseract.image_to_string(img, config=CFG).strip()
                if any(c.isdigit() for c in t):
                    outs.append(f"{tag}:{t}")
            if outs:
                print(f"{name} y{y0}: color{col} " + "  ".join(outs))
