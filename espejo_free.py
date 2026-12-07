"""Vigía Caza Chollos: los chollos de Amazon que salen en otros canales, al momento en @cazachollos_com.

30/11/2026 (Enrique): «Necesito que el canal de Caza Chollos pueda coger chollos que salen de estos lugares de forma
automática. Detecta los que son de Amazon y publica en el canal de Caza Chollos, este canal quiero que tenga mayor
cadencia que el de Caza Errores».
  t.me/canalninja · t.me/canaldescuentos · t.me/canaldechollos (red Michollo)
  t.me/chollometro · t.me/Chollos (Chollometro)
  kevincrestt.com → sus canales con vista web: t.me/erroresychollos y t.me/erroresychollospeques
  t.me/hotdealsspain (30/11/2026, enlaces amzn.to directos)
  (ropa y básicos solo se leen con la cuenta de Telegram, que ya usa el vigía del premium: dos conexiones a la vez
  con la misma sesión la invalidan, así que aquí no se tocan; warehouse es segunda mano y va al premium).

Cómo funciona
- Mira la vista pública t.me/s/<canal> de cada fuente cada ~20 s (sin cuenta de Telegram).
- Se queda solo con lo de Amazon: #Amazon en el post, «vendido por Amazon» o un enlace que va a Amazon.
- Sigue el enlace del chollo (michollo.to, chollo.to, amzn.to…) hasta la ficha de Amazon.es y saca el ASIN.
  Las etiquetas de afiliado de esas webs se tiran: el enlace sale siempre como amazon.es/dp/ASIN?tag=cazachollos0c-21.
- Precio, PVP tachado, stock y foto salen SIEMPRE de la API oficial de Amazon (la ficha manda, no lo que diga el
  otro canal). Sin PVP en Amazon, por debajo del descuento mínimo o agotado: no sale.
- Pasa por las reglas del canal free: vetados (Funko), productos excluidos de Amazon Afiliados, categorías
  bloqueadas, tope de marcas (Ring/Echo…), nada repetido en 30 días, horario (de 7:00 al resumen de las 23:59).
- Publica con el formato de siempre del canal (canal_nube.build_caption + publish: foto con el marco, botones de
  Amazon, WhatsApp y votos), lo copia a WhatsApp y te pasa el borrador de X si lo merece.
- Queda en state/canal_nube.json marcado con "espejo": así la vigilancia lo pasa a AGOTADO y entra en el resumen,
  pero no gasta el cupo por hora del escáner: el canal sube de cadencia. Lleva su propio ritmo (config.json →
  espejo_free: max_por_hora, min_minutos_entre).
- La primera vez que ve un canal solo apunta por dónde va: no republica lo antiguo.

Uso:  python espejo_free.py --minutos 345 [--privado] [--seco]
  --privado  manda los posts a tu chat (prueba) en vez de al canal
  --seco     solo lee los canales y dice qué publicaría (sin API ni Telegram si no están)
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state" / "espejo_free.json"
MADRID = ZoneInfo("Europe/Madrid")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

DEFAULTS = {
    "fuentes": ["canalninja", "canaldescuentos", "canaldechollos", "chollometro", "Chollos",
                "erroresychollos", "erroresychollospeques", "hotdealsspain"],
    "cada_segundos": 20,
    "min_descuento_pct": 25,     # frente al PVP tachado de la ficha de Amazon
    "min_ahorro_eur": 5,
    "min_precio_eur": 8,         # nada de separadores a 1,20€ (30/11/2026, primer post del vigía)
    "max_por_hora": 10,          # solo los del vigía (el escáner lleva su propio cupo)
    "min_minutos_entre": 3,
    "max_antiguedad_min": 90,    # un post de otro canal más viejo que esto ya no es «al instante»
}

POST_RE = re.compile(r'data-post="([A-Za-z0-9_]+)/(\d+)"')
HREF_RE = re.compile(r'href="([^"]+)"')
TEXT_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
TIME_RE = re.compile(r'<time[^>]+datetime="([^"]+)"')
AMAZON_EN_HTML = re.compile(
    r'https?:(?:\\?/){2}(?:www\.)?(?:amazon\.es|amzn\.to|amzn\.eu|link\.amazon)(?:\\?/)[^\s"\'<>\\]*(?:\\/[^\s"\'<>\\]*)*')
# Ficha de Chollometro (chollo.to lleva ahí): el botón «Ir al chollo» es /visit/…, que redirige a la tienda.
VISIT_RE = re.compile(r'["\']((?:https?:(?:\\?/){2}[^"\'\s<>]*?)?(?:\\?/)visit(?:\\?/)[^"\'\s<>]+)["\']')
REFRESH_RE = re.compile(r'(?:http-equiv=["\']?refresh["\']?[^>]*?url=|location(?:\.href)?\s*=\s*|'
                        r'location\.replace\(\s*)["\']?([^"\'>\s)]+)', re.I)


def log(msg: str) -> None:
    print(f"[{datetime.now(MADRID):%H:%M:%S}] {msg}", flush=True)


def reglas() -> dict:
    try:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    return {**DEFAULTS, **(cfg.get("espejo_free") or {})}


# ------------------------------------------------------------------ leer los canales

def html_a_texto(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    return html.unescape(fragment).strip()


def parse_canal(page: str) -> list[dict]:
    """Posts de la vista pública t.me/s/<canal>: id, texto, enlaces (botones incluidos) y hora."""
    marks = list(POST_RE.finditer(page))
    posts = []
    for i, m in enumerate(marks):
        chunk = page[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(page)]
        text = TEXT_RE.search(chunk)
        when = TIME_RE.search(chunk)
        fecha = None
        if when:
            try:
                fecha = datetime.fromisoformat(when.group(1)).timestamp()
            except ValueError:
                fecha = None
        posts.append({
            "canal": m.group(1),
            "id": int(m.group(2)),
            "texto": html_a_texto(text.group(1)) if text else "",
            "enlaces": [html.unescape(h) for h in HREF_RE.findall(chunk)],
            "fecha": fecha,
        })
    return posts


def leer_canal(canal: str) -> list[dict]:
    req = urllib.request.Request(f"https://t.me/s/{canal}", headers={"User-Agent": UA, "Accept-Language": "es-ES"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        page = resp.read().decode("utf-8", "replace")
    return [p for p in parse_canal(page) if p["canal"].lower() == canal.lower()]


# ------------------------------------------------------------------ ¿es de Amazon? ¿qué enlace?

def _host(url: str) -> str:
    host = urllib.parse.urlsplit(url).netloc.lower().split("@")[-1].split(":")[0]
    return host[4:] if host.startswith("www.") else host


def es_amazon(post: dict) -> bool:
    texto = (post.get("texto") or "").lower()
    if re.search(r"#amazon(?:es|españa)?\b", texto):
        return True
    if re.search(r"(vendido|enviado)( y enviado)? por amazon\b", texto):
        return True
    return any(_host(u) in ("amazon.es", "amzn.to", "amzn.eu", "link.amazon") for u in post.get("enlaces") or [])


def es_otra_tienda(post: dict) -> bool:
    """#AmazonAlemania, #AmazonFrancia…: el canal free es solo Amazon.es."""
    return bool(re.search(r"#amazon(?:alemania|francia|italia|uk|reinounido|de|fr|it|com)\b", (post.get("texto") or "").lower()))


