"""Lanza las pasadas de AGOTADO desde los vigías, que corren 24/7 (01/12/2026).

El cron de GitHub no es fiable: «Vigilar premium» (cada hora) corrió 3 veces en 24 h y «Vigilar free» (cada 30 min)
una vez en 15 h, así que los chollos terminados se quedaban sin su sello. Los vigías ya están siempre en marcha:
cada N minutos piden a GitHub que lance esa pasada (workflow_dispatch). Si ya hay una en marcha, GitHub la deja en
cola (concurrency del workflow) y no se duplica. El cron de esos workflows queda de reserva.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request


class Disparador:
    def __init__(self, workflow: str, cada_min: float, log=print, inputs: dict | None = None,
                 horas: tuple[int, int] | None = None):
        self.workflow, self.cada, self.log = workflow, cada_min * 60, log
        self.inputs = inputs or {}  # p. ej. {"modo": "programado"} (sin esto GitHub usa el valor por defecto)
        self.horas = horas          # solo entre esas horas de Madrid (inicio incluido, fin excluido)
        self.proxima = time.time() + 120  # deja arrancar al vigía antes de la primera

    def tick(self) -> None:
        if time.time() < self.proxima:
            return
        if self.horas:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            h = datetime.now(ZoneInfo("Europe/Madrid")).hour
            if not (self.horas[0] <= h < self.horas[1]):
                self.proxima = time.time() + 300
                return
        self.proxima = time.time() + self.cada
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        repo = os.environ.get("GITHUB_REPOSITORY")
        if not (token and repo and os.environ.get("GITHUB_ACTIONS")):
            return
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/workflows/{self.workflow}/dispatches",
            data=json.dumps({"ref": "main", **({"inputs": self.inputs} if self.inputs else {})}).encode(), method="POST",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                     "User-Agent": "caza-chollos-vigia"})
        try:
            with urllib.request.urlopen(req, timeout=20):
                pass
            self.log(f"Lanzado {self.workflow}")
        except Exception as exc:  # nunca tumba el vigía; se reintenta en la siguiente
            self.proxima = time.time() + 300
            self.log(f"No he podido lanzar {self.workflow} ({exc})")
