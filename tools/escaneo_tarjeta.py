"""Prueba de RapidOCR sobre la tarjeta de Kevin (07/12/2026, diagnóstico). Solo imprime texto OCR y posiciones."""
import io, sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import espejo_canales as ec
import numpy as np
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

ocr = RapidOCR()
lector = ec.LectorCuenta.from_env()
for arg in sys.argv[1:]:
    canal, pid = arg.split("/")
    post = next((p for p in lector.leer(canal, 40) if str(p["id"]) == pid), None)
    im = Image.open(io.BytesIO(post["foto_bytes"]())).convert("RGB")
    t = time.time()
    res, _ = ocr(np.array(im))
    print(f"\n===== {arg} {im.size} {time.time()-t:.1f}s")
    for box, txt, conf in res or []:
        x, y = int(box[0][0]), int(box[0][1])
        if y > 520 and y < 1100:
            print(f"  {x},{y} h{int(box[2][1]-box[0][1])} [{float(conf):.2f}] {txt}")