def enlaces_chollo(post: dict) -> list[str]:
    """Enlaces que pueden llevar al producto, del más fiable al menos: Amazon directo y luego los acortadores de cada
    web. Fuera las fotos (img., photo., s.chollo.to, telesco.pe), los cupones (…/c/CODIGO) y lo de Telegram."""
    directos, cortos = [], []
    for url in post.get("enlaces") or []:
        host = _host(url)
        path = urllib.parse.urlsplit(url).path
        if not host or host.endswith(("t.me", "telesco.pe", "telegram.org")):
            continue
        if host.startswith(("img.", "photo.", "s.", "cdn")):
            continue
        if host == "amazon.es" and re.search(r"/(dp|gp/product|gp/aw/d)/[A-Z0-9]{10}", url, re.I):
            directos.append(url)
        elif host in ("amzn.to", "amzn.eu", "link.amazon"):
            directos.append(url)
        elif (host.endswith("michollo.to") or host == "chollo.to") and "/c/" not in path and len(path) > 2:
            cortos.append(url)
    return list(dict.fromkeys(directos + cortos))


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def resolver(url: str, saltos: int = 10, opener=None, traza: list | None = None) -> str | None:
    """Sigue el enlace (redirecciones HTTP, meta refresh o JavaScript) hasta una ficha de Amazon.es con ASIN."""
    import affiliate
    opener = opener or urllib.request.build_opener(_SinRedireccion)
    actual = url
    vistos = set()
    traza = traza if traza is not None else []
    for _ in range(saltos):
        if actual in vistos:
            return None
        vistos.add(actual)
        traza.append(actual)
        host = _host(actual)
        if host == "amazon.es" and affiliate.extract_asin(actual):
            return actual
        if host.startswith("amazon.") and host != "amazon.es":
            return None  # otra Amazon (de, fr, it…): no vale para el canal
        req = urllib.request.Request(actual, headers={"User-Agent": UA, "Accept": "text/html,*/*",
                                                       "Accept-Language": "es-ES"})
        try:
            with opener.open(req, timeout=15) as resp:
                cuerpo = resp.read(600_000).decode("utf-8", "replace")
                final = resp.geturl() or actual
        except urllib.error.HTTPError as exc:
            traza.append(f"HTTP {exc.code}")
            if exc.code in (301, 302, 303, 307, 308) and exc.headers.get("Location"):
                actual = urllib.parse.urljoin(actual, exc.headers["Location"])
                continue
            if _host(actual) == "amazon.es" and affiliate.extract_asin(actual):
                return actual  # Amazon a veces contesta 503 a los robots, pero el enlace ya es el bueno
            return None
        if final != actual:
            actual = final
            continue
        # Página intermedia (HTML): primero un enlace a Amazon dentro, luego meta refresh / location
        m = AMAZON_EN_HTML.search(cuerpo)
        if m:
            actual = html.unescape(m.group(0).replace("\\/", "/"))
            continue
        v = VISIT_RE.search(html.unescape(cuerpo))
        if v and "/visit/" not in actual:
            actual = urllib.parse.urljoin(actual, html.unescape(v.group(1).replace("\\/", "/")))
            continue
        r = REFRESH_RE.search(cuerpo)
        if r:
            actual = urllib.parse.urljoin(actual, html.unescape(r.group(1)))
            continue
        traza.append("página sin enlace a Amazon: " + re.sub(r"\s+", " ", cuerpo[:1500]))
        return None
    return None


