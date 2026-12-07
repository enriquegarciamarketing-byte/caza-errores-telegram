"""Publicar en X (@Huntzenn) a través de Buffer, sin el PC encendido (07/12/2026, Enrique).

Cada vez que sale algo en Caza Errores, el bot ya monta el copy de X y el GIF de la etiqueta de precio (aviso_x.py).
Antes te los mandaba al privado para subir el tweet a mano; ahora, si está el secreto BUFFER_API_KEY, los publica
él en tu X a través del plan gratis de Buffer (la API de X cuesta ~0,20 $ por post con enlace; Buffer no).

Copy en X: el de siempre + «Visto en t.me/caza_errores #Ad #Afiliado» al final (lo pidió así el 07/12/2026).

API de Buffer (developers.buffer.com): GraphQL en https://api.buffer.com con «Authorization: Bearer <clave>».
- El GIF se sube primero a uploads.buffer.com (tus en una sola petición) y se adjunta con su id.
- Test A/B: con "gif": "alternar" en config.json va un tweet con GIF y el siguiente sin él (ver usar_gif).
- createPost con mode shareNow y schedulingType automatic: sale al momento, no se queda en la cola.
- Límites del plan gratis: 600 peticiones al día y 1.000 al mes por canal. Cada post gasta 2 (tope del día +
  createPost; la subida del GIF cuenta aparte), así que unos 15-20 errores al día caben de sobra.

Nunca lanza error hacia fuera: si Buffer falla, el post del canal ya salió y tú recibes el GIF y el copy en el
privado como antes (aviso_x.avisar se encarga).
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API = "https://api.buffer.com"
UPLOADS = "https://uploads.buffer.com/uploads"

CIERRE = {
    "caza_errores": "Visto en t.me/caza_errores #Ad #Afiliado",
    "cazachollos": "Visto en t.me/cazachollos_com #Ad #Afiliado",
}


def config() -> dict:
    try:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8")).get("buffer_x") or {}
    except (OSError, ValueError):
        cfg = {}
    return {"activo": True, "canales": ["caza_errores"], "gif": True, "max_dia": 20,
            "organization_id": "", "channel_id": "", **cfg}


def clave() -> str:
    return os.environ.get("BUFFER_API_KEY", "").strip()


def activo(canal: str = "caza_errores") -> bool:
    cfg = config()
    return bool(clave()) and bool(cfg["activo"]) and canal in cfg["canales"]


def texto_x(copy: str, canal: str = "caza_errores") -> str:
    """Copy de X + la línea de cierre con el canal y #Ad #Afiliado."""
    return f"{copy.rstrip()}\n\n{CIERRE.get(canal, CIERRE['caza_errores'])}"


def _post(url: str, data: bytes, headers: dict, timeout: int = 60) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Authorization": f"Bearer {clave()}", "User-Agent": "caza-chollos-bot",
                                          **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            body = json.loads(raw)
        except ValueError:
            body = {"error": raw[:300]}
        return exc.code, body


def gql(query: str, variables: dict | None = None) -> dict:
    status, body = _post(API, json.dumps({"query": query, "variables": variables or {}}).encode("utf-8"),
                         {"Content-Type": "application/json"})
    if status >= 400 or body.get("errors"):
        raise RuntimeError(f"Buffer {status}: {json.dumps(body.get('errors') or body, ensure_ascii=False)[:400]}")
    return body.get("data") or {}


def cuentas() -> list[dict]:
    """Tus organizaciones de Buffer con sus canales (para sacar los ids la primera vez)."""
    orgs = gql("query { account { organizations { id name } } }")["account"]["organizations"]
    for org in orgs:
        org["channels"] = gql("query($o: OrganizationId!) { channels(input: {organizationId: $o}) "
                              "{ id name displayName service isQueuePaused } }", {"o": org["id"]})["channels"]
    return orgs


def ids() -> tuple[str, str]:
    """(organization_id, channel_id) de X: los de config.json o, si faltan, el primer canal de X de tu cuenta."""
    cfg = config()
    if cfg["organization_id"] and cfg["channel_id"]:
        return cfg["organization_id"], cfg["channel_id"]
    for org in cuentas():
        for ch in org["channels"]:
            if ch["service"] in ("twitter", "x"):
                return org["id"], ch["id"]
    raise RuntimeError("no hay ninguna cuenta de X conectada en Buffer")


def enviados_hoy(channel_id: str) -> tuple[int, int | None]:
    """(posts que ha sacado hoy Buffer en ese canal, límite diario de Buffer). Si no se puede saber, (0, None)."""
    try:
        data = gql("query($c: [ChannelId!]!) { dailyPostingLimits(input: {channelIds: $c}) "
                   "{ channelId sent scheduled limit isAtLimit } }", {"c": [channel_id]})
        fila = (data.get("dailyPostingLimits") or [{}])[0]
        return int(fila.get("sent") or 0) + int(fila.get("scheduled") or 0), fila.get("limit")
    except Exception as exc:  # noqa: BLE001 — sin el contador se publica igual
        print(f"Buffer: no saco el contador del día ({exc})")
        return 0, None


