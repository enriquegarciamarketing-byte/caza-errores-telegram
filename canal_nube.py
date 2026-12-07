#!/usr/bin/env python3
"""Canal @cazachollos_com en la nube (GitHub Actions): solo Amazon.es, solo chollos de verdad.

Amazon bloquea las lecturas desde GitHub, así que los datos salen de Jimmyleaks, que sigue
el precio de Amazon.es producto a producto. Reglas que no se saltan:

- Enlace al producto EXACTO: el ASIN sale del botón de compra de Jimmyleaks (/p/ID/ → amazon.es/dp/ASIN)
  y se publica como https://www.amazon.es/dp/ASIN?tag=<tu etiqueta>. Nunca una búsqueda por EAN.
- El precio tiene que haberse visto en Amazon hace muy poco (max_price_age_minutes) y coincidir
  en el listado y en la ficha. Justo antes de enviar se vuelve a leer la ficha: si cambia, no sale.
- Desde el 3/11/2026 el titular puede ser el PVP recomendado (precio tachado de Amazon), solo si es
  coherente con la media de 90 días y siempre con una bajada real frente al mínimo de 30 días, que
  también sale en el post. Sin PVP coherente, el descuento real de siempre (mínimo de 30 o media de 90).
- Los posts de las últimas 48 h se vuelven a mirar; si sube el precio o se agota, se marca el post.
"""

from __future__ import annotations

import argparse
import difflib
import html
import json
import privado
import os
import re
import statistics
import sys
import time
import uuid
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import cascada
import scanner
from amazon_api import ApiError, CreatorsAPI

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state" / "canal_nube.json"
PREMIUM_STATE = ROOT / "state" / "scanner.json"
OUTPUT = ROOT / "output" / "canal_nube"
MADRID = ZoneInfo("Europe/Madrid")
JL = "https://jimmyleaks.com"
API = None  # Creators API de Amazon: se activa en main() si están los secretos
USER_AGENT = "CazaChollosBot/2.0 (+https://t.me/cazachollos_com)"
ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")
BACKLOG = 0  # chollos aprobados en la última pasada que no cupieron: la siguiente se adelanta

DEFAULTS = {
    "chat_id": "@cazachollos_com",
    "sources": [],
    "max_price_age_minutes": 60,
    "min_discount_pct": 40,
    "error_discount_pct": 70,
    "max_discount_pct": 92,
    "min_price_eur": 8,
    "max_price_eur": 3000,
    "min_rating": 4.0,
    "min_reviews": 20,
    "min_history_days": 45,
    "max_drop_age_days": 7,
    "max_per_hour": 3,
    "max_per_day": 30,
    "max_per_run": 1,
    "test_private_posts": 3,
    "quiet_hours": [1, 8],
    "wake_before_minutes": 60,
    "max_details_per_run": 15,
    "max_tracking_checks_per_run": 4,
    "recheck_rejected_hours": 6,
    "repost_after_days": 14,
    "repost_min_extra_drop_pct": 10,
    "track_hours": 48,
    "block_keywords": [],
    "cascade_enabled": True,          # revisar también lo que el premium descarta por no dar para revender
    "cascade_max_age_minutes": 75,    # descartes del premium de hace más de esto ya no se miran
    "cascade_max_details": 10,        # fichas extra por pasada solo para esos descartes
}


# ------------------------------------------------------------------ utilidades

def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def rules_from(cfg: dict) -> dict:
    rules = dict(DEFAULTS)
    rules.update((cfg or {}).get("amazon_channel") or {})
    # El canal free puede llevar su propio ID de afiliado ("affiliate_tag" dentro de amazon_channel);
    # si no, usa el general de config.json (el del premium).
    rules["tag"] = (str(rules.get("affiliate_tag") or "").strip()
                    or ((cfg or {}).get("affiliate_tag") or "").strip())
    # Búsqueda directa en Amazon (10/11/2026): la lista de búsquedas es la del premium; lo propio del free
    # (búsquedas por ejecución, encendido) va en amazon_channel.amazon_search.
    shared = (cfg or {}).get("amazon_search") or {}
    own = ((cfg or {}).get("amazon_channel") or {}).get("amazon_search") or {}
    rules["amazon_search"] = {**shared, **own} if (shared or own) else {}
    # Marcas de confianza: con ellas se acepta el «precio recomendado» de Amazon como referencia.
    rules["trusted_brands"] = list(((cfg or {}).get("resale") or {}).get("brands") or []) + \
        list(rules["amazon_search"].get("trusted_brands") or [])
    return rules


def save_state(state: dict) -> None:
    state["posts"] = sorted(state.get("posts") or [], key=lambda p: p.get("t") or 0)[-3000:]
    cutoff = time.time() - 30 * 86400
    state["seen"] = {k: v for k, v in (state.get("seen") or {}).items() if (v.get("t") or 0) >= cutoff}
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(privado.strip(state), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def merge_states(local: dict, remote: dict) -> dict:
    """Junta la memoria de esta ejecución con la que ya hay en GitHub, sin perder posts de ninguna.

    Si dos ejecuciones se solapan (o un post manual entra a la vez), cada una guarda lo suyo y aquí se suman:
    así ningún producto se vuelve a publicar por no constar que ya salió."""
    merged = dict(remote or {})
    merged.update({k: v for k, v in (local or {}).items() if k not in ("posts", "seen", "rotation", "summary_sent")})
    merged["x_drafts"] = sorted(set((remote or {}).get("x_drafts") or []) | set((local or {}).get("x_drafts") or []))[-50:]

    def key(post: dict):
        return (str(post.get("chat")), post.get("message_id")) if post.get("message_id") else \
            ("sin-mensaje", post.get("asin"), post.get("t"))

    posts: dict = {}
    for post in list((remote or {}).get("posts") or []) + list((local or {}).get("posts") or []):
        old = posts.get(key(post))
        if old is None:
            posts[key(post)] = dict(post)
            continue
        combined = {**old, **post}
        for field in ("ended", "checked"):  # lo que una de las dos ya sabe no se olvida
            values = [x.get(field) for x in (old, post) if x.get(field)]
            if values:
                combined[field] = max(values)
        # 30/11/2026: la imagen del post se ha podido cambiar después (marca nueva); gana la más reciente
        newest = max((old, post), key=lambda x: x.get("vista_t") or 0)
        if newest.get("vista_t"):
            combined["vista_previa"], combined["vista_t"] = newest.get("vista_previa"), newest["vista_t"]
        posts[key(post)] = combined
    merged["posts"] = sorted(posts.values(), key=lambda post: post.get("t") or 0)
    seen = dict((remote or {}).get("seen") or {})
    for item_id, entry in ((local or {}).get("seen") or {}).items():
        if (entry.get("t") or 0) >= ((seen.get(item_id) or {}).get("t") or 0):
            seen[item_id] = entry
    merged["seen"] = seen
    merged["rotation"] = max(int((local or {}).get("rotation") or 0), int((remote or {}).get("rotation") or 0))
    sent = [x for x in ((local or {}).get("summary_sent"), (remote or {}).get("summary_sent")) if x]
    if sent:
        merged["summary_sent"] = max(sent)
    if (local or {}).get("whatsapp") or (remote or {}).get("whatsapp"):
        import whatsapp  # cupo del plan gratis de Whapi: que dos ejecuciones a la vez no lo descuenten de menos
        merged["whatsapp"] = whatsapp.merge((local or {}).get("whatsapp"), (remote or {}).get("whatsapp"))
    return merged


def admin_chat_id(state: dict, rules: dict | None = None, tg=None, log=print) -> int | None:
    """Tu chat privado con el bot. Con admin_username en config.json se busca por tu @usuario:
    en la memoria de esta pasada, en la del escáner premium o en los mensajes pendientes del bot.
    Leer los mensajes pendientes sin offset no los marca como leídos, así que no molesta al escáner.
    Con el secreto ADMIN_CHAT_ID en GitHub se usa ese y no se guarda en la memoria (repo público)."""
    if privado.admin_id():
        return privado.admin_id()
    username = str((rules or {}).get("admin_username") or "").lstrip("@").lower()
    if not username:
        admin = state.get("admin_chat_id") or load_json(PREMIUM_STATE, {}).get("admin_chat_id")
        return int(admin) if admin else None
    known = (state.get("private_chats") or {}).get(username) or \
        (load_json(PREMIUM_STATE, {}).get("private_chats") or {}).get(username)
    if not known and tg is not None:
        try:
            for upd in tg.call("getUpdates", {"timeout": 0, "allowed_updates": scanner.ALLOWED_UPDATES}):
                chat = (upd.get("message") or {}).get("chat") or {}
                if chat.get("type") == "private" and str(chat.get("username") or "").lower() == username:
                    known = chat["id"]
        except RuntimeError as exc:
            log(f"  No he podido leer los mensajes del bot ({exc})")
    if known:
        state.setdefault("private_chats", {})[username] = int(known)
        return int(known)
    return None


def euro(amount: float) -> str:
    return f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def fold(text: str) -> str:
    return (text or "").lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))