# ------------------------------------------------------------------ memoria

def cargar_estado() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"ultimo": {}, "publicados": []}


def guardar_estado(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    state["publicados"] = (state.get("publicados") or [])[-500:]
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def refrescar_canal(cn) -> dict:
    """Memoria del canal free tal y como está en GitHub ahora (el escáner publica a la vez): así no se repite nada
    que acabe de salir por la otra vía. Fuera de GitHub, la local."""
    local = cn.load_json(cn.STATE_PATH, {})
    if not os.environ.get("GITHUB_ACTIONS"):
        return local
    try:
        subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=ROOT, check=True, timeout=60)
        remoto = subprocess.run(["git", "show", "origin/main:state/canal_nube.json"], cwd=ROOT, check=True,
                                capture_output=True, timeout=30).stdout.decode("utf-8")
        return cn.merge_states(local, json.loads(remoto))
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        log(f"  No he podido leer la memoria de GitHub ({exc}); sigo con la local")
        return local


def subir_memoria(msg: str) -> None:
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    subprocess.run(["bash", str(ROOT / "tools" / "guardar_memoria.sh"), msg, "state/canal_nube.json",
                    "state/espejo_free.json"], cwd=ROOT, check=False)


# ------------------------------------------------------------------ decidir y publicar

RITMO = ("ya van", "menos de")  # motivos de ritmo: esperan en la cola; horario y día cerrado no