def subir(archivo: Path, organization_id: str) -> str:
    """Sube el GIF a Buffer (tus en una sola petición) y devuelve el id del asset."""
    datos = archivo.read_bytes()
    meta = ",".join(f"{k} {base64.b64encode(v.encode('utf-8')).decode('ascii')}"
                    for k, v in (("filename", archivo.name), ("organizationId", organization_id)))
    status, body = _post(UPLOADS, datos, {"Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream",
                                          "Upload-Length": str(len(datos)), "Upload-Metadata": meta}, timeout=120)
    if status >= 400 or not body.get("id"):
        raise RuntimeError(f"subida a Buffer {status}: {json.dumps(body, ensure_ascii=False)[:300]}")
    return body["id"]


CREAR = """mutation($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess { post { id text } }
    ... on MutationError { message }
  }
}"""


def publicar(texto: str, gif: Path | None = None) -> str:
    """Publica ya en X (mode shareNow). Devuelve el id del post de Buffer o lanza RuntimeError."""
    org, canal = ids()
    cfg = config()
    hechos, limite = enviados_hoy(canal)
    tope = min(int(cfg["max_dia"]), limite) if limite else int(cfg["max_dia"])
    if hechos >= tope:
        raise RuntimeError(f"tope del día alcanzado ({hechos}/{tope} posts en X hoy)")
    con_gif = usar_gif(hechos)
    assets = [{"image": {"id": subir(gif, org)}}] if gif and con_gif else []
    entrada = {"text": texto, "channelId": canal, "schedulingType": "automatic", "mode": "shareNow",
               "assets": assets}
    res = gql(CREAR, {"input": entrada})["createPost"]
    if res.get("__typename") != "PostActionSuccess":
        raise RuntimeError(f"Buffer no lo publica: {res.get('message') or res}")
    return res["post"]["id"] + (" · A con GIF" if assets else " · B sin GIF")


def publicar_media(texto: str, archivo: Path | None = None) -> str:
    """Publica ya en X un post con su imagen, GIF o vídeo (.mp4). Sin tope diario: es para los banners y el
    resumen de la semana, que salen una vez al día como mucho. Lanza RuntimeError si falla."""
    org, canal = ids()
    assets = []
    if archivo:
        tipo = "video" if archivo.suffix.lower() in (".mp4", ".mov") else "image"
        assets = [{tipo: {"id": subir(archivo, org)}}]
    entrada = {"text": texto.strip(), "channelId": canal, "schedulingType": "automatic", "mode": "shareNow",
               "assets": assets}
    res = gql(CREAR, {"input": entrada})["createPost"]
    if res.get("__typename") != "PostActionSuccess":
        raise RuntimeError(f"Buffer no lo publica: {res.get('message') or res}")
    return res["post"]["id"]


def publicar_extra(texto: str, archivo: Path | None, que: str) -> bool:
    """Banners, resumen de la semana… en X. Nunca lanza error: lo del canal de Telegram ya salió."""
    if not (clave() and config()["activo"]):
        print(f"X ({que}): sin BUFFER_API_KEY o desactivado, no lo publico")
        return False
    try:
        post_id = publicar_media(texto, archivo)
        print(f"X ({que}): publicado vía Buffer ({post_id})")
        _privado(f"✅ Publicado en X ({que})\n\n{texto.strip()}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"X ({que}): no ha salido ({exc})")
        return False


def programar(texto: str, cuando: str, archivo: Path | None = None) -> str:
    """Tweet original (07/12/2026, Enrique: el perfil como experto en reventa) a una hora concreta.
    cuando: fecha y hora ISO 8601 con zona, p. ej. 2026-12-08T09:41:00+01:00. Va a la cola de Buffer
    (customScheduled), así que sale aunque tu PC esté apagado; si no te gusta, lo borras en Buffer antes."""
    from datetime import datetime, timezone
    due = datetime.fromisoformat(cuando)
    if due.tzinfo is None:
        from zoneinfo import ZoneInfo
        due = due.replace(tzinfo=ZoneInfo("Europe/Madrid"))
    if due <= datetime.now(timezone.utc):
        raise RuntimeError(f"la hora {cuando} ya ha pasado")
    org, canal = ids()
    assets = []
    if archivo:  # imagen o vídeo (el top 5 de la noche, por ejemplo)
        tipo = "video" if Path(archivo).suffix.lower() in (".mp4", ".mov") else "image"
        assets = [{tipo: {"id": subir(Path(archivo), org)}}]
    entrada = {"text": texto.strip(), "channelId": canal, "schedulingType": "automatic", "mode": "customScheduled",
               "dueAt": due.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), "assets": assets}
    res = gql(CREAR, {"input": entrada})["createPost"]
    if res.get("__typename") != "PostActionSuccess":
        raise RuntimeError(f"Buffer no lo programa: {res.get('message') or res}")
    return res["post"]["id"]


