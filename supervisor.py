"""Supervisor de las automatizaciones (01/12/2026, Enrique: «si algo sale mal me avisas»).

Cada ~15-30 min (lo lanzan los vigías y, de reserva, el cron) mira en GitHub cómo van los bots y, si algo falla
o lleva demasiado sin trabajar, te avisa al chat privado del bot. Cuando se arregla, te dice que ya está.
Un mismo problema no se repite hasta pasadas `reavisar_horas`. Deja el estado en state/supervisor.json
(la Oficina Azvens lo lee cuando se actualiza).

Uso:  python supervisor.py [--seco]   (--seco: dice qué avisaría, sin mandar nada)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state" / "supervisor.json"
MADRID = ZoneInfo("Europe/Madrid")
OWNER = "enriquegarciamarketing-byte"
REAVISAR_HORAS = 6

# vivo: siempre tiene que haber una ejecución en marcha (vigías con relevo).
# max_h: horas máximas sin una ejecución buena. horario: solo se exige entre esas horas de Madrid.
CHECKS = [
    dict(repo="caza-errores-telegram", wf="vigia-canales.yml", nombre="Vigía de Caza Errores", vivo=True),
    dict(repo="caza-errores-telegram", wf="vigia-free.yml", nombre="Vigía de Caza Chollos", vivo=True),
    dict(repo="caza-errores-telegram", wf="scan-generic.yml", nombre="Canal normal de Caza Chollos", max_h=1.5,
         horario=(7, 24)),
    dict(repo="caza-errores-telegram", wf="vigilar-premium.yml", nombre="Agotados de Caza Errores", max_h=2.5),
    dict(repo="caza-errores-telegram", wf="vigilar-free.yml", nombre="Agotados de Caza Chollos", max_h=2),
    dict(repo="caza-errores-telegram", wf="resumen-noche.yml", nombre="Resumen de la noche", max_h=26),
    dict(repo="caza-errores-telegram", wf="votos.yml", nombre="Votos del canal free", max_h=26),
    dict(repo="caza-errores-telegram", wf="marca-personal.yml", nombre="Posts de X", max_h=26),
    dict(repo="caza-errores-telegram", wf="domingo.yml", nombre="Post del domingo", max_h=24 * 8),
    dict(repo="caza-errores-telegram", wf="resumen-semanal.yml", nombre="Resumen de la semana", max_h=24 * 8),
    dict(repo="caza-errores-telegram", wf="promo-canales.yml", nombre="Banners entre canales", max_h=3,
         horario=(11, 22)),
    # Otros bots: si el token no llega a ese repo, se dice una vez y se sigue.
    dict(repo="az-alertas-bot", wf=None, nombre="AZ News", max_h=2),
    dict(repo="azp-bot", wf=None, nombre="AZ Pisos", max_h=2),
]
# Fallos de workflows a mano que no hace falta avisar (pruebas, diagnósticos)
SIN_AVISO = ("prueba", "diagnóstico", "diagnostico", "tmp ", "probar", "muestra")


def log(msg: str) -> None:
    print(f"[{datetime.now(MADRID):%H:%M:%S}] {msg}", flush=True)


def api(path: str) -> dict | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "caza-chollos-supervisor"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"https://api.github.com/{path}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404):
            return None
        raise


def ts(iso: str | None) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() if iso else 0.0


def runs(repo: str, wf: str | None, n: int = 30) -> list[dict] | None:
    path = (f"repos/{OWNER}/{repo}/actions/workflows/{wf}/runs?per_page={n}" if wf
            else f"repos/{OWNER}/{repo}/actions/runs?per_page={n}")
    data = api(path)
    return None if data is None else data.get("workflow_runs") or []


def en_horario(check: dict, now: datetime) -> bool:
    ini, fin = check.get("horario") or (0, 24)
    return ini <= now.astimezone(MADRID).hour < fin


def revisar(check: dict, now: datetime) -> tuple[str, str, str]:
    """(estado ok|aviso|error|sin-datos, detalle, enlace)."""
    rs = runs(check["repo"], check["wf"])
    if rs is None:
        return "sin-datos", "No llego a sus ejecuciones desde aquí", ""
    reales = [r for r in rs if r.get("conclusion") not in ("cancelled", "skipped")]
    vivos = [r for r in rs if r.get("status") in ("in_progress", "queued", "waiting", "pending")]
    hechos = [r for r in reales if r.get("status") == "completed"]
    ultimo = hechos[0] if hechos else None
    buenos = [r for r in hechos if r.get("conclusion") == "success"]
    ult_ok = ts(buenos[0]["updated_at"]) if buenos else 0.0
    horas = (now.timestamp() - ult_ok) / 3600 if ult_ok else None
    enlace = (ultimo or {}).get("html_url", "")
    if check.get("vivo"):
        fin = max([ts(r["updated_at"]) for r in rs] or [0])
        if not vivos and now.timestamp() - fin > 15 * 60:
            return "error", f"Está parado: no hay ninguna ejecución en marcha desde hace {(now.timestamp() - fin) / 60:.0f} min", enlace
    if ultimo and ultimo.get("conclusion") not in ("success",):
        if not (check.get("vivo") and vivos):  # un vigía caído que el relevo ya ha levantado no es error
            return "error", f"Su última ejecución ha fallado ({ultimo.get('conclusion')})", ultimo.get("html_url", "")
    if check.get("max_h") and en_horario(check, now) and not vivos:
        if horas is None or horas > check["max_h"]:
            cuando = f"hace {horas:.1f} h" if horas is not None else "nunca en las últimas ejecuciones"
            return "aviso", f"Lleva demasiado sin trabajar: última vez bien {cuando} (máximo {check['max_h']:g} h)", enlace
    return "ok", "Funciona con normalidad", enlace


def fallos_nuevos(desde: float) -> list[dict]:
    """Ejecuciones de cualquier workflow del repo que han fallado desde la última revisión."""
    rs = runs("caza-errores-telegram", None, 60) or []
    out = []
    for r in rs:
        if r.get("conclusion") != "failure" or ts(r.get("updated_at")) <= desde:
            continue
        nombre = r.get("name") or ""
        if any(k in nombre.lower() for k in SIN_AVISO):
            continue
        out.append({"nombre": nombre, "enlace": r.get("html_url", ""), "t": ts(r.get("updated_at"))})
    return out


def telegram(texto: str) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("ADMIN_CHAT_ID", "").strip()
    if not (token and chat):
        log("Sin TELEGRAM_BOT_TOKEN o ADMIN_CHAT_ID: no puedo avisar")
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": texto, "disable_web_page_preview": "true"}).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20):
            return True
    except Exception as exc:
        log(f"No he podido avisarte por Telegram ({exc})")
        return False


def cargar() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"problemas": {}, "ultima_revision": 0}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seco", action="store_true")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    state = cargar()
    problemas: dict = state.setdefault("problemas", {})
    desde = float(state.get("ultima_revision") or now.timestamp() - 3600)

    sistemas, avisos, arreglados = [], [], []
    for check in CHECKS:
        try:
            estado, detalle, enlace = revisar(check, now)
        except Exception as exc:
            estado, detalle, enlace = "sin-datos", f"No he podido revisarlo ({type(exc).__name__})", ""
        sistemas.append({"nombre": check["nombre"], "repo": check["repo"], "estado": estado, "detalle": detalle,
                         "enlace": enlace})
        clave = check["nombre"]
        if estado in ("error", "aviso"):
            p = problemas.get(clave)
            if not p or now.timestamp() - p.get("avisado", 0) > REAVISAR_HORAS * 3600 or p.get("detalle") != detalle:
                avisos.append(f"{'🔴' if estado == 'error' else '🟠'} {clave}: {detalle}" + (f"\n{enlace}" if enlace else ""))
                problemas[clave] = {"desde": (p or {}).get("desde", now.timestamp()), "avisado": now.timestamp(),
                                    "detalle": detalle, "estado": estado}
        elif estado == "sin-datos":
            if clave not in state.setdefault("sin_acceso", []):
                state["sin_acceso"].append(clave)
                log(f"{clave}: {detalle} (no aviso, lo dejo apuntado)")
        elif clave in problemas:
            arreglados.append(f"✅ {clave}: vuelve a funcionar")
            problemas.pop(clave)

    for f in fallos_nuevos(desde):
        if any(f["nombre"].startswith(s["nombre"]) for s in sistemas if s["estado"] == "error"):
            continue
        avisos.append(f"🔴 Ha fallado «{f['nombre']}» a las {datetime.fromtimestamp(f['t'], MADRID):%H:%M}\n{f['enlace']}")

    for s in sistemas:
        log(f"{s['estado']:9} {s['nombre']}: {s['detalle']}")
    mensaje = ""
    if avisos or arreglados:
        mensaje = "🛠️ Supervisor de tus bots\n\n" + "\n\n".join(avisos + arreglados)
        if avisos:
            mensaje += "\n\nPídeme que lo mire en el proyecto Caza Chollos y lo arreglo."
    if args.seco:
        log("[seco] avisaría:\n" + (mensaje or "(nada)"))
        return 0
    if mensaje:
        telegram(mensaje)
    state.update(ultima_revision=now.timestamp(), revisado=now.isoformat(), sistemas=sistemas)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
