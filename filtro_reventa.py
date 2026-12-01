"""Filtro de reventa del premium @caza_errores (01/12/2026).

Enrique: «En el canal de errores publicar solo los productos que sirvan para revender. Todo lo que sea moda con gran
descuento → ❗️ #ERROR #ReventaVinted (-36%); si es otra categoría → ❗️ #ERROR #ReventaWallapop (-36%). Tienen que salir
cosas que sean realmente interesantes de vender con buenos ROI […] tech, electrónica, mecánica, etc. o moda, que son
cosas que se venden mucho en segunda mano. Todo lo que es consumo del día a día lo quitaría, o cremas, juguetes, etc.
Esos productos también quiero que salgan en Caza Chollos con el formato normal: en Caza Chollos sale todo».

Eligió: ROI ≥30% y beneficio ≥10€ por unidad, y el filtro solo para los automáticos (espejo de los canales de Kevin);
lo que pasa él a mano para el premium sale siempre.

Reglas en config.json → reventa_premium (min_roi, min_beneficio_eur, no_revendible, excepciones).
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DEFAULTS = {
    "min_precio_eur": 15,
    "marcas_extra": [],
    "min_roi": 30,
    "min_beneficio_eur": 10,
    "no_revendible": [],
    "excepciones": [],
}


def reglas() -> dict:
    try:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    return {**DEFAULTS, **(cfg.get("reventa_premium") or {})}


def _cabeza(title: str) -> str:
    """Lo que ES el producto: el título hasta la primera coma tras 25 caracteres (como el canal free)."""
    cut = len(title or "")
    for mark in (",", " | ", " – ", " — "):
        at = (title or "").find(mark, 25)
        if at != -1:
            cut = min(cut, at)
    return (title or "")[:cut]


def no_revendible(nombre: str, title: str, rules: dict | None = None) -> str | None:
    """Palabra de consumo diario / cosmética / juguete… que deja el producto fuera del premium, o None.
    Se mira en el nombre del post de Kevin y en la cabeza del título de Amazon (no en la ficha entera: «freidora sin
    aceite» no es aceite). Las excepciones (cafetera, LEGO, Pokémon…) mandan sobre el bloqueo."""
    import wallapop
    rules = rules or reglas()
    texto = f"{nombre or ''} {_cabeza(title or '')}"
    if any(wallapop.keyword_in(texto, w) for w in rules.get("excepciones") or []):
        return None
    for word in rules.get("no_revendible") or []:
        if wallapop.keyword_in(texto, word):
            return word
    return None


def es_moda(nombre: str, title: str, tipo: str) -> bool:
    """Moda (ropa, calzado, bolsos, relojes…) se revende en Vinted; lo demás en Wallapop."""
    if tipo == "ropa":
        return True
    import resale_market
    import wallapop
    try:
        resale = json.loads((ROOT / "config.json").read_text(encoding="utf-8")).get("resale") or {}
    except (OSError, ValueError):
        resale = {}
    cand = {"name": nombre or "", "title": title or ""}
    texto = f"{nombre or ''} {_cabeza(title or '')}"
    if any(wallapop.keyword_in(texto, w) for w in resale.get("fashion_exceptions") or []):
        return False  # smartwatch, Apple Watch… → Wallapop
    # 01/12/2026: perfumes y relojes se mueven en Vinted
    if any(wallapop.keyword_in(texto, w) for w in reglas().get("vinted_extra") or []):
        return True
    return resale_market.is_fashion(cand, resale)


def plataforma(nombre: str, title: str, tipo: str) -> str:
    return "Vinted" if es_moda(nombre, title, tipo) else "Wallapop"


def motivo_sin_roi(venta: dict | None, rules: dict | None = None) -> str | None:
    """None si la reventa da para el premium; si no, por qué no."""
    rules = rules or reglas()
    if not venta:
        return "sin margen de reventa"
    if venta["roi"] < float(rules["min_roi"]):
        return f"ROI +{venta['roi']}% (mínimo +{rules['min_roi']:g}%)"
    if venta["beneficio"] < float(rules["min_beneficio_eur"]):
        return f"beneficio {venta['beneficio']:.0f}€ (mínimo {rules['min_beneficio_eur']:g}€)"
    return None


def marca_conocida(nombre: str, title: str, rules: dict | None = None) -> str:
    """Marca de confianza en el nombre o la cabeza del título (marcas del canal + marcas_extra de moda/perfume…)."""
    import wallapop
    rules = rules or reglas()
    try:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    import canal_nube as cn
    marcas = list(cn.rules_from(cfg).get("trusted_brands") or []) + list((cfg.get("resale") or {}).get("brands") or [])
    marcas += list(rules.get("marcas_extra") or [])
    texto = f"{nombre or ''} {_cabeza(title or '')}"
    return next((m for m in marcas if wallapop.keyword_in(texto, m)), "")


def motivo_poca_cosa(nombre: str, title: str, precio: float, venta: dict | None, rules: dict | None = None) -> str | None:
    """01/12/2026 (Enrique, «aquí tienes razón»): fuera lo barato y las marcas genéricas con PVP inflado.
    Mínimo min_precio_eur; si la reventa es una estimación (sin anuncios reales), solo con marca conocida."""
    rules = rules or reglas()
    if precio < float(rules["min_precio_eur"]):
        return f"{precio:.2f}€, poca cosa para reventa (mínimo {rules['min_precio_eur']:g}€)"
    # 01/12/2026 (2) (Enrique: «aunque salga una opción en Vinted o Wallapop sirve, incluso si no hay puedes hacer
    # tú un estimado […] pero puedes sacarlo»): ya no se descarta la marca desconocida; su reventa estimada se
    # calcula a la mitad del factor normal (espejo_canales.reventa), así un PVP inflado no infla el ROI.
    return None