def http_get(url: str, timeout: int = 20) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "es-ES,es;q=0.9"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def asin_from_jl(jl_id: str, opener=None) -> str | None:
    """Lee a qué ficha de Amazon apunta el botón de compra de Jimmyleaks, sin ir a Amazon."""
    opener = opener or urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(f"{JL}/p/{jl_id}/", headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(request, timeout=15):
            return None
    except urllib.error.HTTPError as exc:
        location = exc.headers.get("Location") if exc.headers else ""
    except (urllib.error.URLError, TimeoutError):
        return None
    return parse_asin(location or "")


def parse_asin(location: str) -> str | None:
    match = re.match(r"https?://(?:www\.)?amazon\.es/(?:[^/?#]+/)?(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?#]|$)", location)
    return match.group(1) if match else None


# ------------------------------------------------------------------ historial

def daily_prices(points: list, first: date, last: date) -> dict[date, float]:
    """Precio de cada día entre first y last, a partir de los cambios del historial."""
    parsed = []
    for raw_day, price in points or []:
        try:
            parsed.append((date.fromisoformat(str(raw_day)[:10]), float(price)))
        except (TypeError, ValueError):
            continue
    parsed.sort()
    days: dict[date, float] = {}
    if not parsed:
        return days
    current = None
    idx = 0
    day = first
    while idx < len(parsed) and parsed[idx][0] <= first:
        current = parsed[idx][1]
        idx += 1
    while day <= last:
        while idx < len(parsed) and parsed[idx][0] <= day:
            current = parsed[idx][1]
            idx += 1
        if current is not None:
            days[day] = current
        day += timedelta(days=1)
    return days


def amazon_series(series: list) -> list:
    for entry in series or []:
        if "amazon.es" in str(entry.get("flag") or "").lower() or str(entry.get("label") or "").lower() == "amazon es":
            return entry.get("points") or []
    return []


def history_reference(points: list, price: float, today: date) -> dict:
    """Precio habitual (mediana diaria de los 90 días anteriores a la bajada) y mínimo de los 30 previos."""
    ordered = sorted((str(d)[:10], float(p)) for d, p in points or [] if p)
    if not ordered:
        return {"ok": False, "why": "sin historial"}
    # La bajada actual empieza en el primer punto, desde el final, cuyo precio ya es el de ahora.
    drop_start = None
    for raw_day, value in reversed(ordered):
        if abs(value - price) <= max(0.01, price * 0.01):
            drop_start = date.fromisoformat(raw_day)
            continue
        break
    drop_start = drop_start or today
    before_end = drop_start - timedelta(days=1)
    window = daily_prices(points, drop_start - timedelta(days=90), before_end)
    last30 = [v for d, v in window.items() if d >= drop_start - timedelta(days=30)]
    if not window:
        return {"ok": False, "why": "sin historial antes de la bajada"}
    return {
        "ok": True,
        "reference": round(statistics.median(window.values()), 2),
        "min_30": min(last30) if last30 else None,
        "days": len(window),
        "drop_start": drop_start.isoformat(),
        "drop_age_days": (today - drop_start).days,
    }


# ------------------------------------------------------------------ evaluación

def discount_pct(price: float, reference: float | None) -> float:
    if not reference or reference <= price:
        return 0.0
    return (reference - price) / reference * 100


def title_head(title: str) -> str:
    """Marca, modelo y tipo de producto: el título hasta la primera coma (o barra) tras 25 caracteres."""
    cut = len(title)
    for mark in (",", " | ", " – ", " — "):
        at = title.find(mark, 25)
        if at != -1:
            cut = min(cut, at)
    return title[:min(cut, 90)]


# Productos que Amazon Afiliados excluye en los sitios de la UE (Políticas del Programa, Lista de Productos,
# 3(c)): leche de fórmula, bebidas alcohólicas, tabaco y cigarrillos electrónicos (y productos relacionados).
# Nunca salen en el canal, ni con "relajado" ni a mano. Las excepciones evitan falsos positivos
# (copas de vino, sacacorchos, una nevera para cervezas...).
EXCLUIDOS_UE = [
    # alcohol
    "cerveza", "cervezas", "vino", "vinos", "vino tinto", "vino blanco", "cava", "champagne", "champán",
    "champan", "sidra", "vermut", "vermouth", "whisky", "whiskey", "bourbon", "ginebra", "gin", "ron",
    "vodka", "tequila", "mezcal", "brandy", "coñac", "cognac", "licor", "licores", "orujo", "pacharán",
    "pacharan", "sake", "sangría", "sangria", "aguardiente", "absenta", "jägermeister",
    "jagermeister", "baileys", "bebida alcohólica", "bebidas alcohólicas", "lambrusco",
    "albariño", "verdejo", "moscatel", "oporto", "manzanilla de sanlúcar", "hard seltzer",
    # leche de fórmula
    "leche de fórmula", "leche de formula", "fórmula infantil", "formula infantil", "leche infantil",
    "leche de inicio", "leche de continuación", "leche de continuacion", "leche de crecimiento",
    "preparado lácteo infantil", "leche en polvo para bebés", "leche en polvo bebé",
    # tabaco y cigarrillos electrónicos
    "tabaco", "cigarrillo", "cigarrillos", "cigarro", "cigarros", "cigarrillo electrónico",
    "cigarrillos electrónicos", "vaper", "vapers", "vape", "vapeo", "e-liquid", "eliquid", "e-líquido",
    "líquido para vapear", "liquido para vapear", "pod desechable", "pods desechables", "shisha", "cachimba",
    "narguile", "hookah", "papel de liar", "papelillos", "boquillas de liar", "picadura", "nicotina",
    "iqos", "heets", "terea",
]
EXCLUIDOS_UE_EXCEPCIONES = [
    "copa", "copas", "vaso", "vasos", "jarra", "jarras", "decantador", "sacacorchos", "abridor",
    "abrebotellas", "descorchador", "vinoteca", "enfriador", "cubitera", "aireador", "tapón", "tapones",
    "botellero", "nevera", "frigorífico", "dispensador", "grifo", "barril vacío", "kit de elaboración",
    "cava de vino", "cava para vinos", "armario", "vinagre", "camiseta", "sudadera", "taza", "libro", "puzzle", "juego de mesa", "vinilo",
]


def excluido_amazon(title: str) -> str:
    """La palabra que lo hace un Producto Excluido de Amazon Afiliados en la UE, o ''."""
    folded = fold(title)
    has = lambda word: re.search(rf"\b{re.escape(fold(word))}\b", folded) is not None
    if any(has(word) for word in EXCLUIDOS_UE_EXCEPCIONES):
        return ""
    return next((word for word in EXCLUIDOS_UE if has(word)), "")


def foco_activo(rules: dict, now: datetime | None = None) -> dict:
    """El foco del día ("foco" en config.json) si sigue vigente, o {}.

    Mientras dura, el canal solo saca las categorías de "solo_categorias" (p. ej. tech y hogar) y
    nada de "cualquier categoría" (ropa, complementos…). Caduca solo al pasar "hasta"."""
    foco = rules.get("foco") or {}
    if not foco.get("solo_categorias"):
        return {}
    until = str(foco.get("hasta") or "").strip()
    if until:
        try:
            limit = datetime.fromisoformat(until)
        except ValueError:
            return {}
        if limit.tzinfo is None:
            limit = limit.replace(tzinfo=MADRID)
        if (now or datetime.now(MADRID)) > limit:
            return {}
    return foco


def interest(title: str, rules: dict, now: datetime | None = None) -> dict:
    """Interés con el foco del día aplicado: fuera del foco cuenta como bloqueado."""
    taste = interest_base(title, rules)
    foco = foco_activo(rules, now)
    if foco and not taste["blocked"] and taste["label"] not in set(foco["solo_categorias"]):
        taste = {"score": 0, "label": "", "blocked": f"fuera del foco de hoy ({taste['label'] or 'sin categoría top'})"}
    return taste


def interest_base(title: str, rules: dict) -> dict:
    """Interés del producto para el público general: {'score', 'label', 'blocked'}.

    Lo bloqueado (consumibles, tornillería, papelería, ropa interior…) nunca sale. Lo que más se compra
    online (móviles, aspiradoras, cafeteras, electrodomésticos, muebles…) puntúa más y sale antes.
    La categoría se decide por el arranque del título (qué es el producto). Si la palabra clave solo
    aparece en la descripción ('apto para lavavajillas', 'carga tu móvil'), cuenta como categoría normal
    y nunca como estrella: así una cubertería no sale con los cortes de un electrodoméstico."""
    conf = rules.get("interest") or {}

    def matcher(text: str):
        folded = fold(text)
        return lambda word: re.search(rf"\b{re.escape(fold(word))}\b", folded) is not None

    has = matcher(title)
    excluded = excluido_amazon(title)
    if excluded:
        return {"score": 0, "label": "", "blocked": f"excluido por Amazon: {excluded}"}
    import vetados
    veto = vetados.vetado(title)
    if veto:  # 25/11/2026: nada de Funko en ningún canal
        return {"score": 0, "label": "", "blocked": veto}
    for word in list(conf.get("block") or []) + list(rules.get("block_keywords") or []):
        if has(word):
            return {"score": 0, "label": "", "blocked": word}

    def best_in(check) -> dict:
        best = {"score": 0, "label": "", "blocked": ""}
        for tier in conf.get("tiers") or []:
            # 'not_if': palabras que sacan el producto de esa categoría (detergente para lavadora ≠ lavadora).
            if any(check(word) for word in tier.get("not_if") or []):
                continue
            if tier.get("score", 0) > best["score"] and any(check(word) for word in tier.get("keywords") or []):
                best = {"score": int(tier["score"]), "label": tier.get("label") or "", "blocked": "",
                        "min_discount": tier.get("min_discount")}
        return best

    head = best_in(matcher(title_head(title)))
    if head["score"]:
        return head
    full = best_in(has)
    if full["score"]:
        full["score"] = min(full["score"], int(conf.get("description_max_score", 85)))
        full["min_discount"] = None
    return full


def deal_rank(deal: dict, tastes: dict | None = None) -> float:
    """Orden de publicación: sobre todo el descuento, luego el interés y los euros ahorrados (con tope).

    Con `tastes` (lo que Enrique publica a mano), lo que se parece a sus chollos sube puestos."""
    saved = max(0.0, float(deal.get("reference") or 0) - float(deal.get("price") or 0))
    base = 0.25 * float(deal.get("interest") or 0) + 2 * float(deal.get("discount") or 0) + min(saved, 200.0) / 10
    return base + taste_bonus(deal, tastes)


# ------------------------------------------------------------------ lo que le gusta a Enrique (11/11/2026)
# «Aprende de los chollos que voy pidiendo yo, que son los que molan»: sus posts a mano (/chollo-free,
# caza-chollos) marcan qué tipos de producto y qué marcas quiere ver. El bot los busca más en Amazon y,
# entre dos chollos parecidos, saca antes el que se parece a los suyos. Nunca se salta las reglas de calidad.
BUSQUEDA_TIPO = {"movil": "smartphone", "teclado y raton": "teclado", "camara": "cámara", "cuidado del pelo": "secador"}
TIPOS_GENERICOS = {"salud", "limpieza", "cosmetica", "ropa", "suplementos", "bebidas", "mascotas", "juguete", "bebe"}


def known_brand(title: str, rules: dict) -> str:
    """Marca conocida en el arranque del título ('Frigorífico Combi Samsung…' → 'samsung')."""
    head = fold(title_head(title or ""))
    best, best_at = "", len(head) + 1
    for name in rules.get("trusted_brands") or []:
        found = re.search(r"(?<![a-z0-9])" + re.escape(fold(name)) + r"(?![a-z0-9])", head)
        if found and found.start() < best_at:
            best, best_at = fold(name), found.start()
    return best


def taste_profile(state: dict, rules: dict, now: datetime) -> dict:
    """Tipos de producto y marcas de los posts a mano de los últimos «dias» días, con cuántas veces."""
    conf = rules.get("gustos") or {}
    community = community_profile(state, rules, now)
    if conf.get("enabled") is False:
        return {"community": community} if community else {}
    days = float(conf.get("dias", 60))
    kinds: dict[str, int] = {}
    brands: dict[str, int] = {}
    searches: list[str] = []
    for post in reversed(state.get("posts") or []):
        if not post.get("manual") or now.timestamp() - (post.get("t") or 0) > days * 86400:
            continue
        title = post.get("title") or ""
        kind = product_kind(title)
        brand = fold(str(post.get("brand") or "")) or known_brand(title, rules)
        if kind:
            kinds[kind] = kinds.get(kind, 0) + 1
        if brand:
            brands[brand] = brands.get(brand, 0) + 1
        word = "" if kind in TIPOS_GENERICOS else BUSQUEDA_TIPO.get(kind, kind)
        query = " ".join(w for w in (word, brand) if w)
        if query and (kind not in TIPOS_GENERICOS or brand) and query not in searches:
            searches.append(query)
    if community:
        # Lo que la comunidad vota a favor también se busca en Amazon, detrás de lo tuyo y dentro del mismo tope.
        import votos
        liked = sorted(((votos.net_score(t, community.get("min", 3)), k) for k, t in (community.get("kinds") or {}).items()),
                       reverse=True)
        for score, kind in liked:
            word = BUSQUEDA_TIPO.get(kind, kind)
            if score >= 0.3 and kind not in TIPOS_GENERICOS and word not in searches:
                searches.append(word)
    return {"kinds": kinds, "brands": brands, "searches": searches[: int(conf.get("max_busquedas", 12))],
            "community": community}


# ------------------------------------------------------------------ lo que le gusta a la comunidad (17/11/2026)
# Los 👍/👎 de los posts del free (votos.py). Tipos de producto y marcas con saldo positivo suben en el orden de
# publicación; los que la comunidad vota en contra bajan. Hacen falta unos cuantos votos (min_votos) para que
# cuente, y nunca se salta una regla de calidad ni deja de publicar un chollo bueno: solo cambia el orden.
# Config: amazon_channel.votos = {"enabled", "dias", "min_votos", "peso_tipo", "peso_marca"}.
def community_profile(state: dict, rules: dict, now: datetime) -> dict:
    import votos
    conf = rules.get("votos") or {}
    if conf.get("enabled") is False:
        return {}
    tastes = votos.community_tastes(
        votos.load_store().get("votos"), state.get("posts") or [], now.timestamp(), product_kind,
        lambda post: fold(str(post.get("brand") or "")) or known_brand(post.get("title") or "", rules),
        days=float(conf.get("dias", 90)), chat=str(rules.get("chat_id") or "@cazachollos_com"))
    if not tastes["kinds"] and not tastes["brands"]:
        return {}
    return {**tastes, "min": int(conf.get("min_votos", 3)),
            "w_kind": float(conf.get("peso_tipo", 15)), "w_brand": float(conf.get("peso_marca", 10))}


def taste_bonus(deal: dict, tastes: dict | None) -> float:
    if not tastes:
        return 0.0
    kind = product_kind(deal.get("title") or "")
    brand = fold(str(deal.get("brand") or ""))
    bonus = 6.0 * min(int((tastes.get("kinds") or {}).get(kind, 0)), 3) if kind else 0.0
    bonus += 5.0 * min(int((tastes.get("brands") or {}).get(brand, 0)), 2) if brand else 0.0
    community = tastes.get("community") or {}
    if community:
        import votos
        least = int(community.get("min", 3))
        if kind:
            bonus += float(community.get("w_kind", 15)) * votos.net_score((community.get("kinds") or {}).get(kind), least)
        if brand:
            bonus += float(community.get("w_brand", 10)) * votos.net_score((community.get("brands") or {}).get(brand), least)
    return bonus


def evaluate(item: dict, detail: dict, rules: dict, now: datetime, relaxed: bool = False) -> tuple[str, dict]:
    """Motivo de descarte (o '') y los datos del chollo ya calculados."""
    title = detail.get("name") or item.get("title") or ""
    price = detail.get("price")
    if not title:
        return "sin título", {}
    if price is None:
        return "sin precio en la ficha", {}
    if item.get("price") is not None and abs(float(item["price"]) - float(price)) > 0.009:
        return f"el listado ({item['price']}) y la ficha ({price}) no coinciden", {}
    age = (now.timestamp() - int(item.get("ts") or 0)) / 60
    if not item.get("ts") or age > float(rules["max_price_age_minutes"]):
        return f"precio visto hace {age:.0f} min (máximo {rules['max_price_age_minutes']})", {}
    if not detail.get("in_stock"):
        return "sin stock", {}
    if price < float(rules["min_price_eur"]) or price > float(rules["max_price_eur"]):
        return f"precio fuera de rango ({price} €)", {}
    hist = history_reference(amazon_series(detail.get("series")), float(price), now.astimezone(MADRID).date())
    if not hist.get("ok"):
        return hist.get("why", "sin historial"), {}
    if hist["days"] < int(rules["min_history_days"]):
        return f"poco historial ({hist['days']} días)", {}
    reference = hist.get("min_30")
    if not reference:
        return "sin precios de los 30 días anteriores", {}
    drop_30 = discount_pct(float(price), reference)
    pct, ref_kind = drop_30, ""
    median_90 = hist.get("reference")
    if rules.get("use_media90") and median_90:
        # El mejor descuento real: frente al mínimo de 30 días o frente a la media de 90 días. La media solo
        # cuenta si además ha bajado de verdad ahora (min_real_drop_pct frente al mínimo de 30 días).
        drop_90 = discount_pct(float(price), float(median_90))
        # Y solo si en los 30 días anteriores estuvo cerca de esa media: si ya estuvo mucho más barato
        # (como el Lefant a 799,99 € tras meses a 1.299,99 €), la media exageraría y se queda el mínimo de 30.
        gap = discount_pct(float(reference), float(median_90))
        if (drop_90 > drop_30 + 1e-9 and drop_30 + 1e-9 >= float(rules.get("min_real_drop_pct") or 0)
                and gap <= float(rules.get("media90_max_gap_pct", 15)) + 1e-9):
            pct, ref_kind, reference = drop_90, "media90", float(median_90)
    ref_text = "su media de los 90 días" if ref_kind else "su mínimo de los 30 días anteriores"
    taste = interest(title, rules, now)
    if taste["blocked"]:
        return f"poco interés («{taste['blocked']}»)", {}
    low = detail.get("low")
    pvp_conf = rules.get("pvp") or {}
    pvp = float(item.get("was") or 0)
    conf = rules.get("interest") or {}
    # PVP recomendado (el precio tachado del listado) como titular, si es coherente con lo que se ha pagado
    # de verdad (no más de max_ratio_median90 veces la media de 90 días) y si ahora hay una bajada real.
    use_pvp = bool(pvp_conf.get("enabled") and pvp > float(price) + 0.009 and median_90
                   and pvp <= float(pvp_conf.get("max_ratio_median90", 2.5)) * float(median_90) + 1e-9)
    if use_pvp:
        floor = float(pvp_conf.get("min_real_drop_relaxed" if relaxed else "min_real_drop", 10))
        if drop_30 + 1e-9 < floor:
            return (f"solo -{drop_30:.0f}% de bajada real frente a su mínimo de los 30 días anteriores "
                    f"({euro(hist['min_30'])})"), {}
        kind = "top" if taste["score"] > 0 and taste.get("min_discount") else ("tier" if taste["score"] > 0 else "any")
        needed = float(pvp_conf.get(("relaxed_" if relaxed else "") + kind, 101))
        pct, ref_kind, reference = discount_pct(float(price), pvp), "pvp", pvp
        if pct + 1e-9 < needed:
            return f"solo -{pct:.0f}% frente a su PVP recomendado ({euro(pvp)})", {}
        any_price = float(conf.get("any_category_min_price_eur", 0))
        if kind == "any" and price < any_price:
            return f"categoría de poco interés (fuera de las top solo desde {any_price:.0f} €)", {}
    else:
        needed = float(taste.get("min_discount") or rules["min_discount_pct"])
        if relaxed and taste["score"] > 0:
            # Sin publicar desde hace rato: se admite la mejor rebaja real de las categorías top, algo menor.
            top = taste["score"] >= 90
            needed = min(needed, float(rules.get("fallback_min_discount_top" if top else "fallback_min_discount") or needed))
        at_low = bool(low and float(price) <= float(low) + 0.009)
        if at_low and taste["score"] >= 90 and rules.get("historical_low_min_discount"):
            # En su precio más bajo de siempre y de lo que más se compra: vale con una rebaja real algo menor.
            needed = min(needed, float(rules["historical_low_min_discount"]))
        if pct + 1e-9 < needed:
            return f"solo -{pct:.0f}% frente a {ref_text} ({euro(reference)})", {}
    if (drop_30 if ref_kind == "pvp" else pct) > float(rules["max_discount_pct"]):
        return f"descuento sospechoso (-{(drop_30 if ref_kind == 'pvp' else pct):.0f}%)", {}
    if hist["drop_age_days"] > int(rules["max_drop_age_days"]):
        return f"lleva {hist['drop_age_days']} días a este precio", {}
    rating, reviews = detail.get("rating"), detail.get("reviews")
    if rating is None or reviews is None:
        return "sin valoraciones", {}
    if rating + 1e-9 < float(rules["min_rating"]):
        return f"valoración baja ({rating})", {}
    if reviews < int(rules["min_reviews"]):
        return f"pocas opiniones ({reviews})", {}
    if taste["score"] <= 0 and conf.get("tiers") and ref_kind != "pvp":
        any_pct = float(conf.get("any_category_min_discount", 101))
        if relaxed and conf.get("any_category_fallback_min_discount") is not None:
            any_pct = min(any_pct, float(conf["any_category_fallback_min_discount"]))
        any_price = float(conf.get("any_category_min_price_eur", 0))
        if pct + 1e-9 < any_pct or price < any_price:
            return (f"categoría de poco interés (fuera de las top solo sale con -{any_pct:.0f}% "
                    f"y desde {any_price:.0f} €)"), {}
    if not detail.get("image"):
        return "sin foto", {}
    return "", {
        "jl_id": item["id"], "title": title, "price": float(price), "reference": reference,
        "median_90": hist["reference"],
        "discount": pct, "ref_kind": ref_kind, "drop_30": drop_30, "min_30": hist["min_30"], "historical_low": bool(low and price <= low + 0.009), "rating": rating,
        "reviews": reviews, "image": detail["image"], "seen_ts": int(item["ts"]), "brand": item.get("brand") or "",
        "interest": taste["score"], "interest_label": taste["label"],
    }


def evaluate_listing(item: dict, detail: dict, rules: dict, now: datetime, relaxed: bool = False) -> tuple[str, dict]:
    """Modo temporal (10/11/2026): jimmyleaks quitó de la ficha el historial, el stock y las valoraciones.

    Sin historial no se puede comprobar la bajada real, así que se va a lo seguro: solo categorías top,
    descuento grande frente al PVP tachado del listado y tope para PVP inflados. La API de Amazon (si
    responde) confirma precio y stock justo antes de publicar."""
    conf = rules.get("modo_listado") or {}
    title = item.get("title") or detail.get("name") or ""
    price, was = item.get("price"), float(item.get("was") or 0)
    if not title:
        return "sin título", {}
    if price is None:
        return "sin precio en el listado", {}
    page = detail.get("page_price")
    if page is not None and abs(float(page) - float(price)) > 0.009:
        return f"el listado ({price}) y la ficha ({page}) no coinciden", {}
    age = (now.timestamp() - int(item.get("ts") or 0)) / 60
    if not item.get("ts") or age > float(rules["max_price_age_minutes"]):
        return f"precio visto hace {age:.0f} min (máximo {rules['max_price_age_minutes']})", {}
    if price < float(rules["min_price_eur"]) or price > float(rules["max_price_eur"]):
        return f"precio fuera de rango ({price} €)", {}
    taste = interest(title, rules, now)
    if taste["blocked"]:
        return f"poco interés («{taste['blocked']}»)", {}
    top = bool(taste["score"] > 0 and taste.get("min_discount"))
    if was <= float(price) + 0.009:
        return "sin PVP tachado" if top or relaxed else "modo listado: solo categorías top", {}
    pct = discount_pct(float(price), was)
    listed = taste["score"] > 0 and conf.get("listed_min_discount") is not None
    if not top and listed and pct + 1e-9 >= float(conf["listed_min_discount"]):
        # 11/11/2026: más variedad (relojes, cocina, herramientas, perfumes de marca...): las categorías de la
        # lista que no son top también salen, pero solo con descuento grande.
        pass
    elif not top:
        # Sin publicar desde hace rato (10/11/2026): fuera de las top también sale si el descuento es muy grande.
        any_pct = conf.get("relaxed_any_category_min_discount")
        if not (relaxed and any_pct is not None and pct + 1e-9 >= float(any_pct)):
            return "modo listado: solo categorías top", {}
    needed = float(conf.get("min_discount", 50))
    if relaxed and top and conf.get("relaxed_min_discount") is not None:
        needed = min(needed, float(conf["relaxed_min_discount"]))
    if pct + 1e-9 < needed:
        return f"modo listado: solo -{pct:.0f}% frente a su PVP ({euro(was)})", {}
    if pct > float(conf.get("max_discount", 85)) + 1e-9:
        return f"modo listado: -{pct:.0f}% parece un PVP inflado", {}
    image = item.get("image") or detail.get("image")
    if not image:
        return "sin foto", {}
    return "", {
        "jl_id": item["id"], "title": title, "price": float(price), "reference": was, "median_90": None,
        "discount": pct, "ref_kind": "pvp", "drop_30": None, "min_30": None, "historical_low": False,
        "rating": None, "reviews": None, "image": full_size(image), "seen_ts": int(item["ts"]),
        "brand": item.get("brand") or "", "interest": taste["score"], "interest_label": taste["label"],
        "modo_listado": True,
    }


def evaluate_amazon(item: dict, rules: dict, now: datetime, relaxed: bool = False) -> tuple[str, dict]:
    """Chollos sacados de la API de Amazon (12/11/2026: el free deja Jimmyleaks, que bloquea al bot).

    Amazon da su propio precio de referencia honesto: el «precio más bajo de los últimos 30 días» (lo que
    obliga la normativa europea para tachar un precio) o el precio mediano de los últimos 90 días. Con esa
    referencia se aplican las mismas reglas de bajada real que con el historial de Jimmyleaks (top -25 %,
    resto -30 %, cualquier categoría -40 %...). Con el precio mediano o el PVP, solo marcas de confianza (el
    mínimo de 30 días no se puede inflar); con el PVP, además, los mínimos del PVP. Precio y stock se reconfirman con la API antes de enviar."""
    conf = rules.get("api_reglas") or {}
    title = item.get("title") or ""
    price, was = item.get("price"), float(item.get("was") or 0)
    if not title:
        return "sin título", {}
    if price is None:
        return "sin precio", {}
    price = float(price)
    age = (now.timestamp() - int(item.get("ts") or 0)) / 60
    if not item.get("ts") or age > float(rules["max_price_age_minutes"]):
        return f"precio visto hace {age:.0f} min (máximo {rules['max_price_age_minutes']})", {}
    if price < float(rules["min_price_eur"]) or price > float(rules["max_price_eur"]):
        return f"precio fuera de rango ({price} €)", {}
    if was <= price + 0.009:
        return "Amazon no marca precio anterior", {}
    taste = interest(title, rules, now)
    if taste["blocked"]:
        return f"poco interés («{taste['blocked']}»)", {}
    if not item.get("image"):
        return "sin foto", {}
    basis = str(item.get("basis_type") or "").upper()
    if conf.get("solo_marca", True) and not item.get("brand_ok") and basis not in ("LOWEST_PRICE", "LOWEST_PRICE_STRIKETHROUGH"):
        # 10/11/2026: los vendedores sin marca conocida inflan tanto el PVP como el precio mediano. El mínimo de
        # los 30 días no se puede inflar sin tenerlo caro un mes entero: con esa referencia vale cualquier marca.
        return f"marca poco conocida ({item.get('brand') or 'sin marca'}): su precio anterior no es fiable", {}
    pct = discount_pct(price, was)
    kind = "top" if taste["score"] > 0 and taste.get("min_discount") else ("tier" if taste["score"] > 0 else "any")
    icon = rules.get("interest") or {}
    drop_30 = min_30 = median_90 = None
    if basis in ("LOWEST_PRICE", "LOWEST_PRICE_STRIKETHROUGH", "WAS_PRICE"):
        if basis == "WAS_PRICE":
            ref_kind, median_90, ref_text = "media90", was, "su precio mediano de los 90 días"
        else:
            ref_kind, min_30, drop_30, ref_text = "", was, pct, "su mínimo de los 30 días anteriores"
        if kind == "any":
            needed = float(icon.get("any_category_min_discount", 101))
            if relaxed and icon.get("any_category_fallback_min_discount") is not None:
                needed = min(needed, float(icon["any_category_fallback_min_discount"]))
            any_price = float(icon.get("any_category_min_price_eur", 0))
            if price < any_price:
                return f"categoría de poco interés (fuera de las top solo desde {any_price:.0f} €)", {}
        else:
            needed = float(taste.get("min_discount") or rules["min_discount_pct"])
            if relaxed:
                top = taste["score"] >= 90
                needed = min(needed, float(rules.get("fallback_min_discount_top" if top else "fallback_min_discount") or needed))
        if pct + 1e-9 < needed:
            return f"solo -{pct:.0f}% frente a {ref_text} ({euro(was)})", {}
        if pct > float(rules["max_discount_pct"]) + 1e-9:
            return f"descuento sospechoso (-{pct:.0f}%)", {}
    else:
        pvp_conf = rules.get("pvp") or {}
        needed = float(pvp_conf.get(("relaxed_" if relaxed else "") + kind, 101))
        if pct + 1e-9 < needed:
            return f"solo -{pct:.0f}% frente a su PVP recomendado ({euro(was)})", {}
        top_pct = float((rules.get("modo_listado") or {}).get("max_discount", 85))
        if pct > top_pct + 1e-9:
            return f"-{pct:.0f}% parece un PVP inflado", {}
        ref_kind = "pvp"
    return "", {
        "jl_id": item["id"], "title": title, "price": price, "reference": was, "median_90": median_90,
        "discount": pct, "ref_kind": ref_kind, "drop_30": drop_30, "min_30": min_30, "historical_low": False,
        "rating": None, "reviews": None, "image": full_size(item["image"]), "seen_ts": int(item["ts"]),
        "brand": item.get("brand") or "", "interest": taste["score"], "interest_label": taste["label"],
        "modo_listado": True,
    }


# ------------------------------------------------------------------ cupos

def in_quiet_hours(now: datetime, rules: dict) -> bool:
    start, end = rules.get("quiet_hours") or [1, 8]
    return start <= now.astimezone(MADRID).hour < end


def seconds_until_quiet_end(now: datetime, rules: dict) -> float:
    """Segundos que faltan para que acabe el silencio de hoy (0 si no estamos en silencio)."""
    if not in_quiet_hours(now, rules):
        return 0.0
    _, end = rules.get("quiet_hours") or [1, 8]
    local = now.astimezone(MADRID)
    wake = local.replace(hour=int(end), minute=0, second=0, microsecond=0)
    return max(0.0, (wake - local).total_seconds())


def day_closed(state: dict, now: datetime, rules: dict) -> bool:
    """El día se cierra con el resumen: desde close_time, o en cuanto se ha enviado, no salen más productos."""
    local = now.astimezone(MADRID)
    if state.get("summary_sent") == local.date().isoformat():
        return True
    close = str(rules.get("close_time") or "")
    if close:
        hour, minute = (int(x) for x in close.split(":"))
        if (local.hour, local.minute) >= (hour, minute):
            return True
    return False


def quota_reason(state: dict, now: datetime, rules: dict, already: int = 0) -> str:
    if in_quiet_hours(now, rules):
        return "horario de silencio"
    if day_closed(state, now, rules):
        return "día cerrado con el resumen"
    # Los posts manuales no cuentan para nada del automático: ni cupo del día, ni ritmo por hora, ni separación
    # entre posts (Enrique, 12/11/2026).
    # 30/11/2026: los del vigía de canales (espejo_free.py) tampoco: van aparte, con su propio ritmo.
    posts = [p for p in state.get("posts") or [] if not p.get("manual") and not p.get("espejo")]
    last_hour = [p for p in posts if (p.get("t") or 0) >= now.timestamp() - 3600]
    today = now.astimezone(MADRID).date()
    today_posts = [p for p in posts
                   if datetime.fromtimestamp(p.get("t") or 0, timezone.utc).astimezone(MADRID).date() == today]
    if len(last_hour) + already >= int(rules["max_per_hour"]):
        return "cupo de la hora cubierto"
    gap = float(rules.get("min_minutes_between_posts") or 0) * 60
    last = max([p.get("t") or 0 for p in posts] or [0])
    if gap and (already or now.timestamp() - last < gap):
        return f"menos de {gap / 60:.0f} min desde el último post"
    if len(today_posts) + already >= int(rules["max_per_day"]):
        return "cupo del día cubierto"
    return ""


# Medidas y specs que llevan letras y números pero no son un modelo (5L, 1450W, 128GB, IP68, USB3...).
_NO_MODELO = re.compile(
    r"^(\d+([.,]\d+)?(w|kw|l|ml|cl|gb|tb|mb|mah|pa|kpa|cm|mm|m|kg|g|gr|h|hz|khz|ms|v|mp|k|bar|uds|ud|"
    r"piezas|pzs|x\d+|p|in|pulgadas|ah|wh|lm|rpm|db|ghz|fps)|x\d+|ip\d+|usb\d*|hdmi\d*|wifi\d*|bt\d*|"
    r"bluetooth\d*|ddr\d*|pcie\d*|gen\d*|ios\d*|qi\d*|ps\d|\d+(\+\d+)+|\d+x\d+(x\d+)?)$")


def model_codes(title: str) -> set[str]:
    """Códigos de modelo del arranque del título ('Sony WH-CH720N…' → {'whch720n'}, 'Lefant M330…' → {'m330'}).

    11/11/2026: el mismo Sony WH-CH720N salió tres veces con ASIN distintos (otro color, otra ficha) porque
    los títulos empezaban distinto («SONY WH-CH720N Diadema…», «Sony WH-CH720N Bluetooth…»). El código de
    modelo es lo que de verdad identifica el producto, empiece como empiece el título."""
    words = fold(title_head(title or "")).replace("/", " ").split()[:8]
    codes = set()
    for word in words:
        token = re.sub(r"[^a-z0-9+]", "", word.replace("-", ""))
        if len(token) < 3 or _NO_MODELO.match(token):
            continue
        if re.search(r"[a-z]", token) and re.search(r"\d", token):
            codes.add(token)
    return codes


def same_product(title_a: str, title_b: str) -> bool:
    """Misma ficha con otro ASIN (otro color, pack o vendedor).

    Primero por código de modelo (WH-CH720N, M330, JEFR1229…): si comparten uno, es el mismo producto.
    Si no, el principio del título casi idéntico, que es donde Amazon pone marca y modelo; así 'Lefant M3 MAX'
    y 'Lefant M5 Pro' siguen siendo productos distintos y 'Qrevo S Pro Set (QV 35A)' en dos colores no."""
    if model_codes(title_a) & model_codes(title_b):
        return True
    a, b = fold(title_a)[:60], fold(title_b)[:60]
    if len(a) < 20 or len(b) < 20:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.93


def recently_posted(state: dict, asin: str, price: float, now: datetime, rules: dict, title: str = "") -> bool:
    """Ya salió hace poco (mismo ASIN, o el mismo producto con otra ficha) y no ha bajado lo bastante más."""
    window = float(rules["repost_after_days"]) * 86400
    for post in reversed(state.get("posts") or []):
        if now.timestamp() - (post.get("t") or 0) > window:
            break
        if post.get("asin") != asin and not (title and same_product(title, post.get("title") or "")):
            continue
        before = float(post.get("price") or 0)
        return ((before - price) / before * 100 if before else 0) < float(rules["repost_min_extra_drop_pct"])
    return False


# ------------------------------------------------------------------ variedad (11/11/2026)
# Dos monitores Lenovo Legion seguidos (o dos auriculares Sony en media hora) no aportan: el canal tiene
# que ir variando. Se mira el TIPO de producto (más fino que la categoría "Informática" o "TV y sonido"):
# si ya salió uno igual entre los últimos posts recientes, este espera en la cola a la siguiente pasada.
TIPOS_PRODUCTO = [
    ("robot aspirador", ["robot aspirador", "robot aspiradora", "robot fregasuelos", "robot friegasuelos",
                         "aspirador robot", "aspiradora robot", "roomba", "robovac"]),
    ("aspiradora", ["aspiradora", "aspirador", "escoba electrica"]),
    ("monitor", ["monitor"]),
    ("televisor", ["televisor", "television", "smart tv", "qled", "oled tv", "google tv", "google-tv", "bravia"]),
    ("auriculares", ["auriculares", "cascos", "earbuds", "headphones", "airpods"]),
    ("altavoz", ["altavoz", "altavoces", "barra de sonido", "soundbar"]),
    ("movil", ["smartphone", "movil", "telefono movil", "iphone"]),
    ("tablet", ["tablet", "ipad"]),
    ("portatil", ["portatil", "laptop", "macbook", "chromebook"]),
    ("reloj", ["smartwatch", "reloj inteligente", "pulsera de actividad", "apple watch", "reloj"]),
    ("teclado y raton", ["teclado", "raton"]),
    ("consola", ["consola", "ps5", "playstation 5", "nintendo switch", "xbox"]),
    ("mando", ["mando"]),
    ("camara", ["camara", "webcam", "videotimbre", "timbre inteligente"]),
    ("almacenamiento", ["ssd", "disco duro", "memoria usb", "pendrive", "tarjeta microsd", "tarjeta de memoria"]),
    ("router", ["router", "repetidor", "sistema mesh"]),
    ("impresora", ["impresora"]),
    ("cargador", ["cargador", "power bank", "powerbank", "bateria externa"]),
    ("soporte", ["soporte"]),
    ("freidora", ["freidora"]),
    ("cafetera", ["cafetera"]),
    ("microondas", ["microondas"]),
    ("robot de cocina", ["robot de cocina", "thermomix"]),
    ("batidora", ["batidora", "licuadora"]),
    ("menaje", ["sarten", "sartenes", "olla", "bateria de cocina", "cuchillo", "cuchillos"]),
    ("lavadora", ["lavadora", "secadora"]),
    ("frigorifico", ["frigorifico", "nevera", "congelador"]),
    ("lavavajillas", ["lavavajillas"]),
    ("climatizacion", ["ventilador", "calefactor", "radiador", "aire acondicionado", "deshumidificador",
                       "humidificador", "purificador"]),
    ("plancha", ["plancha de vapor", "centro de planchado", "plancha de ropa"]),
    ("cuidado del pelo", ["secador", "plancha de pelo", "rizador", "moldeador"]),
    ("afeitado", ["afeitadora", "recortadora", "depiladora", "maquina de cortar pelo"]),
    ("cepillo de dientes", ["cepillo de dientes", "cepillo electrico", "irrigador"]),
    ("iluminacion", ["lampara", "bombilla", "bombillas", "tira led", "flexo"]),
    ("descanso", ["colchon", "almohada", "canape", "somier", "topper"]),
    ("silla", ["silla", "sillon"]),
    ("mesa", ["mesa", "escritorio"]),
    ("patinete", ["patinete"]),
    ("bicicleta", ["bicicleta"]),
    ("herramientas", ["taladro", "atornillador", "amoladora", "sierra"]),
    ("calzado", ["zapatillas", "zapatilla", "botas"]),
    ("equipaje", ["mochila", "maleta"]),
    ("bebe", ["panales", "toallitas", "biberon", "biberones", "chupete", "chupetes"]),
    ("limpieza", ["detergente", "suavizante", "lavavajillas en capsulas", "capsulas de lavado", "desengrasante",
                  "quitagrasas", "limpiador", "papel higienico", "papel de cocina"]),
    ("perfume", ["eau de toilette", "eau de parfum", "perfume", "colonia"]),
    ("cosmetica", ["serum", "crema facial", "crema hidratante", "champu", "acondicionador", "mascarilla",
                   "acido salicilico", "salicylic acid", "niacinamida", "protector solar"]),
    ("ropa", ["jeans", "vaqueros", "pantalon", "pantalones", "shorts", "camiseta", "sudadera", "chaqueta",
              "abrigo", "gorro", "sombrero", "hat"]),
    ("suplementos", ["pre-entreno", "preentreno", "proteina", "whey", "creatina"]),
    ("salud", ["preservativos", "termometro", "tensiometro"]),
    ("bebidas", ["bebida energetica", "refresco", "monster energy", "agua mineral"]),
    ("mascotas", ["pienso", "comida para perros", "comida para gatos", "arena para gatos", "cama para perros",
                   "cama para gatos", "rascador"]),
    ("juguete", ["lego", "juguete", "muneca", "peluche", "puzzle"]),
]


def product_kind(title: str) -> str:
    """Tipo de producto por el arranque del título (marca, modelo y qué es): el término que antes aparece.

    'Lenovo Legion 24-10 Monitor Gaming' → monitor · 'Lefant M330 Pro Robot Aspirador' → robot aspirador.
    Se mira solo el arranque para no confundirse con la descripción ('compatible con monitor')."""
    head = fold(title_head(title or ""))
    best, best_at, best_word = "", len(head) + 1, ""
    for kind, words in TIPOS_PRODUCTO:
        for word in words:
            found = re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", head)
            # A igualdad de posición gana el término más largo ('robot aspirador' frente a 'robot').
            if found and (found.start() < best_at or (found.start() == best_at and len(word) > len(best_word))):
                best, best_at, best_word = kind, found.start(), word
    return best


def es_moda(title: str, rules: dict) -> bool:
    """Ropa, calzado y complementos (12/11/2026: el free se llenó de zapatillas y vaqueros de marca).

    Se mira el arranque del título: tipo de producto ropa o calzado, una palabra de moda ('camisa', 'bolso',
    'anillo', 'sneaker'...) o una marca de moda en un producto sin tipo o de reloj/equipaje
    ('Calvin Klein Reloj Analógico', 'Levi's 555 Relaxed'). Un smartwatch Huawei no es moda."""
    conf = rules.get("moda") or {}
    if not conf:
        return False
    head = fold(title_head(title or ""))
    kind = product_kind(title or "")
    if kind in set(conf.get("tipos") or []):
        return True

    def has(word: str) -> bool:
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(fold(word)) + r"(?![a-z0-9])", head))

    if any(has(w) for w in conf.get("excepciones") or []):
        return False
    if any(has(w) for w in conf.get("palabras") or []):
        return True
    return kind in set(conf.get("tipos_con_marca") or ["", "reloj", "equipaje"]) and \
        any(has(b) for b in conf.get("marcas") or [])


