"""Vídeos cortos en bucle para Telegram (06/12/2026): se publican con sendAnimation y se ven como un GIF, pero sin
la compresión que Telegram mete a los .gif. Lo usan los banners, el resumen de la semana y el de la noche."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def back(t: float, s: float = 1.9) -> float:
    t = max(0.0, min(1.0, t)) - 1
    return t * t * ((s + 1) * t + s) + 1


def ffmpeg() -> str:
    """El ffmpeg del sistema o, si no hay (los runners de GitHub no lo traen), el de imageio-ffmpeg (pip)."""
    ruta = shutil.which("ffmpeg")
    if ruta:
        return ruta
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def mp4(cuadros, out: Path, fps: int = 25, pausa: float = 0.0) -> Path:
    """Cuadros (PIL) → MP4 H.264 sin sonido. «pausa»: segundos que se queda quieto el último cuadro."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    try:
        n = 0
        ultimo = None
        for fr in cuadros:
            ultimo = tmp / f"{n:04d}.png"
            fr.save(ultimo)
            n += 1
        for _ in range(round(pausa * fps)):
            shutil.copyfile(ultimo, tmp / f"{n:04d}.png")
            n += 1
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(tmp / "%04d.png"),
                        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(out)], check=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def enviar(token: str, chat, video: Path, caption: str, reply_markup: dict | None = None,
           ancho: int | None = None, alto: int | None = None) -> dict:
    """sendAnimation con el pie en HTML (máximo 1024 caracteres visibles) y botones opcionales."""
    boundary = "----anim" + uuid.uuid4().hex
    fields = {"chat_id": str(chat), "caption": caption, "parse_mode": "HTML"}
    if ancho and alto:
        fields.update({"width": str(ancho), "height": str(alto)})
    if reply_markup:
        fields["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
             for k, v in fields.items()]
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"animation\"; filename=\"{video.name}\"\r\n"
                 "Content-Type: video/mp4\r\n\r\n".encode("utf-8") + video.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendAnimation", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        res = json.loads(exc.read().decode("utf-8") or "{}")
    if not res.get("ok"):
        raise RuntimeError(f"Telegram sendAnimation: {res.get('description')}")
    return res["result"]
