"""01/12/2026: el supervisor avisa de bots parados, fallidos o que llevan demasiado sin trabajar."""
from datetime import datetime, timezone
from unittest import mock

import supervisor as sv

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def _run(conclusion, hace_min, status="completed"):
    t = datetime.fromtimestamp(NOW.timestamp() - hace_min * 60, timezone.utc).isoformat()
    return {"status": status, "conclusion": conclusion, "updated_at": t, "html_url": "https://x/1", "name": "W"}


def test_vigia_parado_y_vivo():
    check = dict(repo="r", wf="w", nombre="Vigía", vivo=True)
    with mock.patch.object(sv, "runs", return_value=[_run("success", 40)]):
        assert sv.revisar(check, NOW)[0] == "error"
    with mock.patch.object(sv, "runs", return_value=[_run(None, 1, "in_progress"), _run("failure", 3)]):
        assert sv.revisar(check, NOW)[0] == "ok"  # el relevo ya lo ha levantado


def test_fallo_y_demasiado_tiempo():
    check = dict(repo="r", wf="w", nombre="Agotados", max_h=2)
    with mock.patch.object(sv, "runs", return_value=[_run("failure", 5)]):
        assert sv.revisar(check, NOW)[0] == "error"
    with mock.patch.object(sv, "runs", return_value=[_run("success", 5 * 60)]):
        assert sv.revisar(check, NOW)[0] == "aviso"
    with mock.patch.object(sv, "runs", return_value=[_run("cancelled", 2), _run("success", 30)]):
        assert sv.revisar(check, NOW)[0] == "ok"
    with mock.patch.object(sv, "runs", return_value=None):
        assert sv.revisar(check, NOW)[0] == "sin-datos"