def moda_reason(deal: dict, rules: dict) -> str:
    """La moda solo sale con descuento muy grande: sus PVP tachados están inflados y siempre llegan al -50 %."""
    conf = rules.get("moda") or {}
    needed = conf.get("min_descuento")
    if needed is None or not es_moda(deal.get("title") or "", rules):
        return ""
    pct = float(deal.get("discount") or discount_pct(float(deal.get("price") or 0), deal.get("reference")))
    if pct + 1e-9 < float(needed):
        return f"moda: solo -{int(pct)}% (la ropa necesita -{float(needed):.0f}%)"
    return ""


def value_reason(deal: dict, rules: dict) -> str:
    """Filtro final de calidad (11/11/2026): que la gente vea un chollo de verdad, no morralla.

    - Al menos «min_saved_eur» € de ahorro (un champú de 12 € a -45 % no aporta).
    - Al menos «min_discount_any» % de descuento, venga de donde venga (también en modo sin silencios)."""
    conf = rules.get("calidad") or {}
    price, ref = float(deal.get("price") or 0), float(deal.get("reference") or 0)
    saved = ref - price if ref > price else 0.0
    min_saved = float(conf.get("min_saved_eur", 0))
    if min_saved and saved + 1e-9 < min_saved:
        return f"calidad: solo {euro(saved)} de ahorro (mínimo {euro(min_saved)})"
    min_pct = float(conf.get("min_discount_any", 0))
    pct = float(deal.get("discount") or discount_pct(price, ref))
    if min_pct and pct + 1e-9 < min_pct:
        return f"calidad: solo -{int(pct)}% (mínimo -{min_pct:.0f}%)"
    return moda_reason(deal, rules)


def brand_of(post: dict) -> str:
    """Marca de un post o chollo: la que da Amazon y, en los posts antiguos que no la guardaban, la primera
    palabra del título si es una marca (sin cifras: 'WH-CH720N' no es una marca)."""
    brand = fold(str(post.get("brand") or "")).strip()
    if brand:
        return brand
    first = (fold(post.get("title") or "").split() or [""])[0].strip(",.-|")
    return first if len(first) >= 3 and first.isalpha() else ""


def brand_group(post: dict, rules: dict) -> str:
    """Grupo de marcas que cuentan como una sola (17/11/2026: el free se llenó de Ring, Echo, Fire TV y Kindle;
    son marcas distintas para Amazon pero para la gente es «otra vez lo de Amazon»)."""
    groups = (rules.get("variedad") or {}).get("grupos_marca") or {}
    brand = brand_of(post)
    head = fold(title_head(post.get("title") or ""))
    if "amazon basics" in brand or "amazon basics" in head:
        return ""  # pilas, cables, enchufes genéricos: no es «lo de Amazon» que satura
    for name, words in groups.items():
        for word in words:
            w = fold(word)
            if brand == w or re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", head):
                return name
    return ""


def group_reason(state: dict, deal: dict, now: datetime, rules: dict, last_resort: bool = False) -> str:
    """Tope por grupo de marcas: vale también con la hora garantizada (manuales aparte)."""
    conf = rules.get("variedad") or {}
    group = brand_group(deal, rules)
    if not group:
        return ""
    posts = [p for p in state.get("posts") or [] if not p.get("manual")]
    today = now.astimezone(MADRID).date()
    day_max = int((conf.get("grupo_dia_max") or {}).get(group, 0))
    if day_max > 0:
        same = sum(1 for p in posts if datetime.fromtimestamp(p.get("t") or 0, MADRID).date() == today
                   and brand_group(p, rules) == group)
        if same >= day_max:
            return f"variedad: hoy ya han salido {same} productos de {group.title()} (máx. {day_max} al día)"
    hours = float((conf.get("grupo_horas") or {}).get(group, 0))
    if hours > 0 and not last_resort:
        for post in reversed(posts):
            ago = now.timestamp() - (post.get("t") or 0)
            if ago >= hours * 3600:
                break
            if brand_group(post, rules) == group:
                return (f"variedad: ya salió algo de {group.title()} ({brand_of(post).title() or 'Amazon'}) "
                        f"hace {int(ago // 60)} min")
    return ""


def times_today(state: dict, deal: dict, now: datetime) -> int:
    """Cuántos posts de hoy son del mismo tipo o de la misma marca: los que aún no han salido van antes
    (relojes, maletas, herramientas... no siempre lo mismo)."""
    today = now.astimezone(MADRID).date()
    kind, brand = product_kind(deal.get("title") or ""), brand_of(deal)
    count = 0
    for post in state.get("posts") or []:
        if datetime.fromtimestamp(post.get("t") or 0, MADRID).date() != today:
            continue
        count += bool(kind) and product_kind(post.get("title") or "") == kind
        count += bool(brand) and brand_of(post) == brand
    return count


