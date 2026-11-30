"""Los vigías corren horas con el código con el que arrancaron (30/11/2026: el error de Caza Errores salió con el
marco viejo porque el vigía llevaba horas en marcha cuando se subió la marca roja). Cada pocos minutos se mira en
GitHub si ha cambiado código desde el commit con el que arrancó; si sí, el vigía termina la vuelta y pasa el relevo,
y la siguiente ejecución arranca con el código nuevo. Los cambios de memoria (state/, muestras/, output/) no cuentan."""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NO_CUENTA = ("state/", "muestras/", "output/", "docs/", ".github/")


def es_codigo(path: str) -> bool:
    return not path.startswith(NO_CUENTA) and (path.endswith((".py", ".json", ".ttf", ".otf", ".png", ".jpg"))
                                                or path.startswith("assets/"))


class Fresco:
    def __init__(self, cada: float = 300, log=print):
        self.cada, self.log, self.proxima = cada, log, time.time() + cada
        self.repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
        self.token = os.environ.get("GITHUB_TOKEN", "").strip()
        try:
            self.sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                                      timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            self.sha = ""

    def cambiado(self) -> bool:
        """True si en main hay código distinto del de esta ejecución (se mira como mucho cada `cada` segundos)."""
        if not (self.repo and self.sha and os.environ.get("GITHUB_ACTIONS")) or time.time() < self.proxima:
            return False
        self.proxima = time.time() + self.cada
        req = urllib.request.Request(f"https://api.github.com/repos/{self.repo}/compare/{self.sha}...main",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "caza-chollos",
                                              **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # sin respuesta se sigue como estaba
            self.log(f"(No he podido mirar si hay código nuevo: {exc})")
            return False
        cambios = [f.get("filename", "") for f in data.get("files") or [] if es_codigo(f.get("filename", ""))]
        if cambios:
            self.log(f"Código nuevo en GitHub ({', '.join(cambios[:5])}): paso el relevo para arrancar con él")
        return bool(cambios)