def vaciar_cola(cola: list, api, tg, state: dict, conf: dict, guardar=None, log_=None,
                now: datetime | None = None) -> None:
    """Publica lo que esperaba turno, el más antiguo primero; lo que pasa de max_antiguedad_min ya no es al
    instante y se descarta. Si el ritmo sigue sin dejar, espera a la siguiente vuelta."""
    log_ = log_ or log
    ahora = (now or datetime.now(timezone.utc)).timestamp()
    for item in sorted(list(cola), key=lambda c: c.get("t") or 0):
        p = item.get("post") or {}
        if ahora - float(item.get("t") or 0) > float(conf["max_antiguedad_min"]) * 60:
            cola.remove(item)
            log_(f"Cola {p.get('canal')}/{p.get('id')}: {item['asin']} caducado, ya no es al instante")
            continue
        res = publicar_asin(item["asin"], p, api, tg, state, conf, False, False, now, guardar,
                            bool(item.get("segunda")), cola=None)
        if any(f": {r}" in res for r in RITMO):
            break  # sigue sin hueco: a la siguiente vuelta
        cola.remove(item)
        log_(f"Cola {p.get('canal')}/{p.get('id')}: {res}")


def motivo_ritmo(cn, cstate: dict, now: datetime, rules: dict, conf: dict) -> str:
    """Horario del canal y ritmo propio del vigía."""
    if cn.in_quiet_hours(now, rules):
        return "horario de silencio del canal"
    if cn.day_closed(cstate, now, rules):
        return "día cerrado con el resumen"
    mios = [p.get("t") or 0 for p in cstate.get("posts") or [] if p.get("espejo")]
    if sum(1 for t in mios if t >= now.timestamp() - 3600) >= int(conf["max_por_hora"]):
        return f"ya van {conf['max_por_hora']} del vigía en la última hora"
    gap = float(conf["min_minutos_entre"]) * 60
    if mios and now.timestamp() - max(mios) < gap:
        return f"menos de {conf['min_minutos_entre']} min desde el anterior del vigía"
    return ""


def procesar(post: dict, api, tg, state: dict, conf: dict, privado_: bool, seco: bool,
             resolve=resolver, now: datetime | None = None) -> str:
    """Devuelve qué ha pasado con el post (para el log y los tests)."""
    import affiliate
    import canal_nube as cn
    import vetados

    origen = f"https://t.me/{post['canal']}/{post['id']}"
    if not es_amazon(post) or es_otra_tienda(post):
        return "no es de Amazon.es"
    veto = vetados.vetado(post.get("texto") or "")
    if veto:
        return f"vetado ({veto})"
    enlaces = enlaces_chollo(post)
    if not enlaces:
        return "sin enlace al producto"
    if len(enlaces) > 3:
        return "parece un resumen con muchos productos"
    link = None
    for candidato in enlaces:
        try:
            link = resolve(candidato)
        except Exception as exc:  # una web caída no tumba el vigía
            log(f"  {origen}: no he podido seguir {candidato} ({exc})")
            link = None
        if link:
            break
    asin = affiliate.extract_asin(link or "")
    if not asin:
        return f"no llego a la ficha de Amazon.es ({enlaces[0]})"
    return publicar_asin(asin, post, api, tg, state, conf, privado_, seco, now,
                         cola=None if (privado_ or seco) else state.setdefault("cola", []))