def variety_reason(state: dict, deal: dict, now: datetime, rules: dict, urgent: bool = False,
                   family_from: float = 0.0, last_resort: bool = False) -> str:
    """Motivo para no publicar ahora por repetir tipo de producto o marca; vacío si se puede.

    11/11/2026: el canal se llenó de auriculares Sony. Ahora, además de no repetir tipo seguido:
    - como mucho «mismo_tipo_dia» productos del mismo tipo al día (dos auriculares al día, no cinco);
    - como mucho «misma_marca_dia» de la misma marca al día y ninguno de esa marca en «misma_marca_horas»."""
    conf = rules.get("variedad") or {}
    why = group_reason(state, deal, now, rules, last_resort=last_resort)
    if why:
        return why
    minutes = float(conf.get("misma_clase_minutos", 180))
    last_n = int(conf.get("misma_clase_ultimos_posts", 3))
    kind_day = int(conf.get("mismo_tipo_dia", 2))
    brand_day = int(conf.get("misma_marca_dia", 2))
    brand_hours = float(conf.get("misma_marca_horas", 4))
    posts = state.get("posts") or []
    today = now.astimezone(MADRID).date()
    todays = [p for p in posts
              if datetime.fromtimestamp(p.get("t") or 0, MADRID).date() == today and not p.get("manual")]
    kind = product_kind(deal.get("title") or "")
    moda = rules.get("moda") or {}
    cada = int(moda.get("cupo_cada_posts") or 0)
    if cada > 1 and es_moda(deal.get("title") or "", rules):
        # 12/11/2026: como mucho 1 post de moda de cada «cupo_cada_posts», también con la hora garantizada.
        for back, post in enumerate(reversed(posts[-(cada - 1):]), start=1):
            if es_moda(post.get("title") or "", rules):
                return f"variedad: ya salió moda hace {back} post{'s' if back > 1 else ''} (máx. 1 de cada {cada})"
    if urgent:
        # Hora garantizada (11/11/2026): si se acaba la hora sin post, se relajan los topes de variedad, pero
        # nunca se repite producto ni se saca casi el mismo (misma marca y tipo en unos días).
        minutes = last_n = kind_day = brand_day = 0
        brand_hours = 0
    if kind:
        if minutes > 0 and last_n > 0:
            recent = [p for p in posts if now.timestamp() - (p.get("t") or 0) < minutes * 60]
            for post in recent[-last_n:]:
                if product_kind(post.get("title") or "") == kind:
                    ago = int((now.timestamp() - (post.get("t") or 0)) // 60)
                    return f"variedad: ya salió otro producto de tipo «{kind}» hace {ago} min"
        same_kind = sum(1 for p in todays if product_kind(p.get("title") or "") == kind)
        if not urgent:
            kind_day = int((conf.get("tipos_dia") or {}).get(kind, kind_day))  # p. ej. robots aspiradores: 3
        if kind_day > 0 and same_kind >= kind_day:
            return f"variedad: hoy ya han salido {same_kind} productos de tipo «{kind}»"
    brand = brand_of(deal)
    family_days = float(conf.get("misma_familia_dias", 3))
    if urgent:
        # 13/11/2026: con la hora garantizada la familia (misma marca y tipo) solo cuenta en las últimas
        # «misma_familia_horas_urgente» horas. Con 3 días, toda la cola (Ring, Braun, Lefant, Ninja...) quedaba
        # bloqueada y el canal pasó más de 5 h sin publicar. Nunca repite el mismo producto (eso va aparte).
        family_days = min(family_days, float(conf.get("misma_familia_horas_urgente", 24)) / 24)
    if last_resort:
        # 14/11/2026: a las 7:00 la cola entera (Ring, Braun, Logitech) seguía bloqueada por posts de ayer y el canal
        # no publicó nada hasta casi las 9. Si la hora garantizada lleva ya un rato sin poder sacar nada, la familia
        # deja de contar: sale el mejor chollo (nunca el mismo producto, eso lo vigila recently_posted aparte).
        family_days = 0
    if brand and kind and family_days > 0:
        # Dos monitores Lenovo Legion (27" y 24"), el Lefant M330 Pro y luego el M330 Plus, el Roborock Saros 20
        # y el Saros Z70...: misma marca y mismo tipo de producto es casi el mismo chollo. Espera unos días.
        for post in reversed(posts):
            ago = now.timestamp() - (post.get("t") or 0)
            if ago >= family_days * 86400 or (urgent and (post.get("t") or 0) < family_from):
                break  # con la hora garantizada solo cuentan los posts de hoy (desde la apertura de las 7:00)
            if brand_of(post) == brand and product_kind(post.get("title") or "") == kind:
                when = f"hace {int(ago // 3600)} h" if ago < 86400 else f"hace {ago / 86400:.0f} días"
                return f"variedad: ya salió un «{kind}» de {brand.title()} {when}"
    if brand and brand_hours > 0:
        for post in reversed(posts):
            ago = now.timestamp() - (post.get("t") or 0)
            if ago >= brand_hours * 3600:
                break
            if brand_of(post) == brand:
                return f"variedad: ya salió algo de {brand.title()} hace {int(ago // 60)} min"
    if brand:
        same_brand = sum(1 for p in todays if brand_of(p) == brand)
        if brand_day > 0 and same_brand >= brand_day:
            return f"variedad: hoy ya han salido {same_brand} productos de {brand.title()}"
    return ""


# ------------------------------------------------------------------ texto y tarjeta

def clean_title(title: str, limit: int = 95) -> str:
    text = re.sub(r"\s+", " ", title or "").strip(" ,-|")
    cuts = [i for i in (text.find(sep, 28) for sep in (" | ", " – ", " - ", " — ", ", ", "; ")) if 0 < i <= limit]
    if cuts:
        text = text[:min(cuts)]
    text = re.sub(r"[\[(][^\])]{0,60}$", "", text).strip(" ,-|(")
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,-(") + "…"
    return text


def real_drop(deal: dict) -> float | None:
    """Bajada frente al mínimo de 30 días cuando el porcentaje del post es contra la media de 90 días."""
    return deal.get("drop_30") if deal.get("ref_kind") in ("media90", "pvp", "vendedor") else None


def badge_for(pct: float, rules: dict, drop_30: float | None = None) -> str:
    """ERROR DE PRECIO solo si la bajada frente al mínimo de 30 días lo es; contra la media de 90 días, como mucho CHOLLAZO."""
    real = pct if drop_30 is None else drop_30
    if real + 1e-9 >= float(rules["error_discount_pct"]):
        return "ERROR DE PRECIO"
    return "CHOLLAZO" if pct >= 55 else "CHOLLO"


# 30/11/2026 (Enrique): la cabecera pasa de «💥 CHOLLO EN AMAZON» a «💎 #CHOLLO #AMAZON (-44%)», como sus posts de
# X. Los hashtags se pueden pulsar en Telegram y el % va pegado al número.
HEADERS = {
    "ERROR DE PRECIO": "🚨 <b>#ERRORDEPRECIO #AMAZON{pct}</b>",
    "CHOLLAZO": "🔥 <b>#CHOLLAZO #AMAZON{pct}</b>",
    "CHOLLO": "💎 <b>#CHOLLO #AMAZON{pct}</b>",
}


def header_line(deal: dict, rules: dict) -> str:
    """Primera línea del post: «💎 #CHOLLO #AMAZON (-44%)»."""
    pct = float(deal.get("discount") or 0)
    suffix = f" (-{round(pct)}%)" if pct >= 1 else ""
    line = HEADERS[badge_for(pct, rules, real_drop(deal))].format(pct=suffix)
    if deal.get("tag_cabecera"):  # 01/12/2026: segunda mano → «💎 #CHOLLO #REACONDICIONADO (-44%)»
        line = line.replace("#AMAZON", deal["tag_cabecera"])
    return line


def build_caption(deal: dict, url: str, rules: dict) -> str:
    """Por defecto texto corto y llamativo ("caption_style": "corto"): el detalle del precio (frente a qué
    referencia, mínimo de 30 días, ahorro) ya va en la tarjeta. "completo" vuelve al texto largo de antes."""
    if rules.get("caption_style", "corto") == "corto":
        return build_caption_short(deal, url, rules)
    e = html.escape
    pct = deal["discount"]
    seen = datetime.fromtimestamp(deal["seen_ts"], timezone.utc).astimezone(MADRID)
    lines = [header_line(deal, rules), "", f"<b>{e(clean_title(deal['title'], 140))}</b>", ""]
    lines.append(f"💰 <b>{e(euro(deal['price']))}</b>   <s>{e(euro(deal['reference']))}</s>")
    # Desde el 7/11/2026 sin comparativas con el historial (mínimo de 30 días, media de 90, mínimo
    # histórico): son datos de terceros y acercan el canal a una alerta de precios, que Amazon no permite.
    lines.append(f"📉 <b>-{round(pct)} %</b> de descuento")
    lines.append(f"🤑 Te ahorras <b>{e(euro(deal['reference'] - deal['price']))}</b>")
    # Sin estrellas ni número de opiniones: Amazon solo deja mostrarlas si salen de su API oficial.
    for extra in deal.get("extra_lines") or []:
        lines.append(e(str(extra)))
    lines.append("")
    hour = deal.get("seen_hhmm") or f"{seen:%H:%M}"
    lines.append(f"🕒 {PRICE_NOTE.format(hour=hour)}")
    lines.append("")
    lines.append(buy_line(url, deal.get("short_url") or ""))
    lines.append("")
    lines.append(f"{PUBLI} {hashtags(deal, rules)}")
    return "\n".join(lines)


def build_caption_short(deal: dict, url: str, rules: dict) -> str:
    e = html.escape
    seen = datetime.fromtimestamp(deal.get("seen_ts") or time.time(), timezone.utc).astimezone(MADRID)
    lines = [header_line(deal, rules), "",
             f"<b>{e(clean_title(deal['title'], 90))}</b>", "",
             f"💶 PRECIO: <b>{e(price_tag(deal['price']))}</b>"]
    if deal.get("reference") and float(deal["reference"]) > float(deal["price"]):
        lines.append(f"❌ (Antes: <s>{e(price_tag(deal['reference']))}</s>)")
        lines.append(f"🔥 ¡Te ahorras <b>{e(price_tag(float(deal['reference']) - float(deal['price'])))}</b>! "
                     f"({round(deal['discount'])} % dto.)")
    for extra in deal.get("extra_lines") or []:
        lines.append(e(str(extra)))
    hour = deal.get("seen_hhmm") or f"{seen:%H:%M}"
    lines += ["", f"🕒 {PRICE_NOTE.format(hour=hour)}"]
    # Enlace también en el texto, aparte y con "EN AMAZON" a la vista: Amazon no deja enlaces que oculten
    # adónde llevan. El botón de debajo se mantiene.
    lines += ["", buy_line(url, deal.get("short_url") or "")]
    lines += ["", f"Visto en {rules.get('chat_id') or '@cazachollos_com'} {PUBLI} {hashtags(deal, rules)}"]
    return "\n".join(lines)


def buy_line(url: str, short: str = "") -> str:
    """Línea del enlace en el texto: 🛒 y el enlace a la vista. Si hay enlace corto oficial de Amazon
    (link.amazon, amzn.to, amzn.eu, de SiteStripe en los posts a mano) sale ese; si no, amazon.es/dp/ASIN,
    que se ve corto y deja claro que va a Amazon. Por dentro, siempre con tu tag."""
    if short:
        return f'🛒 <a href="{html.escape(short, quote=True)}">{html.escape(short)}</a>'
    match = re.search(r"/dp/([A-Z0-9]{10})", url or "")
    shown = f"amazon.es/dp/{match.group(1)}" if match else "amazon.es"
    return f'🛒 <a href="{html.escape(url, quote=True)}">{shown}</a>'


def price_tag(amount: float) -> str:
    """84,99€ y 120€ (sin ,00), como en la tarjeta."""
    return euro(float(amount)).replace(",00 €", "€").replace(" €", "€")


# Hora del precio y aviso corto; la exención completa de Amazon va en el mensaje fijado del canal.
PRICE_NOTE = "Precio a las {hour} · puede cambiar"
PUBLI = "#Publicidad"
TAGS = {"ERROR DE PRECIO": "#ErrorDePrecio", "CHOLLAZO": "#Chollazo", "CHOLLO": "#Chollo"}


def hashtags(deal: dict, rules: dict) -> str:
    """Etiqueta según el descuento, para buscar dentro del canal. Sin #MinimoHistorico desde el 7/11/2026."""
    return TAGS[badge_for(deal["discount"], rules, real_drop(deal))]


def buttons(url: str, style: str = "success", extra: dict | None = None,
            votes: tuple[int, int] | None = (0, 0)) -> dict:
    """Botón del post. Telegram solo admite tres colores ("success" verde, "danger" rojo, "primary" azul); no hay
    amarillo, así que va en verde, el de comprar. Cámbialo con "button_style" en config.json.
    Debajo, en su propia fila, `extra` (desde el 17/11/2026, el de unirse al canal de WhatsApp) y al final la fila
    👍 · 👎 de la comunidad (votos.py; votes=None la quita). Orden elegido por Enrique el 26/11/2026."""
    import votos
    button = {"text": "🛒 Comprar en Amazon", "url": url}
    if style:
        button["style"] = style
    rows = [[button]]
    if extra:
        rows.append([extra])
    if votes is not None:
        rows.append(votos.row(*votes))  # 26/11/2026: los votos al final (Comprar, WhatsApp, 👍 · 👎)
    return {"inline_keyboard": rows}


def vote_counts(post: dict) -> tuple[int, int]:
    """👍 y 👎 que lleva ya un post (state/votos.json)."""
    import votos
    return votos.counts_for(votos.load_store().get("votos"), post.get("chat") or "", post.get("message_id") or 0)


def ended_markup(rules: dict, post: dict) -> dict:
    """Teclado de un chollo terminado: sin el botón de Amazon, pero con sus votos y el de WhatsApp."""
    import votos
    wa = whatsapp_button(rules)
    return {"inline_keyboard": ([[wa]] if wa else []) + [votos.row(*vote_counts(post))]}


def whatsapp_button(rules: dict) -> dict | None:
    """Botón para ganar seguidores en el canal de WhatsApp (config: amazon_channel.whatsapp_button)."""
    spec = rules.get("whatsapp_button") or {}
    if spec.get("text") and str(spec.get("url") or "").startswith("https://"):
        return {"text": str(spec["text"]), "url": str(spec["url"])}
    return None


def x_text(deal: dict, url: str, rules: dict, state: dict | None = None) -> str:
    """Post para X con la voz de x_post.py: sin la palabra Amazon y, hasta tener la API, sin precio ni %."""
    from x_post import build_x_post
    now = datetime.now(MADRID)
    # El ID de la cuenta nueva de afiliados solo va en X (único sitio dado de alta); el canal sigue con el suyo.
    if rules.get("x_affiliate_tag") and deal.get("asin"):
        url = f"https://www.amazon.es/dp/{deal['asin']}?tag={rules['x_affiliate_tag']}"
    # Estilo alerta ("x_style": "alerta", 19/11/2026): titular con el umbral, precio antes y ahora, enlace, qué es
    # y #ad. Solo con precio confirmado por la API de Amazon (o "x_prices": true); si no, la voz de siempre.
    if rules.get("x_style") == "alerta" and deal.get("price") and (deal.get("api_price") or rules.get("x_prices")):
        from x_post import build_alert_post
        return build_alert_post(deal.get("title") or "", url, float(deal["price"]),
                                float(deal["reference"]) if deal.get("reference") else None)
    badge = badge_for(deal["discount"], rules, real_drop(deal)) if deal.get("discount") is not None else "CHOLLO"
    # Con la API de Amazon ("x_prices": true en config) ya se pueden poner precio y %.
    return build_x_post(deal.get("title") or "", deal.get("brand") or "", url, seed=deal.get("asin") or url,
                        extra_handles=rules.get("x_brand_handles"), badge=badge, price=deal.get("price"),
                        reference=deal.get("reference"), numbers=bool(rules.get("x_prices")),
                        hour=now.hour, month=now.month, day=now.day,
                        recent=state.setdefault("x_recent", []) if state is not None else None)


X_FILTER = {
    "min_interest": 85,          # categorías top: móviles, aspiradoras, cafeteras, electrodomésticos, muebles,
                                 # TV y sonido, informática, consolas, súper, bebé, relojes y droguería
    "min_discount": 40,          # o bien CHOLLAZO / ERROR DE PRECIO
    "historical_low_discount": 30,
    "min_saving_eur": 15,        # nada de productos de 5 € aunque el % sea alto
    "max_per_day": 6,
    "min_minutes_between": 45,   # los errores de precio se saltan la espera, no el tope diario
}


def x_worthy(deal: dict, rules: dict, state: dict, now: datetime) -> str:
    """Devuelve "" si el chollo merece post en X, o el motivo por el que no. X no es el canal: solo lo que
    de verdad interesa a cualquiera (categoría top, descuento fuerte, ahorro que se note) y sin saturar."""
    conf = {**X_FILTER, **(rules.get("x_filter") or {})}
    pct = float(deal.get("discount") or 0)
    badge = badge_for(pct, rules, real_drop(deal)) if deal.get("discount") is not None else "CHOLLO"
    if float(deal.get("interest") or 0) < conf["min_interest"]:
        return f"categoría poco interesante para X ({deal.get('interest_label') or 'sin categoría top'})"
    strong = badge != "CHOLLO" or pct >= conf["min_discount"] or \
        (deal.get("historical_low") and pct >= conf["historical_low_discount"])
    if not strong:
        return f"descuento flojo para X (-{pct:.0f} %)"
    saving = float(deal.get("reference") or 0) - float(deal.get("price") or 0)
    if saving < conf["min_saving_eur"]:
        return f"ahorro pequeño para X ({saving:.0f} €)"
    day = now.astimezone(MADRID).date()
    sent = [t for t in state.get("x_drafts") or [] if datetime.fromtimestamp(t, MADRID).date() == day]
    if len(sent) >= conf["max_per_day"]:
        return f"ya van {len(sent)} posts de X hoy"
    if badge != "ERROR DE PRECIO" and sent and now.timestamp() - max(sent) < conf["min_minutes_between"] * 60:
        return "muy seguido del anterior post de X"
    return ""


def send_x_draft(tg, state: dict, rules: dict, deal: dict, url: str, log=print, test: bool = False,
                 manual: bool = False) -> None:
    """Te manda por privado el post listo para X. Nunca va al canal.
    29/11/2026 (Enrique): con precio, en el mismo formato que los de Caza Errores (GIF de precio con el marco de
    Caza Chollos y copy «💎 #CHOLLO… / Amazon la baja de… ➡️… / 🛒 enlace»)."""
    if rules.get("x_drafts") is False:
        return
    if not manual:
        why = x_worthy(deal, rules, state, datetime.now(timezone.utc))
        if why:
            log(f"  X: no te lo paso ({why})")
            return
    admin = admin_chat_id(state, rules, tg, log)
    if not admin:
        return
    try:
        if deal.get("price"):
            sent = send_x_errores(tg, admin, deal.get("title") or "", float(deal["price"]),
                                  float(deal["reference"]) if deal.get("reference") else None, url,
                                  deal.get("asin") or "", log, test=test)
        else:
            head = "🧪 PRUEBA · " if test else ""
            text = (f"{head}🐦 <b>Para X</b> · mantén pulsado el texto para copiarlo y activa la bandera «Paid partnership» antes de publicar\n\n"
                    f"<pre>{html.escape(x_text(deal, url, rules, state))}</pre>")
            tg.call("sendMessage", {"chat_id": admin, "text": text, "parse_mode": "HTML",
                                    "link_preview_options": {"url": url, "prefer_large_media": True}})
            sent = True
        if sent and not test:
            state.setdefault("x_drafts", []).append(int(time.time()))
            state["x_drafts"] = state["x_drafts"][-50:]
    except Exception as exc:  # el post del canal ya ha salido; esto nunca debe tumbar la pasada
        log(f"  No he podido mandarte el texto de X ({exc})")


def _bot_token(tg) -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token and getattr(tg, "base", ""):
        token = tg.base.rstrip("/").rsplit("/bot", 1)[-1]
    return token


def send_x_errores(tg, admin, title: str, price: float, reference: float | None, url: str, asin: str = "",
                   log=print, test: bool = False) -> bool:
    """Post de X de @cazachollos_com en el formato de Caza Errores: GIF + copy (aviso_x.py, marco Caza Chollos).
    Si el GIF no sale, te llega al menos el copy en texto con la vista previa del enlace."""
    import aviso_x
    import secciones
    token = _bot_token(tg)
    if token and not test and aviso_x.avisar(token, title, price, reference, url, nombre=asin, canal="cazachollos",
                                             chat=admin):
        return True
    enlace = aviso_x.enlace_con_tag(url, asin, canal="cazachollos")
    texto = aviso_x.copy_x(aviso_x.titulo_x(title), price, reference, enlace, secciones.seccion(title))
    tg.call("sendMessage", {"chat_id": admin, "text": ("🧪 PRUEBA\n\n" if test else "") + texto,
                            "link_preview_options": {"url": enlace, "prefer_large_media": True}})
    log(f"Copy de X (formato Caza Errores, sin GIF) enviado a tu chat: {enlace}")
    return True


def x_auto_data(link: str, rules: dict, log=print, price: float | None = None, reference: float | None = None,
                title: str = "") -> tuple[dict | None, str]:
    """Datos del post de X a partir de un enlace o ASIN de Amazon: precio y PVP de la API oficial, salvo que
    vengan dados (price / reference / title, p. ej. leídos de la ficha). Devuelve (datos, "") o (None, motivo)."""
    from affiliate import extract_asin
    from premium_vigilar import resolve_asin
    link = (link or "").strip()
    asin = link.upper() if re.fullmatch(r"[A-Za-z0-9]{10}", link) else (extract_asin(link) or resolve_asin(link))
    if not asin:
        return None, f"no saco el ASIN de {link}"
    tag = rules.get("x_affiliate_tag") or rules.get("tag") or ""
    url = f"https://www.amazon.es/dp/{asin}" + (f"?tag={tag}" if tag else "")
    if price and title:
        return {"asin": asin, "url": url, "title": title, "price": float(price),
                "reference": float(reference) if reference else None}, ""
    api = API or CreatorsAPI.from_env(rules.get("tag") or "")
    if api is None:
        return None, "faltan los secretos de la API de Amazon"
    try:
        live = api.get_item(asin)
    except ApiError as exc:
        return None, f"la API de Amazon no responde ({str(exc)[:80]})"
    if not live or (live.get("price") is None and not price):
        return None, f"Amazon no da precio para {asin}"
    if not live.get("in_stock"):
        log(f"Ojo: Amazon da {asin} como {live.get('availability') or 'sin stock'}")
    log(f"API Amazon: {asin} a {live.get('price')}, referencia {live.get('saving_basis')} "
        f"({live.get('saving_basis_type') or 'sin tipo'})")
    return {"asin": asin, "url": url, "title": title or live.get("title") or "",
            "price": float(price or live["price"]),
            "reference": float(reference) if reference else live.get("saving_basis")}, ""


def x_auto_text(link: str, rules: dict, log=print) -> tuple[str, str]:
    """Copy de X (formato Caza Errores) a partir de un enlace o ASIN. Devuelve (texto, enlace) o ("", motivo)."""
    import aviso_x
    import secciones
    data, why = x_auto_data(link, rules, log)
    if not data:
        return "", why
    enlace = aviso_x.enlace_con_tag(data["url"], data["asin"], canal="cazachollos")
    return aviso_x.copy_x(aviso_x.titulo_x(data["title"]), data["price"], data["reference"], enlace,
                          secciones.seccion(data["title"])), enlace


def send_x_text(tg, cfg: dict, state: dict, text: str, url: str = "", log=print) -> int:
    """Post de X escrito a mano (skill post-x-caza-chollos): solo a tu chat privado, nunca al canal."""
    admin = admin_chat_id(state, rules_from(cfg), tg, log)
    if not admin:
        log("No encuentro tu chat privado con el bot: escríbele algo y vuelve a lanzarlo")
        return 1
    # 29/11/2026: tal cual, como el copy de Caza Errores (sin cabecera), para copiarlo de una
    payload = {"chat_id": admin, "text": text.strip()}
    if url:
        payload["link_preview_options"] = {"url": url, "prefer_large_media": True}
    message = tg.call("sendMessage", payload)
    log(f"Texto de X enviado a tu chat (mensaje {message.get('message_id')})")
    return 0


# 28/11/2026: "vendedor" = precio de otro vendedor de la misma ficha de Amazon (p. ej. sin stock), cuando
# la ficha no da PVP ni mínimo de 30 días. Se dice tal cual en la tarjeta para no hacerlo pasar por PVP.
REF_LABELS = {"media90": "MEDIA 90 DÍAS", "pvp": "PVP RECOMENDADO", "vendedor": "OTRO VENDEDOR EN AMAZON"}
BAR_LINES = {
    "pvp": ("frente a su", "", "PVP recomendado", ""),
    "vendedor": ("frente al precio de", "", "otro vendedor", "en Amazon"),
    "media90": ("frente a su precio medio", "de los", "90 días", "anteriores"),
}


def make_card(deal: dict, rules: dict) -> Path:
    """Tarjeta del post. Por defecto la de estilo AliExpress con los colores de Amazon y sin la foto dentro:
    la foto del producto va aparte y tal cual en el álbum (las normas no dejan retocar las imágenes de Amazon).
    "card_style": "clasica" en config vuelve a la tarjeta naranja antigua."""
    if rules.get("card_style", "amazon") != "amazon":
        return make_card_clasica(deal, rules)
    import aliexpress_card

    seen = datetime.fromtimestamp(deal.get("seen_ts") or time.time(), timezone.utc).astimezone(MADRID)
    return aliexpress_card.create_card({
        "id": deal["asin"],
        "title": clean_title(deal["title"], 140),
        "price": deal["price"],
        "reference": deal["reference"],
        "badge": badge_for(deal["discount"], rules, real_drop(deal)),
        "ref_label": REF_LABELS.get(deal.get("ref_kind") or "",
                                                                             "MÍNIMO 30 DÍAS ANTES"),
        "bar_lines": BAR_LINES.get(deal.get("ref_kind") or ""),
        "seen_hhmm": deal.get("seen_hhmm") or f"{seen:%H:%M}",
    }, theme="amazon")


def _media_group(tg, chat_id, media: list, files: dict) -> list:
    boundary = "----caza" + uuid.uuid4().hex
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
             for k, v in (("chat_id", str(chat_id)), ("media", json.dumps(media, ensure_ascii=False)))]
    for key, (name, data) in files.items():
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"; filename=\"{name}\"\r\n"
                     "Content-Type: image/jpeg\r\n\r\n".encode("utf-8") + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    req = urllib.request.Request(tg.base + "sendMediaGroup", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            result = json.loads(exc.read().decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            result = {"ok": False, "description": f"HTTP {exc.code}"}
    if not result.get("ok"):
        raise RuntimeError(f"Telegram sendMediaGroup: {result.get('description')}")
    return result["result"]


def full_size(image: str) -> str:
    """Foto de Amazon en grande: cambia el sufijo de tamaño (._AC_US100_, ._SL160_…) por ._AC_SL1500_.
    Es la misma foto, solo a más resolución (redimensionar sin deformar sí está permitido)."""
    if re.search(r"(media-amazon|images-amazon|ssl-images-amazon)\.com/images/I/", image):
        return re.sub(r"\._[A-Za-z0-9_,]+_\.(jpg|jpeg|png|webp)$", r"._AC_SL1500_.\1", image)
    return image


def white_canvas_photo(image: str, asin: str, margin: float = 0.12, side: int = 2560) -> Path | None:
    """Foto del producto centrada en un lienzo blanco cuadrado de tamaño fijo (2560×2560, el máximo que guarda
    Telegram) con margen, para que
    todas las fotos del canal midan lo mismo y las muy altas o muy anchas (botellas, cables…) no salgan estrechas
    o recortadas. La foto no se retoca ni se deforma: se ajusta de tamaño manteniendo la proporción y se le pone
    fondo blanco alrededor. Devuelve None si no se puede bajar o abrir."""
    import io
    import photos
    from PIL import Image

    local = ROOT / image if image and not image.startswith("http") else None
    raw = local.read_bytes() if local and local.is_file() else (photos.fetch_best(full_size(image)) if image else None)
    if not raw:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            rgba = opened.convert("RGBA")
    except (OSError, ValueError):
        return None
    box = int(round(side * (1 - 2 * margin)))
    scale = box / max(rgba.size)
    rgba = rgba.resize((max(1, round(rgba.width * scale)), max(1, round(rgba.height * scale))), Image.LANCZOS)
    if scale > 1.08:
        # Foto más pequeña que el hueco: un enfoque suave para que no se vea blanda al ampliarla.
        from PIL import ImageFilter
        alpha = rgba.getchannel("A")
        rgba = rgba.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
        rgba.putalpha(alpha)
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(rgba, ((side - rgba.width) // 2, (side - rgba.height) // 2), rgba)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    out = OUTPUT / f"{asin}-lienzo.jpg"
    canvas.save(out, "JPEG", quality=95, subsampling=0, optimize=True)
    return out


def framed_photo(image: str, deal: dict, canal: str = "cazachollos") -> Path | None:
    """Foto del producto con la línea gráfica nueva (26/11/2026): lienzo blanco con el precio de antes tachado, la
    píldora naranja con el de hoy y «Precio a las … puede cambiar», todo dentro del marco naranja con la pestaña del
    canal (marco_canal.py). Se activa con "marco": true en el post manual o "marco_canal": true en config.
    Devuelve None si no se puede bajar o abrir la foto."""
    import io
    import marco_canal as mc
    import photos
    from PIL import Image

    local = ROOT / image if image and not image.startswith("http") else None
    raw = local.read_bytes() if local and local.is_file() else (photos.fetch_best(full_size(image)) if image else None)
    if not raw:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            prod = opened.convert("RGBA")
    except (OSError, ValueError):
        return None
    seen = datetime.fromtimestamp(deal.get("seen_ts") or time.time(), timezone.utc).astimezone(MADRID)
    when = f"las {deal.get('seen_hhmm') or f'{seen:%H:%M}'}"
    ref = float(deal["reference"]) if deal.get("reference") else None
    lienzo = mc.lienzo_con_precio(prod, ref, float(deal["price"]), when)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    return mc.guardar(mc.enmarcar_canal(lienzo, canal), OUTPUT / f"{deal['asin']}-marco-{canal}.jpg", quality=95)


KEEPA_GRAPH = ("https://graph.keepa.com/pricehistory.png?asin={asin}&domain=es&salesrank=0&used=0"
               "&range=90&width=1000&height=750")


def keepa_canvas(asin: str, margin: float = 0.04, side: int = 2560) -> Path | None:
    """Gráfica de precios de Keepa (90 días) centrada en el mismo lienzo blanco de 2560×2560 que la foto del
    producto, para el carrusel de los posts manuales con "keepa": true. Devuelve None si Keepa no responde."""
    import io
    from PIL import Image

    req = urllib.request.Request(KEEPA_GRAPH.format(asin=asin), headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
        with Image.open(io.BytesIO(raw)) as opened:
            graph = opened.convert("RGB")
    except (OSError, ValueError):
        return None
    if graph.width < 600:  # Keepa devuelve una miniatura de 500×200 cuando no acepta los parámetros
        return None
    box = int(round(side * (1 - 2 * margin)))
    scale = box / max(graph.size)
    graph = graph.resize((max(1, round(graph.width * scale)), max(1, round(graph.height * scale))), Image.LANCZOS)
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(graph, ((side - graph.width) // 2, (side - graph.height) // 2))
    OUTPUT.mkdir(parents=True, exist_ok=True)
    out = OUTPUT / f"{asin}-keepa.jpg"
    canvas.save(out, "JPEG", quality=95, subsampling=0, optimize=True)
    return out


def caption_to_rich_html(caption: str) -> str:
    """El texto del post (HTML de Telegram con saltos de línea) tal cual para un mensaje enriquecido: en HTML
    enriquecido los saltos de línea no cuentan, así que cada uno pasa a <br> (y las líneas en blanco, a <br><br>)
    para que el copy salga con los mismos huecos que en los posts de siempre."""
    return "<p>" + caption.strip("\n").replace("\n", "<br>") + "</p>"


def send_rich_carousel(tg, chat_id, photos: list, caption: str, reply_markup: dict) -> dict:
    """Carrusel nativo de Telegram (sendRichMessage con <tg-slideshow>): se ve la primera foto en grande y al
    deslizar salen las demás, con el texto del post debajo y el botón de comprar. photos: [(id, ruta), …]."""
    media = [{"id": key, "media": {"type": "photo", "media": f"attach://{key}"}} for key, _ in photos]
    slides = "".join(f'<img src="tg://photo?id={key}"/>' for key, _ in photos)
    rich = {"html": f"<tg-slideshow>{slides}</tg-slideshow>" + caption_to_rich_html(caption), "media": media}
    fields = (("chat_id", str(chat_id)), ("rich_message", json.dumps(rich, ensure_ascii=False)),
              ("reply_markup", json.dumps(reply_markup, ensure_ascii=False)))
    boundary = "----caza" + uuid.uuid4().hex
    parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
             for k, v in fields]
    for key, path in photos:
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"; filename=\"{path.name}\"\r\n"
                     "Content-Type: image/jpeg\r\n\r\n".encode("utf-8") + path.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    req = urllib.request.Request(tg.base + "sendRichMessage", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            result = json.loads(exc.read().decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            result = {"ok": False, "description": f"HTTP {exc.code}"}
    if not result.get("ok"):
        raise RuntimeError(f"Telegram sendRichMessage: {result.get('description')}")
    sent = result["result"]
    # Las fotos del carrusel ya subidas a Telegram (la más grande de cada una): el seguimiento las reutiliza para
    # reescribir el post con AGOTADO / YA NO ESTÁ A ESTE PRECIO sin volver a subirlas.
    try:
        blocks = (sent.get("rich_message") or {}).get("blocks") or []
        show = next((b for b in blocks if b.get("type") == "slideshow"), {})
        sent["slides"] = [max(b["photo"], key=lambda s: (s.get("width") or 0) * (s.get("height") or 0))["file_id"]
                          for b in show.get("blocks") or [] if b.get("type") == "photo" and b.get("photo")]
    except (KeyError, TypeError, ValueError, AttributeError):
        sent["slides"] = []  # el post ya ha salido: sin fotos guardadas solo se pierde el aviso de AGOTADO
    return sent


def send_product_photo(tg, target, image: str) -> dict:
    """Foto del producto tal cual y en silencio (la notificación la da la tarjeta con el texto que va justo detrás).
    Si es una URL de Amazon, Telegram la baja directamente: no se guarda ni se retoca."""
    if image.startswith("http"):
        return tg.call("sendPhoto", {"chat_id": target, "photo": full_size(image), "disable_notification": True})
    local = ROOT / image
    if not local.is_file():
        raise RuntimeError(f"no encuentro la foto {image}")
    return tg.send_photo(target, local, "", {"disable_notification": True})


# 30/11/2026 (Enrique: «como Chollometro, la imagen va dentro del texto»): mensaje de texto con la imagen como vista
# previa grande debajo, en el mismo bocadillo. La imagen va en un enlace invisible al principio del texto.
def texto_con_imagen(caption: str, img_url: str) -> str:
    import imagen_publica
    return imagen_publica.texto_con_imagen(caption, img_url)


def preview_options(img_url: str) -> dict:
    import imagen_publica
    return imagen_publica.preview_options(img_url)


def send_text_with_image(tg, target, caption: str, img_url: str, extra: dict) -> dict:
    params = {"chat_id": target, "text": texto_con_imagen(caption, img_url), "parse_mode": "HTML",
              "link_preview_options": preview_options(img_url)}
    if extra.get("reply_markup"):
        params["reply_markup"] = extra["reply_markup"]
    message = tg.call("sendMessage", params)
    message["vista_previa"] = img_url
    return message


def edit_post_caption(tg, post: dict, caption: str, markup: dict | None) -> None:
    """Cambia el texto de un post ya publicado (AGOTADO, enlace…), sea foto con texto o texto con la imagen dentro."""
    chat, mid = post.get("chat"), post.get("message_id")
    if post.get("vista_previa"):
        params = {"chat_id": chat, "message_id": mid, "text": texto_con_imagen(caption, post["vista_previa"]),
                  "parse_mode": "HTML", "link_preview_options": preview_options(post["vista_previa"])}
    else:
        params = {"chat_id": chat, "message_id": mid, "caption": caption[:1024], "parse_mode": "HTML"}
        if post.get("texto_arriba"):
            params["show_caption_above_media"] = True  # que al editarlo no se baje el texto
    if markup:
        params["reply_markup"] = markup
    tg.call("editMessageText" if post.get("vista_previa") else "editMessageCaption", params)


def _con_imagen_en_texto(tg, target, rules: dict, image_path, deal: dict, caption: str, url: str, log=print):
    """Si "imagen_en_texto": true, sube la imagen y manda el post como Chollometro; None si no se puede."""
    if not rules.get("imagen_en_texto") or not image_path:
        return None
    import imagen_publica
    img_url = imagen_publica.subir(Path(image_path), deal.get("asin") or "", log)
    if not img_url:
        return None
    try:
        return send_text_with_image(tg, target, caption, img_url, _extra(rules, url))
    except RuntimeError as exc:
        log(f"  No ha salido el post con la imagen dentro ({exc}); mando la foto")
        return None


def _extra(rules: dict, url: str) -> dict:
    """Botones del post y, con "texto_encima_foto": true en config (30/11/2026, Enrique: «como Chollometro»), el
    texto arriba y la foto grande debajo, en el mismo mensaje."""
    extra = {"reply_markup": buttons(url, rules.get("button_style", "success"), whatsapp_button(rules))}
    if rules.get("texto_encima_foto"):
        extra["show_caption_above_media"] = True
    return extra


def _arriba(rules: dict, message: dict) -> dict:
    """Apunta en el mensaje enviado si lleva el texto encima (al marcar AGOTADO se edita igual)."""
    if rules.get("texto_encima_foto") and isinstance(message, dict):
        message["texto_arriba"] = True
    return message


def publish(tg, target, deal: dict, rules: dict, caption: str, url: str, log=print) -> dict:
    """Por defecto ("post_style": "foto") un solo mensaje: la foto del producto en grande (sobre lienzo blanco con
    "fondo_blanco": true en config), con el texto
    y el botón "Comprar en Amazon". Si la foto falla, o el chollo no tiene, sale la tarjeta.
    Otros estilos en config: "separadas" (foto y tarjeta en dos mensajes), "album" o "tarjeta"."""
    import affiliate
    if rules.get("tag") and affiliate.is_amazon_es(url):
        url = affiliate.force_tag(url, rules["tag"])  # 18/11/2026: si falta tu tag se pone; subtags ajenos fuera
    affiliate.require_tag(url, rules.get("tag") or "")  # última comprobación (MissingTag es un ValueError)
    card = make_card(deal, rules)
    image = str(deal.get("image") or "")
    style = rules.get("post_style", "foto")
    if style == "foto" and image:
        # Solo la foto del producto, a todo lo ancho, con el texto y el botón (como los canales grandes).
        try:
            if deal.get("marco") or rules.get("marco_canal"):
                framed = framed_photo(image, deal)
                if framed:
                    return (_con_imagen_en_texto(tg, target, rules, framed, deal, caption, url, log)
                            or _arriba(rules, tg.send_photo(target, framed, caption, _extra(rules, url))))
                log("  No he podido preparar la imagen con el marco; sigo con la de siempre")
            if deal.get("white_canvas") or rules.get("fondo_blanco"):
                # "fondo_blanco": true en config (todos los posts del canal) o en el post manual → la foto sobre un
                # lienzo blanco fijo de 2560×2560, para que todas las imágenes del canal midan lo mismo.
                padded = white_canvas_photo(image, deal["asin"])
                if padded and (deal.get("keepa") or rules.get("keepa")):
                    # Carrusel ("keepa": true en el post manual): primero la foto de siempre y, al deslizar, la
                    # gráfica de Keepa en el mismo lienzo, con el texto y el botón de comprar debajo.
                    graph = keepa_canvas(deal["asin"])
                    if graph:
                        try:
                            return send_rich_carousel(tg, target, [("foto", padded), ("keepa", graph)], caption,
                                                      buttons(url, rules.get("button_style", "success"), whatsapp_button(rules)))
                        except (RuntimeError, OSError) as exc:
                            log(f"  No ha salido el carrusel ({exc}); mando solo la foto")
                    else:
                        log("  No he podido bajar la gráfica de Keepa; mando solo la foto")
                if padded:
                    return (_con_imagen_en_texto(tg, target, rules, padded, deal, caption, url, log)
                            or _arriba(rules, tg.send_photo(target, padded, caption, _extra(rules, url))))
                log("  No he podido preparar el fondo blanco; mando la foto tal cual")
            if image.startswith("http"):
                return _arriba(rules, tg.call("sendPhoto", {"chat_id": target, "photo": full_size(image), "caption": caption,
                                                            "parse_mode": "HTML", **_extra(rules, url)}))
            local = ROOT / image
            if local.is_file():
                return _arriba(rules, tg.send_photo(target, local, caption, _extra(rules, url)))
        except (RuntimeError, OSError, urllib.error.URLError) as exc:
            log(f"  No he podido mandar la foto del producto ({exc}); mando la tarjeta")
    if style == "separadas" and image:
        try:
            photo = send_product_photo(tg, target, image)
            message = tg.send_photo(target, card, caption, _extra(rules, url))
            message["photo_message_id"] = photo.get("message_id")
            return message
        except (RuntimeError, OSError, urllib.error.URLError) as exc:
            log(f"  No he podido mandar la foto del producto ({exc}); mando solo la tarjeta")
    if style == "album" and image:
        cap = {"caption": caption, "parse_mode": "HTML"}
        card_item = {"type": "photo", "media": "attach://card"}
        files = {"card": (card.name, card.read_bytes())}
        local = ROOT / image if not image.startswith("http") else None
        try:
            if local:
                if not local.is_file():
                    raise RuntimeError(f"no encuentro la foto {image}")
                media = [{"type": "photo", "media": "attach://photo", **cap}, card_item]
                sent = _media_group(tg, target, media, {"photo": (local.name, local.read_bytes()), **files})
            else:
                sent = _media_group(tg, target, [{"type": "photo", "media": image, **cap}, card_item], files)
            return sent[0]
        except (RuntimeError, OSError, urllib.error.URLError) as exc:
            log(f"  No he podido mandar el álbum ({exc}); mando solo la tarjeta")
    return _arriba(rules, tg.send_photo(target, card, caption, _extra(rules, url)))


def mirror_whatsapp(deal: dict, caption: str, rules: dict, state: dict, now: datetime, test: bool = False,
                    manual: bool = False, log=print) -> bool:
    """El mismo chollo en el canal de WhatsApp (16/11/2026), con la misma foto que en Telegram y el mismo copy.
    Sin WHAPI_TOKEN no hace nada; si falla, solo se apunta en el log (Telegram ya ha salido)."""
    if not os.environ.get("WHAPI_TOKEN"):
        return False
    try:
        import whatsapp
        if not test and whatsapp.deal_quota_reason(state, now, rules, manual):
            return whatsapp.publish_deal(caption, None, state, now, rules, test, manual, log)  # solo lo apunta
        image = str(deal.get("image") or "")
        photo = None
        if image and (deal.get("marco") or rules.get("marco_canal")):
            # 26/11/2026: la misma línea gráfica que en Telegram, con la pestaña de WhatsApp (logo completo).
            photo = framed_photo(image, deal, canal="whatsapp")
        if photo is None and image and (deal.get("white_canvas") or rules.get("fondo_blanco")):
            photo = white_canvas_photo(image, deal["asin"])
        if photo is None and image:
            photo = full_size(image) if image.startswith("http") else ROOT / image
        if photo is None:
            photo = make_card(deal, rules)
        return whatsapp.publish_deal(caption, photo, state, now, rules, test, manual, log)
    except Exception as exc:
        log(f"  WhatsApp: no he podido prepararlo ({exc})")
        return False


def run_whatsapp_last(cfg: dict, state: dict, now: datetime, fetch=None, log=print) -> int:
    """Prueba del canal de WhatsApp: manda allí el último chollo de Telegram que sigue activo y al mismo precio
    (o más barato), con el precio recomprobado ahora. Cuenta como post manual: no espera, pero gasta cupo."""
    rules = rules_from(cfg)
    fetch = fetch or http_get
    posts = [p for p in state.get("posts") or [] if not p.get("ended") and p.get("caption") and p.get("asin")]
    for post in reversed(posts[-15:]):
        try:
            detail = live_check(post, fetch)
        except Exception as exc:
            log(f"  {post['asin']}: no he podido comprobar el precio ({exc})")
            continue
        price = detail.get("price")
        if not detail.get("in_stock") or price is None or float(price) > float(post["price"]) + 0.009:
            log(f"  {post['asin']}: ya no está a {post['price']} €; pruebo el anterior")
            continue
        caption = re.sub(r"Precio a las \d{1,2}:\d{2}", f"Precio a las {now.astimezone(MADRID):%H:%M}", post["caption"])
        deal = {"asin": post["asin"], "image": detail.get("image") or post.get("image") or "",
                "title": post.get("title") or "", "price": float(price), "reference": float(post["reference"]),
                "discount": discount_pct(float(price), float(post["reference"]))}
        log(f"WhatsApp: pruebo con {clean_title(deal['title'], 70)} a {euro(deal['price'])}")
        return 0 if mirror_whatsapp(deal, caption, rules, state, now, manual=True, log=log) else 1
    log("WhatsApp: ningún chollo reciente sigue activo para la prueba.")
    return 1


def make_card_clasica(deal: dict, rules: dict) -> Path:
    import photos
    from publisher import DEAL_LOGO, create_price_card

    OUTPUT.mkdir(parents=True, exist_ok=True)
    image_path = None
    # Por defecto la tarjeta lleva el logo del canal y no la foto de Amazon: las normas de afiliados
    # no permiten guardar ni retocar sus imágenes. "amazon_photo": true en config solo cuando la foto venga de la API.
    if rules.get("amazon_photo"):
        image = str(deal.get("image") or "")
        local = ROOT / image if image and not image.startswith("http") else None
        raw = local.read_bytes() if local and local.is_file() else (photos.fetch_best(image) if image else None)
        if not raw:
            raise ValueError("no he podido descargar la foto")
        image_path = OUTPUT / f"{deal['asin']}.img"
        image_path.write_bytes(raw)
    return create_price_card({
        "id": f"amz-{deal['asin']}",
        "title": clean_title(deal["title"]),
        "image_path": image_path,
        "category": badge_for(deal["discount"], rules, real_drop(deal)),
        "current": deal["price"],
        "reference": deal["reference"],
        "ref_label": REF_LABELS.get(deal.get("ref_kind") or "",
                                                                             "MÍNIMO 30 DÍAS ANTES"),
        "logo_path": DEAL_LOGO,
        "store": "Amazon",
        "days": 90,
        "jpeg_quality": 95,
    })


# ------------------------------------------------------------------ seguimiento

ENDED = "⛔ <b>YA NO ESTÁ A ESTE PRECIO</b> (comprobado a las {hour})"
SOLD_OUT = "🚫 <b>AGOTADO</b> (comprobado a las {hour})"  # ya no se puede comprar a ningún precio


def sin_historial(caption: str) -> str:
    """Quita de un texto ya publicado lo que se dejó de poner el 7/11/2026: la línea del mínimo histórico y
    el hashtag #MinimoHistorico (así, al marcar un post como terminado, no vuelven)."""
    lines = [line for line in caption.split("\n") if "Precio más bajo de su historia" not in line]
    return "\n".join(lines).replace(" #MinimoHistorico", "").replace("#MinimoHistorico", "")


def ended_caption(caption: str) -> str:
    """Texto del post terminado: sin enlace a Amazon ni estrellas (los posts antiguos aún las llevan)."""
    kept = [line for line in sin_historial(caption).split("\n")
            if not line.startswith(("🔗", "⭐", "🛒"))]
    while kept and not kept[-1].strip():
        kept.pop()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept))


def track_posts(tg, state: dict, now: datetime, rules: dict, log, dry: bool, fetch) -> None:
    horizon = now.timestamp() - float(rules["track_hours"]) * 3600
    live = [p for p in state.get("posts") or []
            if (p.get("t") or 0) >= horizon and not p.get("ended") and p.get("message_id") and p.get("jl_id")]
    live.sort(key=lambda p: p.get("checked") or p.get("t") or 0)
    for post in live[: int(rules["max_tracking_checks_per_run"])]:
        try:
            detail = live_check(post, fetch)
        except Exception as exc:
            post["checked"] = int(now.timestamp())
            log(f"  Seguimiento {post['asin']}: {exc}")
            continue
        post["checked"] = int(now.timestamp())
        price = detail.get("price")
        if not detail.get("full", True):
            # La ficha nueva de jimmyleaks no dice si hay stock: nunca se marca AGOTADO con ella.
            # Solo "ya no está a este precio" si su precio grande ha subido.
            page = detail.get("page_price")
            if page is None or page <= float(post["price"]) + 0.009:
                log(f"  Seguimiento {post['asin']}: sin datos de stock, lo dejo como está")
                continue
            detail = {"price": page, "in_stock": True}
            price = page
        if detail.get("in_stock") and price is not None and price <= float(post["price"]) + 0.009:
            log(f"  Seguimiento {post['asin']}: sigue a {euro(float(post['price']))}")
            continue
        log(f"  Seguimiento {post['asin']}: terminado (ahora {price}, stock {detail.get('in_stock')})")
        if dry or tg is None:
            continue
        # Sin stock (o sin precio): AGOTADO. En stock pero más caro que lo publicado: YA NO ESTÁ A ESTE PRECIO.
        notice = SOLD_OUT if (not detail.get("in_stock") or price is None) else ENDED
        caption = notice.format(hour=f"{now.astimezone(MADRID):%H:%M}") + "\n\n" + ended_caption(post["caption"])
        # Sin el de Amazon (un chollo terminado deja de enlazar a Amazon), pero se quedan los votos y WhatsApp.
        keep = {"reply_markup": ended_markup(rules, post)}
        try:
            if post.get("slides"):
                # Post en carrusel (mensaje enriquecido): se reescribe con las mismas fotos, ya subidas a Telegram.
                ids = [f"s{n}" for n in range(len(post["slides"]))]
                slides = "".join(f'<img src="tg://photo?id={i}"/>' for i in ids)
                tg.call("editMessageText", {"chat_id": post["chat"], "message_id": post["message_id"], "rich_message": {
                    "html": f"<tg-slideshow>{slides}</tg-slideshow>" + caption_to_rich_html(caption),
                    "media": [{"id": i, "media": {"type": "photo", "media": f}} for i, f in zip(ids, post["slides"])]},
                    **keep})
            else:
                edit_post_caption(tg, post, caption, keep["reply_markup"])
            post["ended"] = int(now.timestamp())
        except RuntimeError as exc:
            log(f"  No he podido marcar el post {post['message_id']}: {exc}")


def api_price_check(deal: dict, log=print) -> str:
    """Contrasta el chollo con la API oficial de Amazon justo antes de publicarlo.

    Devuelve el motivo de descarte, o "" si puede salir. Si Amazon da un precio más bajo, el chollo
    se publica con ese precio. Si la API no responde (cuenta aún en revisión, sin las 10 ventas…)
    se sigue con el precio de jimmyleaks y no se vuelve a llamar en esta ejecución."""
    global API
    if API is None:
        return ""
    try:
        live = API.get_item(deal["asin"])
    except ApiError as exc:
        if "429" in str(exc) or "TooManyRequests" in str(exc):
            # 12/11/2026: antes un 429 aquí apagaba la API el resto de la ejecución (~55 min sin buscar en
            # Amazon). Ahora se espera, se reintenta una vez y, si sigue, el chollo espera a la siguiente pasada.
            time.sleep(4)
            try:
                live = API.get_item(deal["asin"])
            except ApiError as again:
                return f"la API de Amazon no ha podido reconfirmar el precio ({str(again)[:60]}); lo intento luego"
        elif str(deal.get("jl_id") or "").startswith("amz-"):
            return f"la API de Amazon no ha podido reconfirmar el precio ({str(exc)[:60]})"
        else:
            log(f"  API de Amazon sin acceso todavía ({exc}). Sigo con jimmyleaks en esta ejecución.")
            API = None
            return ""
    if live is None or live.get("price") is None:
        if str(deal.get("jl_id") or "").startswith("amz-"):
            return "Amazon ya no da precio"
        log(f"  API de Amazon: sin precio para {deal['asin']} ({live}). Uso el de jimmyleaks.")
        return ""
    if any(word in live.get("availability", "") for word in ("OUT_OF_STOCK", "UNAVAILABLE")):
        return "Amazon lo da sin stock"
    price = float(live["price"])
    if price > deal["price"] + 0.009:
        return f"Amazon lo tiene a {euro(price)}, no a {euro(deal['price'])}"
    if price < deal["price"] - 0.009:
        log(f"  API de Amazon: {deal['asin']} está aún más barato ({euro(deal['price'])} → {euro(price)})")
        deal["price"] = price
        deal["discount"] = discount_pct(price, deal.get("reference"))
    deal["api_price"] = True
    log(f"  API de Amazon: {deal['asin']} confirmado a {euro(price)}")
    return ""


def listing_priority(item: dict, rules: dict | None = None) -> tuple:
    """Qué fichas abrir antes: las grandes bajadas (por tramos de 10 %), luego lo que más interesa y los mínimos históricos."""
    verdict = fold(item.get("verdict") or "")
    price, was = item.get("price") or 0, item.get("was") or 0
    drop = (was - price) / was if was and was > price else 0
    taste = interest(f"{item.get('brand') or ''} {item.get('title') or ''}", rules or {})
    score = -1 if taste["blocked"] else taste["score"]
    if score < 0:
        return (-1, -1, False, 0)
    return (int(drop * 10), score, "minimo historico" in verdict, item.get("ts") or 0)


# ------------------------------------------------------------------ pasada

def silence_alert(tg, state: dict, now: datetime, rules: dict, log=print, dry: bool = False) -> None:
    """Si pese a la hora garantizada lleva «aviso_silencio_minutos» sin publicar, te avisa por privado una vez
    (por ejemplo, la API de Amazon saturada). Un aviso por cada racha sin posts."""
    minutes = float(rules.get("aviso_silencio_minutos") or 0)
    last = max([p.get("t") or 0 for p in state.get("posts") or [] if not p.get("manual")] or [0])
    opened = now.astimezone(MADRID).replace(hour=int((rules.get("quiet_hours") or [0, 7])[1]), minute=0,
                                            second=0, microsecond=0).timestamp()
    since = max(last, opened)
    if not minutes or now.timestamp() - since < minutes * 60 or float(state.get("silence_alert_t") or 0) >= since:
        return
    state["silence_alert_t"] = int(now.timestamp())
    error = str(state.get("api_error") or "")
    queued = len(state.get("backlog") or [])
    if "429" in error:
        why = "la API de Amazon está saturada"
    elif queued:
        # 12/11/2026: antes decía «API saturada» por un error viejo que nunca se borraba; el motivo real era
        # que lo aprobado estaba en cola frenado por variedad (misma marca y tipo hace poco).
        why = (f"lo que encuentro no pasa las reglas y {queued} chollo{'s' if queued > 1 else ''} en cola "
               f"espera{'n' if queued > 1 else ''} por variedad (misma marca y tipo hace poco)")
    else:
        why = "no encuentro chollos que pasen las reglas de calidad"
    if rules.get("jimmyleaks", True) and float(state.get("jl_paused_until") or 0) > now.timestamp():
        why += "; Jimmyleaks sigue bloqueando al bot, solo busco con la API de Amazon"
    text = (f"⚠️ El canal free lleva {int((now.timestamp() - since) // 60)} min sin publicar: {why}. "
            f"Sigo buscando en cada pasada.")
    log(f"Aviso por privado: {text}")
    admin = admin_chat_id(state, rules, tg, log)
    if dry or tg is None or not admin:
        return
    try:
        tg.call("sendMessage", {"chat_id": admin, "text": text})
    except Exception as exc:  # el aviso nunca debe tumbar la pasada
        log(f"  No he podido avisarte por privado: {exc}")


def modo_evento(rules: dict, now: datetime, log=print) -> dict:
    """Evento de rebajas (27/11/2026, Black Friday): entre "desde" y "hasta" (días de Madrid, ambos incluidos)
    se aplican las reglas de "reglas" (más ritmo) y el historial propio compara con lo visto antes de
    "base_antes_de". Fuera de esas fechas no cambia nada, así que se apaga solo."""
    ev = rules.get("evento") or {}
    if not ev.get("enabled", True) or not ev.get("desde") or not ev.get("hasta"):
        return rules
    hoy = now.astimezone(MADRID).date().isoformat()
    if not (str(ev["desde"]) <= hoy <= str(ev["hasta"])):
        return rules
    out = {**rules, **(ev.get("reglas") or {})}
    base = str(ev.get("base_antes_de") or ev["desde"]).replace("-", "")
    out["_evento_antes_de"] = int(base) if base.isdigit() else None
    log(f"Modo evento: {ev.get('nombre') or 'rebajas'} (hasta el {ev['hasta']})")
    return out


def live_rules(rules: dict, test: bool) -> dict:
    """Con "album_solo_pruebas": true el álbum nuevo solo sale en las pruebas privadas; el canal sigue igual
    hasta que des el visto bueno y se quite esa línea de config.json."""
    if rules.get("album_solo_pruebas") and not test:
        return {**rules, "card_style": "clasica", "post_style": "tarjeta"}
    return rules


def run(args, cfg: dict, state: dict, now: datetime, tg=None, fetch=None, resolve_asin=None, log=print,
        cascade_loader=None) -> int:
    rules = live_rules(modo_evento(rules_from(cfg), now, log), bool(args.test_private))
    fetch = fetch or http_get
    resolve_asin = resolve_asin or asin_from_jl
    if not rules["tag"]:
        log("Falta affiliate_tag en config.json. No publico nada sin tu etiqueta.")
        return 2
    target = rules["chat_id"]
    if args.test_private:
        target = admin_chat_id(state, rules, tg, log)
        if not target:
            who = rules.get("admin_username") or "tu cuenta"
            log(f"Prueba privada: no encuentro el chat de @{str(who).lstrip('@')}. "
                f"Escribe /start a @cazaerroresAmazon_bot desde esa cuenta y repite la prueba.")
            return 2
        log(f"Prueba privada: envío solo a tu chat ({target}), nunca al canal.")
    dry = bool(args.dry_run or tg is None)
    if not args.test_private:
        track_posts(tg, state, now, rules, log, dry, fetch)
        if not args.ignore_limits:
            why = quota_reason(state, now, rules)
            if why:
                log(f"No publico: {why}.")
                return 0
    relaxed = False
    silence = float(rules.get("silence_minutes") or 0) * 60
    if silence and not args.test_private:
        last = max([p.get("t") or 0 for p in state.get("posts") or [] if not p.get("manual")] or [0])
        relaxed = now.timestamp() - last >= silence
        if relaxed:
            log(f"Modo sin silencios: {int((now.timestamp() - last) // 60)} min sin publicar; "
                f"admito desde -{rules.get('fallback_min_discount_top')} % en categorías estrella, "
                f"-{(rules.get('interest') or {}).get('any_category_fallback_min_discount', '—')} % en cualquier categoría "
                f"y -{rules.get('fallback_min_discount')} % en el resto de las top.")
    urgent = False
    last_resort = False
    family_from = 0.0
    hour_limit = float(rules.get("hora_garantizada_minutos") or 0) * 60
    if hour_limit and not args.test_private:
        last = max([p.get("t") or 0 for p in state.get("posts") or [] if not p.get("manual")] or [0])
        # Cuenta desde el último post o desde que abre el canal (a las 7:00 no hay que esperar a nada).
        opened = now.astimezone(MADRID).replace(hour=int((rules.get("quiet_hours") or [0, 7])[1]), minute=0,
                                                second=0, microsecond=0).timestamp()
        urgent = now.timestamp() - max(last, opened) >= hour_limit or (last < opened <= now.timestamp())
        if urgent:
            relaxed = True
            family_from = opened
            # Último recurso: «ultimo_recurso_minutos» después de la hora garantizada sin post, ni la familia bloquea.
            last_resort = (now.timestamp() - max(last, opened)
                           >= hour_limit + float(rules.get("ultimo_recurso_minutos", 15)) * 60)
            log(f"Hora garantizada: {int((now.timestamp() - last) // 60)} min sin publicar. Sale el mejor chollo "
                f"que haya aunque repita tipo o marca de hoy (nunca un producto ya publicado ni morralla).")
            silence_alert(tg, state, now, rules, log, dry)
    cascade = cascade_items(cfg, rules, now, log, cascade_loader, test=bool(args.dry_run or args.test_private))
    approved = find_deals(rules, state, now, fetch, resolve_asin, log, remember=not args.test_private,
                          relaxed=relaxed, cascade=cascade, urgent=urgent)
    if args.test_private:
        approved.sort(key=lambda pair: not pair[0].get("cascada"))  # en la prueba, primero los del premium
    last_label = next((p.get("label") for p in reversed(state.get("posts") or []) if p.get("label")), None)
    if not args.test_private:
        # Variedad: primero lo que no repite tipo de producto reciente y, después, lo que no repite la
        # categoría del último post (3 robots seguidos no; dos monitores seguidos tampoco).
        approved.sort(key=lambda pair: (bool(variety_reason(state, pair[1], now, rules)),
                                        bool(variety_reason(state, pair[1], now, rules, urgent=True,
                                                             family_from=family_from, last_resort=last_resort)),
                                        times_today(state, pair[1], now),
                                        bool(last_label) and pair[1].get("interest_label") == last_label))
    limit = int(rules["test_private_posts"] if args.test_private else rules["max_per_run"])
    sent = 0
    for item, deal in approved:
        if sent >= limit:
            break
        # Segunda lectura justo antes de enviar: mismo precio y todavía reciente.
        if item.get("amazon"):
            again = {"price": deal["price"], "in_stock": True}  # lo relee api_price_check, aquí abajo
        else:
            try:
                again = scanner.parse_detail(fetch(f"{JL}/es/dp/{item['id']}/"))
            except Exception as exc:
                log(f"  ✗ {deal['asin']} sin segunda lectura: {exc}")
                continue
        if deal.get("modo_listado") and not again.get("full", True):
            # Ficha nueva sin stock ni datos: solo se compara el precio grande (si lo hay). El stock lo mira la API.
            again = {"price": again.get("page_price") if again.get("page_price") is not None else deal["price"],
                     "in_stock": True}
        if again.get("price") is None or abs(float(again["price"]) - deal["price"]) > 0.009 or not again.get("in_stock"):
            log(f"  ✗ {deal['asin']} el precio ha cambiado ({deal['price']} → {again.get('price')})")
            continue
        if not args.test_private and recently_posted(state, deal["asin"], deal["price"], now, rules, deal["title"]):
            log(f"  ✗ {deal['asin']} el mismo producto acaba de salir en esta pasada")  # p. ej. dos ASIN del mismo Sony
            continue
        if not args.test_private:
            why = variety_reason(state, deal, now, rules, urgent=urgent, family_from=family_from,
                                 last_resort=last_resort)
            if why:
                log(f"  ⏸ {deal['asin']} {why}; espera en la cola")  # sigue en el backlog para más tarde
                continue
        why = api_price_check(deal, log)
        if why:
            log(f"  ✗ {deal['asin']} {why}")
            continue
        url = f"https://www.amazon.es/dp/{deal['asin']}?tag={rules['tag']}"
        caption = build_caption(deal, url, rules)
        if dry:
            log("  [prueba, no se envía]\n" + caption + f"\n[botón] {url}")
            sent += 1
            continue
        try:
            message = publish(tg, target, deal, rules, caption, url, log)
        except (OSError, ValueError) as exc:
            log(f"  ✗ {deal['asin']} sin tarjeta: {exc}")
            continue
        origin = " (descarte del premium)" if item.get("cascada") else ""
        log(f"  Enviado a {target} (mensaje {message['message_id']}){origin}: {clean_title(deal['title'], 70)}")
        sent += 1
        send_x_draft(tg, state, rules, deal, url, log, test=bool(args.test_private))
        mirror_whatsapp(deal, caption, rules, state, now, test=bool(args.test_private), log=log)
        if not args.test_private:
            record = {
                "asin": deal["asin"], "jl_id": deal["jl_id"], "price": deal["price"],
                "reference": deal["reference"], "t": int(now.timestamp()), "url": url, "chat": target,
                "message_id": int(message["message_id"]), "caption": caption, "title": deal["title"][:140], "photo_message_id": message.get("photo_message_id"), "slides": message.get("slides") or [],
                "texto_arriba": bool(message.get("texto_arriba")), "vista_previa": message.get("vista_previa") or "",
                "label": deal.get("interest_label") or "",
                "brand": deal.get("brand") or item.get("brand") or "",
            }
            if item.get("cascada"):
                record["origen"] = "premium"  # para medir cuánto aporta la cascada
            state.setdefault("posts", []).append(record)
        time.sleep(2)
    global BACKLOG
    BACKLOG = max(0, len(approved) - sent) if sent >= limit else 0
    if not args.test_private:
        # Lo aprobado que no cupo se guarda para la siguiente pasada: el feed general cambia tan rápido que
        # ese producto ya no estaría en los listados. Se vuelve a evaluar entero y con segunda lectura.
        posted = {p.get("jl_id") for p in state.get("posts") or []}
        state["backlog"] = [item for item, _ in approved if item.get("id") not in posted][: int(rules.get("backlog_max", 20))]
    if not sent:
        log("Nada que cumpla todas las reglas en esta pasada.")
    return 0


def cascade_items(cfg: dict, rules: dict, now: datetime, log=print, loader=None, test: bool = False) -> list[dict]:
    """Productos de Amazon que el premium descartó por no dar para revender, como items de listado.

    Nunca lo que el premium ha publicado o tiene esperando tu OK."""
    enabled = rules.get("cascade_enabled", True) and ((cfg or {}).get("cascada") or {}).get("enabled", True)
    if not enabled and not test:
        return []  # apagada: en el canal no entra nada; las pruebas sí la pueden ver
    branch = ((cfg or {}).get("cascada") or {}).get("branch") or cascada.DEFAULT_BRANCH
    if loader:
        entries = loader(log)
    else:
        entries = cascada.load(branch, log)
        if test:
            # Las pruebas también ven lo que dejan las pruebas del premium (rama aparte, nunca el canal).
            entries = entries + cascada.load(f"{branch}-prueba", log)
    if not entries:
        return []
    premium_posts = {str(p.get("id")) for p in load_json(PREMIUM_STATE, {}).get("posts") or [] if p.get("id")}
    max_age = float(rules.get("cascade_max_age_minutes") or 75) * 60
    items = []
    for entry in entries:
        item = dict(entry.get("item") or {})
        jl_id = str(item.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9]{4,12}", jl_id) or jl_id in premium_posts:
            continue
        if now.timestamp() - float(entry.get("t") or 0) > max_age or not cascada.reason_ok(entry.get("reason")):
            continue
        item["cascada"] = str(entry.get("reason") or "")
        items.append(item)
    if items:
        log(f"Cascada del premium: {len(items)} descartes recientes por no dar para revender")
    return items


def sources_for_run(rules: dict, now: datetime, state: dict | None = None) -> list[str]:
    """Las fuentes principales en cada pasada y el resto por turnos, para no cargar la web de golpe."""
    sources = list(rules.get("sources") or [])
    limit = int(rules.get("max_sources_per_run") or 0)
    core = int(rules.get("core_sources") or 0)
    if not limit or len(sources) <= limit:
        return sources
    fixed, rest = sources[:core], sources[core:]
    foco = foco_activo(rules, now)
    if foco.get("fuentes"):
        # Con foco del día se rota solo por los listados de esas categorías (tech y hogar), no por moda.
        rest = list(foco["fuentes"])
    take = max(0, limit - len(fixed))
    if not rest or not take:
        return fixed
    if state is not None:
        # Con pasadas cada pocos minutos se avanza por turno, no por reloj, para no repetir listados.
        turn = int(state.get("rotation") or 0)
        state["rotation"] = turn + 1
        start = (turn * take) % len(rest)
    else:
        start = (int(now.timestamp()) // 300 * take) % len(rest)
    return fixed + [rest[(start + i) % len(rest)] for i in range(min(take, len(rest)))]


def amazon_items(rules: dict, state: dict, now: datetime, log=print, relaxed: bool = False,
                 remember: bool = True, urgent: bool = False) -> list[dict]:
    """Desde el 10/11/2026 (jimmyleaks bloquea al bot con HTTP 403) el canal busca también directamente en
    Amazon con la API: unas búsquedas por ejecución de la lista de config (amazon_search.keywords), por turnos,
    pidiendo descuento grande. Devuelve items con la forma de los del listado, que pasan por las mismas reglas."""
    import buscador_amazon
    conf = rules.get("amazon_search") or {}
    if API is None or not conf.get("enabled"):
        return []
    listing = rules.get("modo_listado") or {}
    min_saving = float(listing.get("relaxed_min_discount" if relaxed else "min_discount") or 50)
    api_conf = rules.get("api_reglas") or {}
    if api_conf.get("enabled"):
        # Se pide a Amazon el ahorro mínimo de las categorías top: lo demás lo filtran las reglas de siempre.
        min_saving = float(api_conf.get("min_ahorro_busqueda_relajado" if relaxed else "min_ahorro_busqueda") or 25)
    mine = (taste_profile(state, rules, now).get("searches") or []) if (rules.get("gustos") or {}).get("buscar", True) else []
    keywords = mine + [k for k in conf.get("keywords") or [] if k not in mine]
    if (rules.get("moda") or {}).get("sin_busquedas"):
        # 12/11/2026: el free no busca ropa ni zapatillas (la lista es compartida con el premium, no se toca).
        keywords = [k for k in keywords if not es_moda(k, rules)]
    per_pass = int(conf.get("per_run") or 8)
    if urgent:
        # 12/11/2026: con Jimmyleaks bloqueado, la hora garantizada se quedaba sin candidatos (lo poco que salía
        # estaba frenado por variedad) y el free pasaba casi 2 h sin publicar. Cuando se acaba la hora sin post,
        # más búsquedas por pasada: hay API de sobra (premium en pausa) y las reglas de calidad no cambian.
        per_pass = int(conf.get("per_run_urgente") or per_pass * 2)
    cfg = {"affiliate_tag": rules.get("tag"), "error_min_discount": min_saving,
           "amazon_search": {**conf, "per_pass": per_pass, "keywords": keywords}}
    box = state if remember else {"amazon_search_index": state.get("amazon_search_index")}
    import historial
    learning = load_json(PREMIUM_STATE, {}).get("learning") or {}
    results = buscador_amazon.search(API, cfg, box, now, log=log, learning=learning)
    hist = state.setdefault("price_history", {}) if remember else dict(state.get("price_history") or {})
    for cand, _ in results:
        historial.record(hist, cand.get("asin"), cand.get("price"), now)
    if remember:
        state["price_history"] = historial.prune(hist, now)
    other = load_json(PREMIUM_STATE, {}).get("price_history") or {}
    generic = (rules.get("generic_brands") or ["generico", "genérico", "sin marca", "marca blanca"])
    items = []
    for cand, why in results:
        asin = cand.get("asin")
        price, was = cand.get("price"), cand.get("was")
        if not asin or price is None or not was or why in ("sin stock", "sin imagen", "sin precio en Amazon") \
                or why.startswith(("lo vende", "no es nuevo")):
            continue  # reglas de calidad: solo Amazon o la tienda oficial de la marca, y producto nuevo
        # Historial propio: si ya estuvo a este precio hace poco o el precio anterior está inflado, fuera;
        # con historial suficiente la referencia es su precio habitual, no el que pone el vendedor.
        import aprendizaje
        if aprendizaje.blocked(learning, cand):
            continue  # marca o vendedor que has rechazado varias veces en el premium
        brand = (cand.get("brand") or "").strip()
        trusted = {fold(b) for b in rules.get("trusted_brands") or []}
        known = bool(brand) and (fold(brand) in trusted or any(fold(brand).startswith(t + " ") for t in trusted))
        honest, hwhy, info = historial.check(asin, float(price), float(was), now, hist, other,
                                             min_drop_pct=min_saving, estable_ok=known,
                                             antes_de=rules.get("_evento_antes_de"))
        if hwhy:
            log(f"  ✗ amz-{asin} {clean_title(cand.get('title') or '', 50)}: {hwhy}")
            continue
        if honest:
            was = honest
        cand["history"] = info
        items.append({"id": f"amz-{asin}", "asin": asin, "amazon": True, "title": cand.get("title") or "",
                      "price": float(price), "was": float(was), "ts": int(now.timestamp()),
                      "brand": brand, "brand_ok": known,
                      "image": cand.get("image") or "", "basis_type": cand.get("basis_type") or "",
                      "seller": cand.get("seller") or "", "deal_badge": cand.get("deal_badge") or "",
                      "deal_end": cand.get("deal_end") or "", "history": cand.get("history") or {},
                      "sold_by_amazon": bool(cand.get("sold_by_amazon"))})
    log(f"  Amazon (API): {len(results)} con descuento grande, {len(items)} con precio anterior y stock")
    return items


def live_check(post: dict, fetch, cache: dict | None = None) -> dict:
    """Precio y stock de un post ya publicado: primero por la API de Amazon (vale para cualquier ASIN)
    y, si no hay API o no responde, por jimmyleaks cuando el post salió de allí.
    `cache` son las respuestas de la API ya pedidas en bloque (resumen de la noche)."""
    # sin jl_id (canales espejo, posts a mano) solo se puede comprobar con la API, como lo de Amazon
    from_amazon = str(post.get("jl_id") or "").startswith("amz-") or not post.get("jl_id")
    asin = str(post.get("asin") or "").upper()
    if cache is not None and asin in cache:
        live = cache[asin]
        return {"price": live.get("price"), "in_stock": bool(live.get("in_stock")),
                "image": live.get("image") or "", "full": True}
    if API is not None and asin and cache is None:
        try:
            live = API.get_item(post["asin"])
            if live is not None:
                return {"price": live.get("price"), "in_stock": bool(live.get("in_stock")),
                        "image": live.get("image") or "", "full": True}
            if from_amazon:
                return {"price": None, "in_stock": False, "full": True}
        except ApiError:
            if from_amazon:
                raise
    if from_amazon:
        raise RuntimeError("sin API de Amazon para comprobarlo")
    return scanner.parse_detail(fetch(f"{JL}/es/dp/{post['jl_id']}/"))


def find_deals(rules: dict, state: dict, now: datetime, fetch, resolve_asin, log, remember: bool = True,
               relaxed: bool = False, cascade: list | None = None, urgent: bool = False) -> list:
    """Busca en los listados y devuelve [(item, deal)] que cumplen todas las reglas, mejor descuento primero.

    `cascade` son productos que el premium descartó por no dar para revender: pasan exactamente
    por las mismas reglas, con la ficha releída aquí."""
    seen = state.setdefault("seen", {})
    recheck = float(rules["recheck_rejected_hours"]) * 3600
    max_age = float(rules["max_price_age_minutes"]) * 60
    pool: dict[str, dict] = {}

    def skip(item: dict) -> bool:
        last = seen.get(item["id"]) or {}
        same_price = last.get("price") is not None and abs(float(last["price"]) - float(item["price"])) < 0.01
        why = str(last.get("why") or "")
        # Descartes solo por descuento o por categoría (también los del modo listado): en modo sin silencios se revisan.
        low_discount_only = why.startswith("solo -") or (why.startswith("modo listado:") and "inflado" not in why)
        if last.get("why") == "sin precio en la ficha":
            return False  # descartes por la ficha nueva de jimmyleaks (9-10/11/2026): se vuelven a mirar
        # ya descartado a este mismo precio; si baja más, se vuelve a mirar
        return same_price and now.timestamp() - (last.get("t") or 0) < recheck and not (relaxed and low_discount_only)

    paused_until = float(state.get("jl_paused_until") or 0)
    jl_on = rules.get("jimmyleaks", True)
    sources = [] if (not jl_on or now.timestamp() < paused_until) else sources_for_run(rules, now, state if remember else None)
    if not jl_on:
        pass  # 12/11/2026: Jimmyleaks fuera (bloquea al bot). Todo sale de la API de Amazon.
    elif not sources and paused_until:
        log("  Jimmyleaks en pausa por bloqueo: solo Amazon")
    blocked, read_any = 0, False
    for url in sources:
        try:
            items = scanner.parse_listing(fetch(url))
            read_any = True
        except Exception as exc:
            log(f"  Listado {url}: {exc}")
            if ("403" in str(exc) or "429" in str(exc)) and not read_any:
                blocked += 1
                if blocked >= 2:
                    # Nos bloquea: insistir solo alarga el bloqueo. Se vuelve a probar en 30 min.
                    if remember:
                        state["jl_paused_until"] = now.timestamp() + 30 * 60
                    log("  Jimmyleaks bloquea al bot: lo dejo en pausa 30 min y sigo con Amazon")
                    break
            continue
        fresh = [i for i in items if i.get("ts") and now.timestamp() - i["ts"] <= max_age and i.get("price")]
        log(f"  Listado {url}: {len(items)} productos, {len(fresh)} vistos en la última hora")
        for item in fresh:
            if not skip(item):
                pool.setdefault(item["id"], item)
    if read_any:
        state.pop("jl_paused_until", None)
    # Con la hora a punto de acabarse, la cola vale más tiempo si la API de Amazon puede reconfirmar el precio
    # justo antes de publicar (api_price_check): mejor un buen chollo de hace 2 h que nada.
    backlog_age = max_age
    if urgent and API is not None:
        backlog_age = max(max_age, float(rules.get("backlog_urgent_max_minutes") or 0) * 60)
    for item in state.get("backlog") or []:
        if not jl_on and not item.get("amazon"):
            continue  # sin Jimmyleaks no se puede releer su ficha
        if item.get("id") and item.get("ts") and now.timestamp() - item["ts"] <= backlog_age and item.get("price"):
            again = dict(item)
            if item.get("amazon") and now.timestamp() - item["ts"] > max_age:
                again["ts"] = int(now.timestamp())  # solo con API: api_price_check lo relee antes de enviarlo
            pool.setdefault(item["id"], again)
    api_items = amazon_items(rules, state, now, log, relaxed, remember, urgent=urgent)
    for item in api_items:
        if not skip(item):
            pool.setdefault(item["id"], item)
    extra = 0
    for item in cascade or []:
        if not jl_on and not item.get("amazon"):
            continue  # los descartes del premium se releen en Jimmyleaks: sin él no entran
        if not item.get("ts") or now.timestamp() - item["ts"] > max_age or not item.get("price") or skip(item):
            continue
        if not float(rules["min_price_eur"]) <= float(item["price"]) <= float(rules["max_price_eur"]):
            continue  # ni se abre la ficha: no saldría por precio
        if item["id"] in pool:
            pool[item["id"]]["cascada"] = item["cascada"]
        else:
            pool[item["id"]] = item
            extra += 1
    ordered = sorted(pool.values(), key=lambda item: listing_priority(item, rules), reverse=True)
    ordered = [item for item in ordered if listing_priority(item, rules)[0] >= 0]
    budget = int(rules["max_details_per_run"])
    if not jl_on:
        chosen = [item for item in ordered if item.get("amazon")]  # no hay ficha que abrir: no gastan presupuesto
        ordered_jl = [item for item in ordered if not item.get("amazon")]
        chosen += ordered_jl[:budget]
    else:
        chosen = ordered[:budget]
    # Los descartes del premium tienen fichas propias por pasada: no quitan sitio a los listados.
    chosen += [item for item in ordered[budget:] if item.get("cascada")][: int(rules.get("cascade_max_details") or 0)]
    from_premium = sum(1 for item in chosen if item.get("cascada"))
    log(f"Candidatos a revisar: {len(ordered)}" + (f" ({from_premium} descartes del premium, {extra} que no salían en mis listados)"
                                                   if from_premium else ""))
    approved = []
    for item in chosen:
        if item.get("amazon"):
            detail = {"page_price": item["price"], "image": item.get("image"), "full": False}
        else:
            try:
                detail = scanner.parse_detail(fetch(f"{JL}/es/dp/{item['id']}/"))
            except Exception as exc:
                log(f"  Ficha {item['id']}: {exc}")
                continue
        if item.get("amazon"):
            if (rules.get("api_reglas") or {}).get("enabled"):
                why, deal = evaluate_amazon(item, rules, now, relaxed=relaxed)
            else:
                why, deal = evaluate_listing(item, detail, rules, now, relaxed=relaxed)
            if not why:
                import buscador_amazon
                line = buscador_amazon.deal_line(item.get("deal_badge") or "", item.get("deal_end") or "", now)
                if line:  # oferta oficial de Amazon: da urgencia y es un dato real
                    deal["extra_lines"] = [line] + list(deal.get("extra_lines") or [])
                import historial
                hline = historial.post_line(item.get("history"), float(deal["price"]))
                if hline:  # nuestro propio historial: por qué es buen precio, con datos
                    deal["extra_lines"] = list(deal.get("extra_lines") or []) + [hline]
            if not why and not item.get("brand_ok") and not (rules.get("api_reglas") or {}).get("enabled"):
                # Vendedores sin marca conocida inflan tanto el precio recomendado como el «mediano» (10/11/2026).
                why, deal = f"marca poco conocida ({item.get('brand') or 'sin marca'}): su precio anterior no es fiable", {}
        elif not detail.get("full", True) and (rules.get("modo_listado") or {}).get("enabled"):
            why, deal = evaluate_listing(item, detail, rules, now, relaxed=relaxed)
        else:
            why, deal = evaluate(item, detail, rules, now, relaxed=relaxed)
        if not why and item.get("cascada") and (scanner.has_size_variant(detail.get("name") or "")
                                                 or scanner.has_size_variant(item.get("title") or "")):
            why = "tiene tallas y no se puede comprobar el precio de cada una"
        if not why:
            why = value_reason(deal, rules)
        if not why:
            asin = item.get("asin") if item.get("amazon") else resolve_asin(item["id"])
            if not asin or not ASIN_RE.fullmatch(asin):
                why = "no he podido sacar el producto exacto de Amazon (ASIN)"
            else:
                deal["asin"] = asin
                if recently_posted(state, asin, deal["price"], now, rules, deal["title"]):
                    why = "ya publicado hace poco y no ha bajado más"
        if why and remember:
            # Solo se aparta lo descartado. Lo aprobado que no cabe en esta pasada sale en la siguiente.
            seen[item["id"]] = {"t": int(now.timestamp()), "why": why, "price": item.get("price")}
        label = clean_title(detail.get("name") or item.get("title") or "", 60)
        if why:
            log(f"  ✗ {item['id']} {label}: {why}")
            continue
        tag = " · descarte del premium" if item.get("cascada") else ""
        log(f"  ✓ {deal['asin']} {label}: {euro(deal['price'])} (-{deal['discount']:.0f}% vs {euro(deal['reference'])}){tag}")
        approved.append((item, deal))
    tastes = taste_profile(state, rules, now)
    approved.sort(key=lambda pair: deal_rank(pair[1], tastes), reverse=True)
    return approved


# ------------------------------------------------------------------ resumen de la noche

def closing_day(now: datetime, rules: dict):
    """El día que cierra el resumen: el de hoy, o el de ayer si GitHub lo lanza ya de madrugada."""
    local = now.astimezone(MADRID)
    hour = int(str(rules.get("summary_time") or "23:59").split(":")[0])
    return (local - timedelta(days=1)).date() if local.hour < 12 <= hour else local.date()


def seconds_until_summary(state: dict, now: datetime, rules: dict) -> float | None:
    """Segundos hasta el resumen de hoy si aún no ha salido (negativo si ya es la hora); None si ya salió
    o si quedan más de `summary_stay_awake_minutes` (el canal se queda despierto ese rato para mandarlo)."""
    local = now.astimezone(MADRID)
    hour, minute = (int(x) for x in str(rules.get("summary_time") or "23:59").split(":"))
    day = closing_day(now, rules)
    if state.get("summary_sent") == day.isoformat():
        return None
    target = datetime(day.year, day.month, day.day, hour, minute, tzinfo=MADRID)
    left = (target - local).total_seconds()
    window = int(rules.get("summary_window_minutes") or 100) * 60
    awake = float(rules.get("summary_stay_awake_minutes") or 40) * 60
    if left > awake or left <= -window:
        return None
    return left


def summary_items(state: dict, now: datetime, rules: dict, fetch, log, limit: int = 10) -> list[dict]:
    """Los posts del día que siguen activos (vuelve a mirar el precio), mejor descuento primero."""
    today = closing_day(now, rules)
    items, unverified = [], []
    todays = [post for post in state.get("posts") or []
              if not post.get("ended") and (post.get("jl_id") or post.get("asin"))
              # 07/12/2026: también lo que llega de los canales espejo (sin jl_id). Desde que se dejó jimmyleaks
              # solo contaba 1 post al día y el resumen no salía por no llegar al mínimo de 3.
              and datetime.fromtimestamp(post.get("t") or 0, timezone.utc).astimezone(MADRID).date() == today]
    cache = None
    if API is not None and todays:
        try:
            cache = API.get_items([post["asin"] for post in todays])
            log(f"  Resumen: {len(cache)} de {len(todays)} releídos con la API de Amazon")
        except Exception as exc:
            log(f"  Resumen: la API de Amazon no responde ({exc}); pruebo uno a uno")
    for post in todays:
        try:
            detail = live_check(post, fetch, cache)
        except Exception as exc:
            # Salió hoy y el canal no lo ha marcado como agotado: va con el precio publicado.
            # (El 10/11/2026 jimmyleaks bloqueó a GitHub y el resumen se quedó vacío por esto.)
            log(f"  Resumen: no he podido releer {post['asin']} ({exc}); va con el precio publicado")
            unverified.append(post["asin"])
            detail = {"price": float(post["price"]), "in_stock": True, "image": post.get("image") or ""}
        price = detail.get("price")
        if not detail.get("in_stock") or price is None or price > float(post["price"]) + 0.009:
            log(f"  Resumen: {post['asin']} ya no está a {post['price']} €; fuera")
            continue
        items.append({"asin": post["asin"], "title": post.get("title") or "", "price": float(price),
                      "reference": float(post["reference"]), "url": post["url"],
                      "image": detail.get("image") or "",
                      "discount": discount_pct(float(price), float(post["reference"]))})
    if unverified:
        log(f"  Resumen: {len(unverified)} sin poder releer (van con el precio publicado)")
    items.sort(key=lambda item: item["discount"], reverse=True)
    return items[:limit]


NUMBERS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]


def build_summary(items: list[dict], now: datetime, test: bool = False, header: str = "", intro: str = "",
                  notes: list | None = None, closing: str | None = None) -> str:
    """Resumen de la noche. Con header/intro/notes/closing sirve también para un resumen manual (recopilaciones)."""
    e = html.escape
    hour = now.astimezone(MADRID).strftime("%H:%M")
    lines = []
    if test:
        lines += ["🧪 <b>PRUEBA</b> · así saldría el resumen", ""]
    lines += [f"<b>{e(header)}</b>" if header else "🌙 <b>CERRAMOS EL DÍA · LO MEJOR DE HOY EN AMAZON</b>", "",
              e(intro) if intro else f"Los {len(items)} chollos más bestias de hoy que siguen activos ahora mismo 👇", ""]
    if notes:
        lines += [e(str(n)) for n in notes] + [""]
    for index, item in enumerate(items):
        num = NUMBERS[index] if index < len(NUMBERS) else f"{index + 1}."
        lines.append(f"{num} <b>{e(clean_title(item['title'], 70))}</b>")
        lines.append(f"💰 <b>{e(euro(item['price']))}</b>  <s>{e(euro(item['reference']))}</s>  "
                     f"📉 <b>-{round(item['discount'])} %</b>")
        lines.append(f'🔗 <a href="{e(item["url"], quote=True)}">Ver en Amazon</a>')
        lines.append("")
    lines.append(f"🕒 Precios a las {hour} · pueden cambiar")
    if closing is None:
        lines.append("😴 Mañana a las 7:00 volvemos con más chollos. Activa las notificaciones 🔔")
    elif closing:
        lines.append(e(closing))
    lines.append("")
    lines.append(PUBLI)
    return "\n".join(lines)


def make_summary_collage(items: list[dict], download=None, max_products: int = 5, now: datetime | None = None,
                         canal: str = "cazachollos") -> Path | None:
    """Imagen del resumen de la noche: top 5 del día con la línea gráfica de las tarjetas (marco naranja con la
    pestaña del canal, 26/11/2026, resumen_imagen.py). Sin fotos de Amazon. None con menos de 2 chollos.
    `download` queda por compatibilidad."""
    import resumen_imagen
    nombre = "resumen.jpg" if canal == "cazachollos" else f"resumen_{canal}.jpg"
    cuando = (now or datetime.now(MADRID)).astimezone(MADRID)
    try:  # 07/12/2026, Enrique: el top 5 en formato «bento» con las fotos de los productos (top5_bento.py)
        import top5_bento
        hecho = top5_bento.crear(items[:max_products], cuando, OUTPUT / nombre, canal)
        if hecho:
            return hecho
    except Exception as exc:
        print(f"Resumen: el top 5 nuevo no ha salido ({exc}); va el de antes")
    return resumen_imagen.crear_resumen(items, cuando, OUTPUT / nombre, canal, max_products)


def video_resumen(items: list[dict], now: datetime, out: Path, canal: str, maximo: int) -> Path | None:
    """Top 5 animado: el formato «bento» (07/12/2026) y, si falla, el de antes."""
    try:
        import top5_bento
        hecho = top5_bento.crear_video(items[:maximo], now, out, canal)
        if hecho:
            return hecho
    except Exception as exc:
        print(f"Resumen: el top 5 animado nuevo no ha salido ({exc}); va el de antes")
    import resumen_imagen
    return resumen_imagen.crear_video(items, now, out, canal, maximo)


def top5_x(items: list[dict], now: datetime, log=print) -> None:
    """07/12/2026, Enrique: el top 5 de la noche también en X (@Huntzenn), programado para la mañana siguiente
    (a las 23:59 casi nadie lo ve), con la imagen «bento» titulada «de ayer». Nunca bloquea nada."""
    try:
        import buffer_x
        import top5_bento
        if not buffer_x.clave():
            return
        from datetime import timedelta
        manana = (now.astimezone(MADRID) + timedelta(days=1)).replace(hour=8, minute=43, second=0, microsecond=0)
        if now.astimezone(MADRID).hour < 6:  # si el resumen sale pasada la medianoche, «mañana» es hoy
            manana = now.astimezone(MADRID).replace(hour=8, minute=43, second=0, microsecond=0)
        n = min(5, len(items))
        img = top5_bento.crear(items[:5], now.astimezone(MADRID), OUTPUT / "top5_x.jpg", "cazachollos",
                               f"TOP {n} chollos de ayer")
        if not img:
            log("X: el top 5 no ha salido (imagen)")
            return
        texto = (f"Esto es lo mejor que pasó ayer por Caza Chollos 🔥\n\n"
                 f"Son precios de anoche a las {now.astimezone(MADRID):%H:%M}, así que alguno puede haber volado ya, "
                 f"pero merece la pena echarles un ojo 👀\n\n"
                 f"Y si queréis enteraros al momento, el canal es gratis 👉 t.me/cazachollos_com")
        post_id = buffer_x.programar(texto, manana.isoformat(), img)
        log(f"X: top 5 programado para las {manana:%d/%m %H:%M} ({post_id})")
        buffer_x._privado(f"📅 Top 5 programado en X para el {manana:%d/%m a las %H:%M}\n\n{texto}")
    except Exception as exc:
        log(f"X: el top 5 no se ha programado ({exc})")


def visible_len(text_html: str) -> int:
    """Caracteres que cuenta Telegram en un pie de foto con HTML (máximo 1024)."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text_html)))


def run_summary(args, cfg: dict, state: dict, now: datetime, tg=None, fetch=None, resolve_asin=None, log=print) -> int:
    rules = rules_from(cfg)
    fetch = fetch or http_get
    local = now.astimezone(MADRID)
    hour, minute = (int(x) for x in str(rules.get("summary_time") or "23:59").split(":"))
    day = closing_day(now, rules)
    if not args.ignore_limits:
        target = datetime(day.year, day.month, day.day, hour, minute, tzinfo=MADRID)
        window = timedelta(minutes=int(rules.get("summary_window_minutes") or 100))
        if not (target <= local < target + window):
            log(f"Resumen: no es la hora ({local:%H:%M}); se manda a las {hour:02d}:{minute:02d}.")
            return 0
        if state.get("summary_sent") == day.isoformat():
            log("Resumen: ya enviado hoy.")
            return 0
    items = summary_items(state, now, rules, fetch, log, int(rules.get("summary_size") or 10))
    if args.test_private and len(items) < 5:
        # En la prueba, si hoy aún hay pocos posts, se completa con chollos que cumplen las reglas ahora.
        for item, deal in find_deals(rules, state, now, fetch, resolve_asin or asin_from_jl, log, remember=False):
            if len(items) >= 8 or any(x["asin"] == deal["asin"] for x in items):
                continue
            items.append({"asin": deal["asin"], "title": deal["title"], "price": deal["price"],
                          "reference": deal["reference"], "discount": deal["discount"],
                          "image": deal.get("image") or "",
                          "url": f"https://www.amazon.es/dp/{deal['asin']}?tag={rules['tag']}"})
        items.sort(key=lambda item: item["discount"], reverse=True)
    if len(items) < int(rules.get("summary_min_items") or 3) and not args.test_private:
        log(f"Resumen: solo {len(items)} chollos activos hoy; no mando lista.")
        state["summary_sent"] = day.isoformat()
        return 0
    if not items:
        log("Resumen: nada que listar.")
        return 0
    text = build_summary(items, now, test=bool(args.test_private))
    target = admin_chat_id(state, rules, tg, log) if args.test_private else rules["chat_id"]
    if args.dry_run or tg is None:
        log("[prueba, no se envía]\n" + text)
        return 0
    # 26/11/2026: imagen (top 5 con la línea gráfica de las tarjetas) y texto en un mismo post. Si el texto no cabe
    # en el pie de foto (1024 caracteres) o la imagen falla, sale como antes: el texto y luego la imagen.
    collage = None
    try:
        collage = make_summary_collage(items, now=now)
    except Exception as exc:
        log(f"Resumen: no he podido hacer la imagen ({exc})")
    message = None
    # 06/12/2026, Enrique: el top animado (se ve como GIF) con el texto en el mismo post. Si el texto no cabe en el
    # pie (1024) o algo falla, sale como antes con la imagen fija.
    if collage and rules.get("resumen_animado", True) and visible_len(text) <= 1024:
        try:
            import animacion
            import resumen_imagen
            mp4 = video_resumen(items, now.astimezone(MADRID), OUTPUT / "resumen.mp4", "cazachollos",
                                int(rules.get("summary_size") or 5))
            if mp4:
                token = tg.base.split("/bot", 1)[1].rstrip("/")
                message = animacion.enviar(token, target, mp4, text)
                log(f"Resumen enviado a {target} (mensaje {message.get('message_id')}) con {len(items)} chollos, "
                    "animado y con el texto en el mismo post.")
        except Exception as exc:
            log(f"Resumen: sin animación ({exc}); va la imagen fija")
            message = None
    import imagen_publica  # 30/11/2026: la imagen dentro del texto, como Chollometro (y sin el límite de 1024)
    if message is None:
        message = imagen_publica.enviar(tg, target, collage, text, None, f"resumen-{day.isoformat()}", log) \
            if collage and rules.get("imagen_en_texto") else None
        if message:
            log(f"Resumen enviado a {target} (mensaje {message.get('message_id')}) con {len(items)} chollos, "
                "con la imagen dentro del texto.")
    if message:
        pass
    elif collage and visible_len(text) <= 1024:
        message = tg.send_photo(target, collage, text)
        log(f"Resumen enviado a {target} (mensaje {message.get('message_id')}) con {len(items)} chollos, "
            "imagen y texto en el mismo post.")
    else:
        message = tg.call("sendMessage", {"chat_id": target, "text": text, "parse_mode": "HTML",
                                          "disable_web_page_preview": True})
        log(f"Resumen enviado a {target} (mensaje {message.get('message_id')}) con {len(items)} chollos.")
        if collage:
            try:
                tg.send_photo(target, collage, "🔔 Mañana a las 7:00 más chollos en @cazachollos_com")
                log("Resumen: imagen de cierre enviada aparte (el texto no cabía en el pie).")
            except Exception as exc:
                log(f"Resumen: no he podido mandar la imagen de cierre ({exc})")
    if not args.test_private:
        state["summary_sent"] = day.isoformat()
        top5_x(items, now, log)
    # Canal de WhatsApp (16/11/2026): el mismo top del día. Nunca bloquea ni repite el de Telegram.
    try:
        import whatsapp
        wa_items = items[:int(rules.get("whatsapp_size") or whatsapp.MAX_ITEMS)]
        try:
            wa_collage = make_summary_collage(wa_items, now=now, canal="whatsapp") or collage
        except Exception:
            wa_collage = collage
        wa_video = None
        if rules.get("resumen_animado", True):
            try:
                import resumen_imagen
                wa_video = video_resumen(wa_items, now.astimezone(MADRID),
                                                      OUTPUT / "resumen_whatsapp.mp4", "whatsapp", len(wa_items))
            except Exception as exc:
                log(f"Resumen: sin animación para WhatsApp ({exc})")
        whatsapp.publish_summary(wa_items, wa_collage, now, video=wa_video,
                                 test=bool(args.test_private), tag=whatsapp.DEFAULT_TAG,  # 02/12/2026: su ID propio
                                 invite=rules.get("whatsapp_invite") or whatsapp.DEFAULT_INVITE, log=log,
                                 state=state, budget=int(rules.get("whatsapp_monthly_budget") or 950))
    except Exception as exc:
        log(f"Resumen: WhatsApp falló ({exc}); Telegram ya ha salido")
    return 0


def manual_deal(spec: dict, rules: dict, resolve=None) -> dict:
    """Chollo escrito a mano a partir de la ficha (captura). Comprueba que los datos tienen sentido.

    Acepta el ASIN, una URL amazon.es/dp/… o un enlace corto (link.amazon, amzn.eu, amzn.to), que se
    resuelve aquí mismo; si el enlace corto lleva a otro producto que el ASIN indicado, no se publica."""
    import affiliate
    asin = str(spec.get("asin") or "").strip().upper()
    url = str(spec.get("url") or "").strip()
    if url:
        final = url
        if affiliate.is_short_link(url):
            final = (resolve or affiliate.resolve_redirects)(url)
        got = affiliate.extract_asin(final) or ""
        if asin and got and got != asin:
            raise ValueError(f"el enlace lleva al producto {got} y no a {asin}")
        asin = asin or got
    if not ASIN_RE.fullmatch(asin):
        raise ValueError("falta un ASIN válido (10 caracteres) o una URL amazon.es/dp/…")
    title = str(spec.get("title") or "").strip()
    price = float(spec["price"])
    reference = float(spec["reference"])
    if not title:
        raise ValueError("falta el título")
    if excluido_amazon(title):
        raise ValueError(f"producto excluido de Amazon Afiliados en la UE ({excluido_amazon(title)})")
    if price <= 0 or reference <= price:
        raise ValueError("el precio de referencia tiene que ser mayor que el precio actual")
    pct = discount_pct(price, reference)
    if pct > float(rules.get("max_discount_pct") or 95):
        raise ValueError(f"descuento de -{pct:.0f} %: revisa los datos")
    ref_kind = spec.get("ref_kind") or ""
    min_30 = float(spec["min_30"]) if spec.get("min_30") else None
    # Contra el PVP nunca es ERROR DE PRECIO por sí solo: la cabecera la decide la bajada real frente al mínimo de 30 días.
    drop_30 = discount_pct(price, min_30) if min_30 else (0.0 if ref_kind in ("pvp", "vendedor") else None)
    return {
        "min_30": min_30, "drop_30": drop_30,
        "asin": asin, "jl_id": "", "title": title, "price": price, "reference": reference,
        "median_90": float(spec.get("habitual") or 0), "discount": pct,
        "historical_low": bool(spec.get("historical_low")), "rating": spec.get("rating"),
        "reviews": spec.get("reviews"), "image": spec.get("image") or "", "seen_ts": int(time.time()),
        "seen_hhmm": spec.get("seen_at") or "", "extra_lines": list(spec.get("lines") or []),
        # Nunca el enlace corto tal cual: puede llevar dentro el subtag de otro (ppr-es-… de Pepper). Sale /dp/ASIN?tag=.
        "short_url": "",
        "interest": 0, "interest_label": "", "ref_kind": spec.get("ref_kind") or "",
        "white_canvas": bool(spec.get("fondo_blanco")),
        "keepa": bool(spec.get("keepa")),
        "marco": bool(spec.get("marco")),
    }


def spec_from_jl(spec: dict, rules: dict, now: datetime, fetch=None, resolve_asin=None, log=print) -> dict:
    """Completa un post manual con la ficha de Jimmyleaks: precio y stock de ahora, ASIN, foto, opiniones e historial.

    La referencia es el mínimo de los 30 días anteriores a la bajada si da una rebaja de al menos un 10 %;
    si no, el precio medio de los 90 días, y el post lo dice así. Si el precio ya no es el indicado, no se publica."""
    fetch = fetch or http_get
    jl_id = str(spec["jl_id"]).strip()
    detail = scanner.parse_detail(fetch(f"{JL}/es/dp/{jl_id}/"))
    price = detail.get("price")
    if price is None or not detail.get("in_stock"):
        raise ValueError("sin precio o sin stock en la ficha ahora mismo")
    if spec.get("price") is not None and abs(float(spec["price"]) - float(price)) > 0.009:
        raise ValueError(f"el precio ha cambiado ({spec['price']} → {price})")
    asin = spec.get("asin") or (resolve_asin or asin_from_jl)(jl_id)
    if not asin:
        raise ValueError("no he podido sacar el ASIN de Amazon")
    hist = history_reference(amazon_series(detail.get("series")), float(price), now.astimezone(MADRID).date())
    min30 = hist.get("min_30") if hist.get("ok") else None
    avg90 = (hist.get("reference") if hist.get("ok") else None) or detail.get("avg90")
    out = dict(spec, asin=asin, price=float(price), image=spec.get("image") or detail.get("image") or "",
               title=spec.get("title") or detail.get("name") or "")
    pvp = float(spec.get("pvp") or 0)
    real_ok = not min30 or discount_pct(float(price), min30) >= 10
    if pvp > float(price) and real_ok:
        # Post a mano frente al PVP recomendado (como el bot automático): solo con bajada real de verdad.
        out.update(reference=pvp, ref_kind="pvp", min_30=float(min30) if min30 else None)
    elif min30 and discount_pct(float(price), min30) >= 10:
        out.update(reference=float(min30), habitual=float(avg90 or 0))
    elif avg90 and float(avg90) > float(price) and not min30:
        # Sin la línea del mínimo de 30 días (quitada el 7/11/2026), la media de 90 solo vale si no hay
        # precios recientes: si hace poco estuvo cerca de este precio, "Antes" engañaría y no se publica.
        out.update(reference=float(avg90), ref_kind="media90")
    else:
        raise ValueError(f"sin rebaja real (mínimo 30 días {min30}, media 90 días {avg90})")
    low = detail.get("low")
    out.setdefault("historical_low", bool(low and float(price) <= float(low) + 0.009))
    out.setdefault("rating", detail.get("rating"))
    out.setdefault("reviews", detail.get("reviews"))
    checked = None
    try:
        checked = datetime.fromisoformat(str(detail.get("modified")).replace("Z", "+00:00"))
        checked = checked if checked.tzinfo else checked.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    if checked is None:
        raise ValueError("la ficha no dice cuándo se comprobó el precio")
    age = (now - checked).total_seconds() / 60
    if age > float(rules.get("manual_max_price_age_minutes") or 180):
        raise ValueError(f"precio comprobado hace {age:.0f} min: demasiado viejo para publicarlo")
    if not out.get("seen_at"):
        out["seen_at"] = f"{checked.astimezone(MADRID):%H:%M}"
    log(f"Ficha {jl_id}: {price} € · mínimo 30 días {min30} · media 90 días {avg90} · ASIN {asin}")
    return out



def run_manual_summary(args, spec: dict, rules: dict, state: dict, now: datetime, tg=None, log=print) -> int:
    """Resumen hecho a mano con el formato del resumen de la noche (p. ej. una recopilación de chollos).

    JSON: {"resumen": true, "titulo": "…", "intro": "…", "notas": ["…"], "cierre": "…",
           "items": [{"asin"|"url", "title", "price", "reference"}, …]}. Enlaces con el afiliado del canal."""
    import affiliate
    items = []
    for raw in spec.get("items") or []:
        asin = str(raw.get("asin") or affiliate.extract_asin(str(raw.get("url") or "")) or "").strip().upper()
        if not ASIN_RE.fullmatch(asin):
            raise ValueError(f"ASIN no válido en {raw}")
        title, price, reference = str(raw.get("title") or "").strip(), float(raw["price"]), float(raw["reference"])
        if not title or price <= 0 or reference <= price:
            raise ValueError(f"datos no válidos en {asin}")
        if excluido_amazon(title):
            raise ValueError(f"{asin} excluido de Amazon Afiliados ({excluido_amazon(title)})")
        items.append({"asin": asin, "title": title, "price": price, "reference": reference,
                      "discount": discount_pct(price, reference), "image": raw.get("image") or "",
                      "url": f"https://www.amazon.es/dp/{asin}?tag={rules['tag']}"})
    if not items:
        raise ValueError("el resumen no lleva productos")
    items.sort(key=lambda item: item["discount"], reverse=True)
    text = build_summary(items, now, test=bool(args.test_private), header=spec.get("titulo") or "",
                         intro=spec.get("intro") or "", notes=spec.get("notas") or [], closing=spec.get("cierre", ""))
    if len(text) > 4096:
        raise ValueError(f"el resumen ocupa {len(text)} caracteres (máximo 4096): pártelo en dos")
    target = admin_chat_id(state, rules, tg, log) if args.test_private else rules["chat_id"]
    if args.dry_run or tg is None:
        log("[prueba, no se envía]\n" + text)
        return 0
    if not target:
        log("Post manual: no encuentro tu chat privado. Escribe /start al bot y repite.")
        return 2
    message = tg.call("sendMessage", {"chat_id": target, "text": text, "parse_mode": "HTML",
                                      "disable_web_page_preview": True})
    where = "tu chat (prueba)" if args.test_private else target
    log(f"Post manual enviado a {where} (mensaje {message.get('message_id')}): resumen con {len(items)} chollos")
    if os.environ.get("WHAPI_TOKEN"):
        try:
            import whatsapp
            whatsapp.publish_text(text, state, now, rules, test=bool(args.test_private), log=log)
        except Exception as exc:
            log(f"  WhatsApp: falló ({exc}); Telegram ya ha salido")
    return 0

def run_manual(args, cfg: dict, state: dict, now: datetime, tg=None, log=print) -> int:
    rules = live_rules(rules_from(cfg), bool(args.test_private))
    if not rules["tag"]:
        log("Falta affiliate_tag en config.json.")
        return 2
    try:
        spec = json.loads(args.manual)
        if isinstance(spec, dict) and spec.get("resumen"):
            return run_manual_summary(args, spec, rules, state, now, tg, log)
        if spec.get("jl_id"):
            spec = spec_from_jl(spec, rules, now, log=log)
        deal = manual_deal(spec, rules)
    except (ValueError, KeyError, TypeError, json.JSONDecodeError, OSError) as exc:
        log(f"Post manual: datos no válidos ({exc}).")
        return 2
    url = f"https://www.amazon.es/dp/{deal['asin']}?tag={rules['tag']}"
    caption = build_caption(deal, url, rules)
    target = admin_chat_id(state, rules, tg, log) if args.test_private else rules["chat_id"]
    if not target:
        log("Post manual: no encuentro tu chat privado. Escribe /start al bot y repite.")
        return 2
    if args.dry_run or tg is None:
        log("[prueba, no se envía]\n" + caption + f"\n[botón] {url}")
        return 0
    message = publish(tg, target, deal, rules, caption, url, log)
    send_x_draft(tg, state, rules, deal, url, log, test=bool(args.test_private), manual=True)
    mirror_whatsapp(deal, caption, rules, state, now, test=bool(args.test_private), manual=True, log=log)
    where = "tu chat (prueba)" if args.test_private else target
    log(f"Post manual enviado a {where} (mensaje {message['message_id']}): {clean_title(deal['title'], 70)}")
    if not args.test_private:
        state.setdefault("posts", []).append({
            "asin": deal["asin"], "jl_id": "", "price": deal["price"], "reference": deal["reference"],
            "t": int(now.timestamp()), "url": url, "chat": target, "message_id": int(message["message_id"]), "photo_message_id": message.get("photo_message_id"), "slides": message.get("slides") or [],
            "texto_arriba": bool(message.get("texto_arriba")), "vista_previa": message.get("vista_previa") or "",
            "caption": caption, "title": deal["title"][:140], "manual": True,
            "brand": deal.get("brand") or known_brand(deal["title"], rules),
        })
    return 0


def main() -> int:
    global API
    parser = argparse.ArgumentParser(description="Canal @cazachollos_com: solo Amazon, precio verificado")
    parser.add_argument("--dry-run", action="store_true", help="Lo revisa todo pero no envía nada")
    parser.add_argument("--test-private", action="store_true", help="Hasta 3 ejemplos a tu chat, nunca al canal")
    parser.add_argument("--ignore-limits", action="store_true", help="Salta cupos y horario (pruebas)")
    parser.add_argument("--resumen", action="store_true", help="Manda el resumen de la noche (a las 23:59)")
    parser.add_argument("--manual", default="", help="Post hecho a mano (JSON con asin, title, price, reference…)")
    parser.add_argument("--x-texto", default="", help="Solo te manda por privado este texto listo para X")
    parser.add_argument("--x-url", default="", help="Enlace para la vista previa del texto de X")
    parser.add_argument("--x-auto", default="", help="Enlace o ASIN de Amazon: monta el post de X (formato Caza "
                                                     "Errores: GIF + copy) y te lo manda por privado")
    parser.add_argument("--x-precio", type=float, default=0, help="Precio de la ficha (si no, el de la API)")
    parser.add_argument("--x-antes", type=float, default=0, help="Precio de referencia (si no, el PVP de la API)")
    parser.add_argument("--x-titulo", default="", help="Nombre del producto para el titular de X")
    parser.add_argument("--whatsapp-ultimo", action="store_true",
                        help="Prueba: manda al canal de WhatsApp el último chollo de Telegram que sigue activo")
    parser.add_argument("--merge-state", default="", help="Junta la memoria local con la de este fichero y sale")
    parser.add_argument("--loop", type=int, default=1, help="Pasadas seguidas en esta ejecución")
    parser.add_argument("--every", type=int, default=300, help="Segundos entre pasadas con --loop")
    parser.add_argument("--busy-every", type=int, default=0,
                        help="Segundos hasta la siguiente pasada si quedaron chollos aprobados sin publicar")
    parser.add_argument("--minutes", type=float, default=0,
                        help="Repite pasadas durante estos minutos (en lugar de un número fijo con --loop)")
    args = parser.parse_args()
    cfg = load_json(CONFIG_PATH, {})
    state = load_json(STATE_PATH, {"posts": [], "seen": {}})
    if args.merge_state:
        remote = load_json(Path(args.merge_state), {})
        merged = merge_states(state, remote)
        save_state(merged)
        print(f"Memoria juntada: {len(merged['posts'])} posts ({len(state.get('posts') or [])} locales, "
              f"{len(remote.get('posts') or [])} en GitHub).")
        return 0
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token and not args.dry_run:
        print("Falta TELEGRAM_BOT_TOKEN", file=sys.stderr)
        return 2
    tg = scanner.Telegram(token) if token else None
    now = datetime.now(timezone.utc)
    print(f"== {now.astimezone(MADRID):%Y-%m-%d %H:%M} ==")
    if args.x_texto:
        code = send_x_text(tg, cfg, state, args.x_texto, args.x_url)
    elif args.x_auto:
        rules = rules_from(cfg)
        data, why = x_auto_data(args.x_auto, rules, price=args.x_precio or None, reference=args.x_antes or None,
                                title=args.x_titulo)
        if not data:
            print(f"No he podido montar el post de X: {why}", file=sys.stderr)
            code = 1
        elif args.dry_run:
            import aviso_x
            import secciones
            print(aviso_x.copy_x(aviso_x.titulo_x(data["title"]), data["price"], data["reference"],
                                 aviso_x.enlace_con_tag(data["url"], data["asin"], canal="cazachollos"), secciones.seccion(data["title"])))
            code = 0
        else:
            admin = admin_chat_id(state, rules, tg)
            if not admin:
                print("No encuentro tu chat privado con el bot: escríbele algo y vuelve a lanzarlo")
                code = 1
            else:
                send_x_errores(tg, admin, data["title"], data["price"], data["reference"], data["url"], data["asin"])
                code = 0
    elif args.manual:
        code = run_manual(args, cfg, state, now, tg=tg)
    elif args.whatsapp_ultimo:
        API = CreatorsAPI.from_env(rules_from(cfg).get("tag") or "")
        code = run_whatsapp_last(cfg, state, now)
    elif args.resumen:
        API = CreatorsAPI.from_env(rules_from(cfg).get("tag") or "")
        print("Resumen: precios releídos " + ("con la API de Amazon" if API else "sin la API de Amazon (faltan secretos)"))
        code = run_summary(args, cfg, state, now, tg=tg)
    else:
        # GitHub retrasa mucho las tareas frecuentes: cada ejecución hace pasadas seguidas durante un rato.
        # Si quedan chollos aprobados sin publicar, la siguiente pasada se adelanta (--busy-every).
        rules = rules_from(cfg)
        API = CreatorsAPI.from_env(rules.get("tag") or "")
        print("Precios: " + ("comprobados con la API de Amazon antes de publicar" if API else "jimmyleaks (sin secretos de la API de Amazon)"))
        code = 0
        deadline = time.time() + args.minutes * 60 if args.minutes else None
        index = 0
        while True:
            started = time.time()
            now = datetime.now(timezone.utc)
            if index:
                print(f"== pasada {index + 1} · {now.astimezone(MADRID):%H:%M} ==")
            code = run(args, cfg, state, now, tg=tg)
            index += 1
            if not args.dry_run and not args.test_private:
                save_state(state)
            why = quota_reason(state, now, rules)
            if "silencio" in why and deadline is not None and not args.test_private:
                # GitHub arranca el bot más o menos una vez por hora. Si toca poco antes de la hora de arranque,
                # espera despierto y publica a esa hora en punto en vez de cerrarse hasta la siguiente.
                left = seconds_until_quiet_end(datetime.now(timezone.utc), rules)
                if 0 < left <= float(rules.get("wake_before_minutes") or 0) * 60:
                    print(f"Silencio: espero {int(left // 60) + 1} min y publico desde las {int((rules.get('quiet_hours') or [0, 7])[1]):02d}:00.")
                    time.sleep(left + 5)
                    deadline = time.time() + args.minutes * 60
                    continue
            # Resumen clavado a las 23:59: la pasada que está viva a esa hora se queda despierta y lo manda
            # ella misma, en vez de depender de que GitHub arranque la tarea programada (se la salta a menudo).
            left = None
            if deadline is not None and not args.test_private and not args.dry_run:
                left = seconds_until_summary(state, datetime.now(timezone.utc), rules)
            if left is not None and ("cerrado" in why or (left <= 0 and "silencio" in why)):
                if left > 0:
                    print(f"Resumen: espero despierto {int(left // 60)} min {int(left % 60)} s y lo mando a las "
                          f"{rules.get('summary_time') or '23:59'}.")
                    time.sleep(left + 2)
                run_summary(args, cfg, state, datetime.now(timezone.utc), tg=tg)
                save_state(state)
                break
            if "silencio" in why or "cerrado" in why or args.test_private:
                break
            if deadline is None and index >= args.loop:
                break
            wait = args.busy_every if (BACKLOG and args.busy_every) else args.every
            pause = max(0, wait - (time.time() - started))
            if left is not None:
                # Cerca del cierre no se apaga por tiempo: sigue publicando hasta las 23:50 y espera al resumen.
                pause = min(pause, max(1.0, (datetime.now(timezone.utc).astimezone(MADRID).replace(
                    hour=int(str(rules.get("close_time") or "23:50").split(":")[0]),
                    minute=int(str(rules.get("close_time") or "23:50").split(":")[1]), second=5, microsecond=0)
                    - datetime.now(timezone.utc).astimezone(MADRID)).total_seconds()))
            elif deadline is not None and time.time() + pause >= deadline:
                break
            time.sleep(pause)
    if not args.dry_run and not args.test_private:
        save_state(state)
    return code


if __name__ == "__main__":
    sys.exit(main())
