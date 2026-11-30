"""Imágenes del canal en una URL pública, para meterlas DENTRO del texto como hace Chollometro (30/11/2026).

Chollometro publica un mensaje de texto con la imagen del chollo como vista previa grande debajo del texto, dentro
del mismo bocadillo. Telegram solo hace eso con una URL pública, así que la imagen (la foto con el marco y el precio)
se sube a la rama «imagenes» de este repo (público) con la API de GitHub y se usa su enlace raw.githubusercontent.com.

Solo funciona en GitHub Actions (necesita GITHUB_TOKEN con contents: write y GITHUB_REPOSITORY). Sin eso, o si algo
falla, devuelve None y el post sale como foto con el texto encima (lo de siempre).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

RAMA = "imagenes"
API = "https://api.github.com"


def _req(method: str, url: str, token: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "caza-chollos-bot"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw) if raw else {}


def _asegurar_rama(repo: str, token: str) -> None:
    try:
        _req("GET", f"{API}/repos/{repo}/git/ref/heads/{RAMA}", token)
        return
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
    # Rama nueva y vacía (sin el código): un commit con solo un README.
    blob = _req("POST", f"{API}/repos/{repo}/git/blobs", token,
                {"content": "Imágenes de los posts del canal (las genera el bot).\n", "encoding": "utf-8"})
    tree = _req("POST", f"{API}/repos/{repo}/git/trees", token,
                {"tree": [{"path": "README.md", "mode": "100644", "type": "blob", "sha": blob["sha"]}]})
    commit = _req("POST", f"{API}/repos/{repo}/git/commits", token,
                  {"message": "Rama de imágenes del canal", "tree": tree["sha"], "parents": []})
    try:
        _req("POST", f"{API}/repos/{repo}/git/refs", token, {"ref": f"refs/heads/{RAMA}", "sha": commit["sha"]})
    except urllib.error.HTTPError as exc:
        if exc.code != 422:  # 422: otra ejecución la ha creado a la vez
            raise


def _accesible(url: str, intentos: int = 8) -> bool:
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "caza-chollos-bot"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(1 + i)
    return False


def subir(path: Path, nombre: str = "", log=print) -> str | None:
    """Sube la imagen y devuelve su URL pública, o None si no se puede (el post sale como foto normal)."""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not (token and repo and path and Path(path).is_file()):
        return None
    datos = Path(path).read_bytes()
    huella = hashlib.sha1(datos).hexdigest()[:10]
    ext = Path(path).suffix.lower() or ".jpg"
    ruta = f"img/{datetime.now():%Y%m}/{(nombre or Path(path).stem)[:40]}-{huella}{ext}"
    try:
        _asegurar_rama(repo, token)
        try:
            _req("PUT", f"{API}/repos/{repo}/contents/{ruta}", token,
                 {"message": f"Imagen {ruta} [skip ci]", "branch": RAMA,
                  "content": base64.b64encode(datos).decode("ascii")})
        except urllib.error.HTTPError as exc:
            if exc.code != 422:  # 422: ya existe (misma imagen): vale la misma URL
                raise
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
        log(f"  Imagen pública: no he podido subirla ({exc}); sale como foto normal")
        return None
    url = f"https://raw.githubusercontent.com/{repo}/{RAMA}/{ruta}"
    if not _accesible(url):
        log("  Imagen pública: subida pero aún no responde; sale como foto normal")
        return None
    return url


# ------------------------------------------------------------------ enviar y editar posts con la imagen dentro

def texto_con_imagen(caption: str, img_url: str) -> str:
    """El texto del post con la imagen en un enlace invisible al principio (Telegram la enseña como vista previa)."""
    import html
    return f'<a href="{html.escape(img_url, quote=True)}">​</a>' + caption


def preview_options(img_url: str) -> dict:
    return {"url": img_url, "prefer_large_media": True, "show_above_text": False}


def enviar(tg, chat, image: Path, caption: str, reply_markup: dict | None = None, nombre: str = "",
           log=print) -> dict | None:
    """Manda el post con la imagen dentro del texto. None si no se puede (el que llama manda la foto de siempre)."""
    img_url = subir(Path(image), nombre, log) if image else None
    if not img_url:
        return None
    params = {"chat_id": chat, "text": texto_con_imagen(caption, img_url), "parse_mode": "HTML",
              "link_preview_options": preview_options(img_url)}
    if reply_markup:
        params["reply_markup"] = reply_markup
    try:
        message = tg.call("sendMessage", params)
    except RuntimeError as exc:
        log(f"  No ha salido el post con la imagen dentro ({exc}); mando la foto")
        return None
    message["vista_previa"] = img_url
    return message


def editar(tg, chat, message_id: int, caption: str, img_url: str, reply_markup: dict | None = None) -> None:
    """Cambia texto, imagen (img_url) y botones de un post con la imagen dentro."""
    params = {"chat_id": chat, "message_id": message_id, "text": texto_con_imagen(caption, img_url),
              "parse_mode": "HTML", "link_preview_options": preview_options(img_url)}
    if reply_markup:
        params["reply_markup"] = reply_markup
    tg.call("editMessageText", params)