def publicar_asin(asin: str, post: dict, api, tg, state: dict, conf: dict, privado_: bool, seco: bool,
                  now: datetime | None = None, guardar=None, segunda: bool = False,
                  cola: list | None = None) -> str:
    """Con el ASIN ya sacado: reglas del canal free y, si pasa, post con el formato de siempre.
    01/12/2026: también lo usa el vigía del premium (espejo_canales.py) para que lo de los canales de Kevin que este
    vigía no lee (ropa, básicos, ErroresRutaYChollos) salga igual en Caza Chollos. `guardar(msg)` sustituye a
    guardar_estado + subir_memoria cuando la memoria del que llama es otra.
    segunda=True (canal warehouse de Kevin): precio de la oferta de segunda mano, el nuevo tachado, cabecera
    «#REACONDICIONADO» y la línea del estado (01/12/2026, Enrique)."""
    import affiliate
    import canal_nube as cn
    import vetados

    origen = f"https://t.me/{post['canal']}/{post['id']}"
    link = f"https://www.amazon.es/dp/{asin}"
    now = now or datetime.now(timezone.utc)
    cfg = cn.load_json(cn.CONFIG_PATH, {})
    rules = cn.rules_from(cfg)
    if privado_:
        rules = cn.live_rules(rules, True)
    tag = rules.get("tag") or ""
    if not tag:
        return "falta el tag de afiliado del canal"
    cstate = refrescar_canal(cn) if not (privado_ or seco) else cn.load_json(cn.STATE_PATH, {})
    if any(p.get("asin") == asin and now.timestamp() - p.get("t", 0) < 86400 for p in state.get("publicados") or []) \
            and not (privado_ or seco):
        return f"{asin} ya lo publicó el vigía hoy"

    if api is None:
        if seco:
            return f"[seco] {asin} es de Amazon ({link}); sin API no miro el precio"
        return "sin API de Amazon"
    try:
        if segunda:
            import espejo_canales
            live = espejo_canales.segunda_mano(api, asin)
        else:
            live = api.get_item(asin)
    except Exception as exc:
        return f"{asin}: la API de Amazon no responde ({str(exc)[:80]})"
    if not live or not live.get("price"):
        return f"{asin}: Amazon no da precio"
    envio = "" if live.get("in_stock") else (live.get("envio_tardio") or "")
    if not live.get("in_stock") and not envio:
        return f"{asin}: agotado en Amazon"
    title = live.get("title") or ""
    price = float(live["price"])
    basis = live.get("saving_basis")
    reference = float(basis) if basis and float(basis) > price else None
    # 30/11/2026 (Enrique): con cupón de Amazon, el precio del post es el final con el cupón ya aplicado y sale
    # una sola línea «🎟️ Aplica el cupón de X€». La API no da cupones: se lee del texto del canal de origen.
    import cupones
    cupon = cupones.desde_texto(post.get("texto") or "")
    if cupon and cupones.aplicar(price, cupon) < price:
        log(f"  {asin}: cupón {cupones.linea(cupon)[3:]} → {cn.euro(price)} pasa a {cn.euro(cupones.aplicar(price, cupon))}")
        price = cupones.aplicar(price, cupon)
    else:
        cupon = None
    if not reference:
        return f"{asin}: la ficha de Amazon no tiene precio tachado ({cn.euro(price)})"
    pct = cn.discount_pct(price, reference)
    if pct < float(conf["min_descuento_pct"]):
        return f"{asin}: solo -{pct:.0f}% en Amazon ({cn.euro(price)} vs {cn.euro(reference)})"
    if price < float(conf["min_precio_eur"]):
        return f"{asin}: {cn.euro(price)}, muy barato para el canal (morralla)"
    if reference - price < float(conf["min_ahorro_eur"]):
        return f"{asin}: ahorro de {cn.euro(reference - price)}, muy poco"
    veto = vetados.vetado(title)
    if veto:
        return f"{asin}: vetado ({veto})"
    # Las palabras bloqueadas del canal se miran en lo que ES el producto (arranque del título): una fuente con
    # «cables modulares» en la ficha no es un cable. Excluidos de Amazon y vetados, en el título entero.
    gusto = cn.interest(cn.title_head(title), rules, now)
    if gusto.get("blocked"):
        return f"{asin}: no va en el canal ({gusto['blocked']})"
    if not live.get("image"):
        return f"{asin}: sin foto en la API"
    try:
        lineas = [cupones.linea(cupon)] if cupon else []
        if envio:  # 01/12/2026: «📦 Envío en 1 a 3 meses», se publica igual
            lineas.append(f"📦 {envio}")
        if segunda:
            estado = (live.get("condition") or "").replace("Reacondicionado - ", "").strip()
            lineas.insert(0, "♻️ Segunda mano" + (f" · {estado[:1].upper()}{estado[1:]}" if estado else ""))
        deal = cn.manual_deal({"asin": asin, "title": title, "price": price, "reference": reference,
                               "image": live["image"], "ref_kind": "pvp",
                               "seen_at": f"{now.astimezone(MADRID):%H:%M}",
                               "lines": lineas}, rules)
    except ValueError as exc:
        return f"{asin}: {exc}"
    if segunda:
        deal["tag_cabecera"] = "#REACONDICIONADO"
    deal.update({"interest": gusto.get("score") or 0, "interest_label": gusto.get("label") or "",
                 "brand": cn.known_brand(title, rules), "api_price": True, "jl_id": ""})
    if not (privado_ or seco):
        if cn.recently_posted(cstate, asin, price, now, rules, title):
            return f"{asin}: ya salió en el canal hace poco"
        why = cn.group_reason(cstate, deal, now, rules)
        if why:
            return f"{asin}: {why}"
        why = motivo_ritmo(cn, cstate, now, rules, conf)
        if why:
            # 01/12/2026: por ritmo no se tira: espera turno en la cola (hasta max_antiguedad_min)
            if cola is not None and why.startswith(RITMO):
                if not any(c.get("asin") == asin for c in cola):
                    cola.append({"asin": asin, "segunda": segunda, "t": int(now.timestamp()),
                                 "post": {k: post.get(k) for k in ("canal", "id", "texto")}})
                return f"{asin}: en cola ({why})"
            return f"{asin}: {why}"

    url = f"https://www.amazon.es/dp/{asin}?tag={tag}"
    affiliate.require_tag(url, tag)
    caption = cn.build_caption(deal, url, rules)
    if seco:
        return f"[seco] publicaría {asin} ({origen}):\n{caption}"
    target = cn.admin_chat_id(cstate, rules, tg, log) if privado_ else rules["chat_id"]
    if not target:
        return "no encuentro tu chat privado"
    message = cn.publish(tg, target, deal, rules, caption, url, log)
    cn.send_x_draft(tg, cstate, rules, deal, url, log, test=privado_)
    cn.mirror_whatsapp(deal, caption, rules, cstate, now, test=privado_, log=log)
    if privado_:
        return f"PRUEBA {asin} enviado a tu chat (mensaje {message.get('message_id')})"
    cstate.setdefault("posts", []).append({
        "asin": asin, "jl_id": "", "price": price, "reference": reference, "t": int(now.timestamp()),
        "url": url, "chat": target, "message_id": int(message["message_id"]), "caption": caption,
        "title": title[:140], "photo_message_id": message.get("photo_message_id"),
        "slides": message.get("slides") or [], "label": deal.get("interest_label") or "",
        "texto_arriba": bool(message.get("texto_arriba")), "vista_previa": message.get("vista_previa") or "",
        "brand": deal.get("brand") or "", "espejo": post["canal"], "origen": origen,
    })
    cn.save_state(cstate)
    state.setdefault("publicados", []).append({"asin": asin, "origen": origen,
                                               "message_id": int(message["message_id"]), "t": int(now.timestamp())})
    if guardar:
        guardar(f"Vigía free: {asin} publicado")
    else:
        guardar_estado(state)
        subir_memoria(f"Vigía free: {asin} publicado")
    return f"PUBLICADO {asin} ({cn.clean_title(title, 60)}) · {cn.euro(price)} · -{pct:.0f}% → mensaje {message['message_id']}"