def _privado(texto: str) -> None:
    import privado
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = privado.admin_id()
    if token and chat:
        import aviso_x
        aviso_x._aviso_texto(token, chat, texto)


def usar_gif(hechos_hoy: int) -> bool:
    """Test A/B (07/12/2026, Enrique): con "gif": "alternar" va un tweet con GIF (A) y el siguiente sin GIF (B),
    para comparar impresiones y clics en X. El orden sale del contador del día de Buffer (par = A, impar = B),
    así no hace falta guardar nada entre ejecuciones. true / false = siempre con / sin GIF."""
    modo = config()["gif"]
    if modo == "alternar":
        return hechos_hoy % 2 == 0
    return bool(modo)


def main() -> int:
    """Uso desde el workflow buffer-x.yml: python buffer_x.py cuentas | prueba [--sin-gif] | programar
    (programar lee TEXTO y CUANDO del entorno)."""
    import sys
    if not clave():
        print("Falta el secreto BUFFER_API_KEY")
        return 1
    accion = sys.argv[1] if len(sys.argv) > 1 else "cuentas"
    if accion == "cuentas":
        for org in cuentas():
            print(f"Organización «{org['name']}»: {org['id']}")
            for ch in org["channels"]:
                print(f"  - {ch['service']} @{ch.get('name') or ch.get('displayName')}: {ch['id']}"
                      + (" (cola en pausa)" if ch.get("isQueuePaused") else ""))
        return 0
    if accion == "prueba":
        import aviso_x
        import premium_manual
        import secciones
        con_gif = "--sin-gif" not in sys.argv
        # el último post de Caza Errores, para probar con un producto real
        post = next(p for p in reversed(premium_manual.load_state()["posts"]) if p.get("asin") and p.get("current"))
        enlace = aviso_x.enlace_con_tag(post["link"], post["asin"])
        titulo = post.get("caption") or ""
        texto = texto_x("🧪 PRUEBA\n\n" + aviso_x.copy_x("", float(post["current"]), post.get("reference"), enlace,
                                                         secciones.seccion(titulo)))
        gif = aviso_x.gif(float(post["current"]), post.get("reference"), post.get("when") or "", post["asin"]) \
            if con_gif else None
        print(texto)
        print(f"Publicado en X vía Buffer: {publicar(texto, gif)}")
        return 0
    if accion == "programar":
        from datetime import datetime
        texto, cuando = os.environ.get("TEXTO", ""), os.environ.get("CUANDO", "")
        if not texto.strip() or not cuando.strip():
            print("Faltan TEXTO o CUANDO")
            return 2
        if len(texto) > 4000:
            print("Texto demasiado largo")
            return 2
        post_id = programar(texto, cuando)
        hora = datetime.fromisoformat(cuando).strftime("%d/%m a las %H:%M")
        print(f"Programado en X para el {hora} ({post_id})\n{texto}")
        _privado(f"📅 Tweet programado en X para el {hora}\n\n{texto.strip()}\n\n"
                 "Si no te gusta, bórralo en Buffer → Huntzenn → Queue antes de esa hora.")
        return 0
    if accion == "con-resumen":
        # 07/12/2026: tweet (p. ej. el fijado) con la tarjeta animada del resumen de la semana pasada de Caza Errores
        from datetime import timedelta
        import resumen_semanal as rs
        texto = os.environ.get("TEXTO", "").strip()
        if not texto:
            print("Falta TEXTO")
            return 2
        ahora = rs._madrid()
        domingo = (ahora - timedelta(days=ahora.weekday() + 1)).replace(hour=23, minute=59, second=0, microsecond=0)
        datos = rs.datos_semana(domingo)
        marca = rs._marca()
        gente = {k: int(v) for k, v in (marca.get("miembros") or {}).items() if v is not None}
        # la imagen fija (con las cifras finales), que el vídeo empieza contando desde 0 y en X se ve ese 0 de portada
        foto = rs.imagen("caza_errores", datos, gente, marca.get("nuevos"), rs.OUT / "fijado_x.jpg")[0]
        print(f"Semana pasada: {datos['caza_errores']['ofertas']} · {round(datos['caza_errores']['ahorro'])}€ · {gente}")
        print(f"Publicado en X vía Buffer: {publicar_media(texto, Path(foto))}")
        _privado(f"✅ Publicado en X (con el resumen de la semana)\n\n{texto}")
        return 0
    print(f"Acción desconocida: {accion}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