def vuelta(api, tg, state: dict, conf: dict, privado_: bool, seco: bool) -> None:
    if state.get("cola") and not (privado_ or seco):
        try:
            vaciar_cola(state["cola"], api, tg, state, conf)
        except Exception as exc:
            log(f"Cola: fallo ({exc})")
        guardar_estado(state)
    for canal in conf["fuentes"]:
        try:
            posts = leer_canal(canal)
        except Exception as exc:  # 01/12/2026: un IncompleteRead de Telegram tumbó el vigía; ahora se salta la vuelta
            log(f"{canal}: no responde ({type(exc).__name__}: {exc})")
            continue
        if not posts:
            continue
        top = max(p["id"] for p in posts)
        ultimo = state["ultimo"].get(canal)
        if ultimo is None:  # primera vez: solo apunto por dónde va
            state["ultimo"][canal] = top
            log(f"{canal}: empiezo a vigilar desde el post {top}")
            guardar_estado(state)
            continue
        nuevos = sorted((p for p in posts if p["id"] > ultimo), key=lambda p: p["id"])
        for post in nuevos:
            edad = (time.time() - post["fecha"]) / 60 if post.get("fecha") else 0
            if edad > float(conf["max_antiguedad_min"]):
                resultado = f"post de hace {edad:.0f} min, ya no es al instante"
            else:
                try:
                    resultado = procesar(post, api, tg, state, conf, privado_, seco)
                except Exception as exc:
                    resultado = f"error ({exc})"
            log(f"{canal}/{post['id']}: {resultado}")
            state["ultimo"][canal] = max(state["ultimo"].get(canal) or 0, post["id"])
            if not seco:
                guardar_estado(state)
        if seco and nuevos:
            state["ultimo"][canal] = top


def probar(canal: str, n: int, api, tg, conf: dict, privado_: bool) -> int:
    """Pasa los últimos N posts de un canal por el vigía (sin publicar en el canal): para comprobar que llega a la
    ficha de Amazon y qué saldría."""
    posts = sorted(leer_canal(canal), key=lambda p: p["id"])[-n:]
    state = {"ultimo": {}, "publicados": []}
    for post in posts:
        try:
            resultado = procesar(post, api, tg, state, conf, privado_, not privado_)
        except Exception as exc:
            resultado = f"error ({exc})"
        log(f"{canal}/{post['id']}: {resultado}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutos", type=float, default=345)
    parser.add_argument("--privado", action="store_true", help="Posts a tu chat privado, no al canal")
    parser.add_argument("--seco", action="store_true", help="Solo leer y decir qué publicaría")
    parser.add_argument("--probar", help="Canal cuyos últimos posts pasar por el vigía (prueba)")
    parser.add_argument("--n", type=int, default=10, help="Con --probar: cuántos posts")
    parser.add_argument("--seguir", help="Enseña cada salto de un enlace hasta Amazon (diagnóstico)")
    args = parser.parse_args()
    if args.seguir:
        traza: list = []
        final = resolver(args.seguir, traza=traza)
        print("\n".join(traza))
        print("→", final)
        return 0

    from scanner import Telegram
    from amazon_api import CreatorsAPI
    import canal_nube as cn
    conf = reglas()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg = Telegram(token) if token else None
    if tg is None and not args.seco and not args.probar:
        print("Falta TELEGRAM_BOT_TOKEN", file=sys.stderr)
        return 2
    rules = cn.rules_from(cn.load_json(cn.CONFIG_PATH, {}))
    api = CreatorsAPI.from_env(rules.get("tag") or "cazachollos0c-21")
    if api is None and not (args.seco or args.probar):
        print("Faltan las credenciales de la Creators API", file=sys.stderr)
        return 2
    if args.probar:
        return probar(args.probar, args.n, api, tg, conf, args.privado and tg is not None)

    state = cargar_estado()
    state.setdefault("ultimo", {})
    fin = time.time() + args.minutos * 60
    log(f"Vigía free en marcha {args.minutos:.0f} min sobre {', '.join(conf['fuentes'])}")
    import codigo_fresco
    fresco = codigo_fresco.Fresco(log=log)
    import disparador  # 01/12/2026: el cron de «Vigilar free» (cada 30 min) no salta; lo lanza el vigía
    agotados = disparador.Disparador("vigilar-free.yml", 30, log=log) if not (args.privado or args.seco) else None
    # 01/12/2026: y el supervisor que te avisa si algo se rompe (los dos vigías → una revisión cada ~15 min)
    supervisor = disparador.Disparador("supervisor.yml", 30, log=log) if not (args.privado or args.seco) else None
    # 07/12/2026: el cron horario de «Banners entre canales» casi no salta (1 vez en 24 h); lo lanzan los vigías
    banners = (disparador.Disparador("promo-canales.yml", 60, log=log, inputs={"modo": "programado"}, horas=(10, 23))
               if not (args.privado or args.seco) else None)
    while time.time() < fin:
        start = time.time()
        conf = reglas()  # las fuentes y los cupos se leen en cada vuelta: un canal nuevo entra sin reiniciar
        vuelta(api, tg, state, conf, args.privado, args.seco)
        if agotados:
            agotados.tick()
            supervisor.tick()
            banners.tick()
        if fresco.cambiado():
            break
        time.sleep(max(1.0, float(conf["cada_segundos"]) - (time.time() - start)))
    log("Fin de la vigilancia, paso el relevo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
