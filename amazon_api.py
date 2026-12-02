#!/usr/bin/env python3
"""Cliente mínimo de la Creators API de Amazon Afiliados (API oficial).

Se activa solo cuando existen los secretos AMAZON_CREATORS_ID y AMAZON_CREATORS_SECRET
(o sus nombres antiguos AMAZON_CREATORS_CLIENT_ID / AMAZON_CREATORS_CLIENT_SECRET).
Requisito de Amazon: 10 ventas válidas en 30 días. Credenciales v3.x (Login with Amazon).
Sirve para comprobar en vivo el precio y el stock de cada talla antes de publicar.

Cualquier respuesta inesperada lanza ApiError: el escáner descarta el producto
en vez de publicarlo con datos dudosos.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request

TOKEN_URL = "https://api.amazon.co.uk/auth/o2/token"  # región Europa
API_BASE = "https://creatorsapi.amazon/catalog/v1/"
MARKETPLACE = "www.amazon.es"

PRICE_RESOURCES = [
    "itemInfo.title",
    "parentASIN",
    "images.primary.large",
    "offersV2.listings.price",
    "offersV2.listings.availability",
]


class ApiError(RuntimeError):
    pass


def _get(data, *path, default=None):
    """Navega claves sin distinguir mayúsculas (la documentación mezcla Price/price)."""
    for key in path:
        if isinstance(data, list):
            if isinstance(key, int) and len(data) > key:
                data = data[key]
                continue
            return default
        if not isinstance(data, dict):
            return default
        match = next((k for k in data if k.lower() == str(key).lower()), None)
        if match is None:
            return default
        data = data[match]
    return data


class CreatorsAPI:
    def __init__(self, client_id: str, client_secret: str, partner_tag: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.partner_tag = partner_tag
        self._token = None
        self._token_exp = 0.0

    @classmethod
    def from_env(cls, partner_tag: str = "") -> "CreatorsAPI | None":
        """02/12/2026: la API va siempre con el ID principal de la cuenta (affiliate.TAG_API), pase lo que pase en
        partner_tag: los enlaces que publicamos los monta cada canal con su propio ID de seguimiento."""
        import affiliate
        partner_tag = (os.environ.get("AMAZON_PARTNER_TAG") or "").strip() or affiliate.TAG_API
        env = os.environ
        cid = (env.get("AMAZON_CREATORS_ID") or env.get("AMAZON_CREATORS_CLIENT_ID") or "").strip()
        secret = (env.get("AMAZON_CREATORS_SECRET") or env.get("AMAZON_CREATORS_CLIENT_SECRET") or "").strip()
        return cls(cid, secret, partner_tag) if cid and secret else None

    def _post(self, url: str, body: dict, headers: dict) -> dict:
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise ApiError(f"HTTP {exc.code} en {url.rsplit('/', 1)[-1]}: {detail}") from None
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
            # OSError cubre URLError, timeouts y «Remote end closed connection» (15/11 tumbó una pasada entera)
            raise ApiError(f"Fallo de conexión con la Creators API: {exc}") from None

    def _auth(self) -> str:
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        data = self._post(TOKEN_URL, {"grant_type": "client_credentials", "client_id": self.client_id,
                                      "client_secret": self.client_secret, "scope": "creatorsapi::default"}, {})
        if not data.get("access_token"):
            raise ApiError("La Creators API no devolvió token")
        self._token = data["access_token"]
        self._token_exp = time.time() + int(data.get("expires_in", 3600))
        return self._token

    def call(self, operation: str, body: dict) -> dict:
        headers = {"Authorization": f"Bearer {self._auth()}", "x-marketplace": MARKETPLACE}
        payload = {"partnerTag": self.partner_tag, "marketplace": MARKETPLACE, **body}
        return self._post(API_BASE + operation, payload, headers)

    # ------------------------------------------------------------ ayudas

    @staticmethod
    def _offer(item: dict, used: bool = False) -> dict:
        listings = _get(item, "offersV2", "listings", default=[]) or []
        listing = listings[0] if listings else {}
        if used:  # la oferta de segunda mano más barata (Amazon Segunda mano / Warehouse)
            usadas = [li for li in listings
                      if str(_get(li, "condition", "value", default="") or "").lower() not in ("", "new")]
            def _amount(li):
                m = _get(li, "price", "money", default=None) or _get(li, "price", default={}) or {}
                a = _get(m, "amount")
                return float(a) if isinstance(a, (int, float, str)) and str(a) else 1e12
            listing = min(usadas, key=_amount) if usadas else {}
        money = _get(listing, "price", "money", default=None) or _get(listing, "price", default={}) or {}
        basis = (_get(listing, "price", "savingBasis", "money", default=None)
                 or _get(listing, "price", "savingBasis", default={}) or {})
        basis_type = str(_get(listing, "price", "savingBasis", "savingBasisType", default="") or "")
        avail = str(_get(listing, "availability", "type", default="") or "")
        mensaje = str(_get(listing, "availability", "message", default="") or "").strip()
        amount = _get(money, "amount")
        basis_amount = _get(basis, "amount")
        return {
            "price": float(amount) if isinstance(amount, (int, float, str)) and str(amount) else None,
            "saving_basis": float(basis_amount) if isinstance(basis_amount, (int, float, str)) and str(basis_amount) else None,
            "saving_basis_type": basis_type.upper(),
            "in_stock": avail.upper() in {"IN_STOCK", "INSTOCK", "AVAILABLE", "IN_STOCK_SCARCE"},  # SCARCE = «Sólo queda(n) N»
            "availability": avail.upper(),
            # 01/12/2026: «Envío en 1 a 3 meses», reserva… con precio se puede comprar. No es in_stock (el escáner
            # sigue igual), pero los vigías lo publican con la línea «📦 <plazo>» (Enrique: «sácalo igual»).
            "envio_tardio": (mensaje or "Envío con plazo largo") if (
                amount is not None and str(amount) and avail.upper() not in
                {"IN_STOCK", "INSTOCK", "AVAILABLE", "IN_STOCK_SCARCE", ""}
                and not any(k in avail.upper() for k in ("OUT_OF_STOCK", "UNAVAILABLE", "DISCONTINUED"))) else "",
            "condition": str(_get(listing, "condition", "value", default="") or ""),
        }

    def get_item(self, asin: str, condition: str | None = None) -> dict | None:
        """Precio y stock en vivo de un ASIN concreto. None si Amazon no devuelve ese producto.
        condition="Used": la oferta de segunda mano (Amazon Segunda mano / Warehouse). La API solo admite
        New o Any (22/11/2026: con "Used" daba HTTP 400), así que se pide Any y se elige la oferta usada."""
        used = (condition or "").lower() == "used"
        body = {"itemIds": [asin], "itemIdType": "ASIN",
                "resources": PRICE_RESOURCES + ["offersV2.listings.condition"]}
        if condition:
            body["condition"] = "Any" if used else condition
        data = self.call("getItems", body)
        items = _get(data, "itemsResult", "items", default=[]) or []
        item = next((i for i in items if str(_get(i, "asin", default="")).upper() == asin.upper()), None)
        if item is None:
            return None
        return {
            "asin": asin,
            "title": _get(item, "itemInfo", "title", "displayValue", default=""),
            "image": _get(item, "images", "primary", "large", "url"),
            **self._offer(item, used=used),
        }

    def get_items(self, asins: list[str], pause: float = 1.1) -> dict[str, dict]:
        """Precio y stock de varios ASIN, de 10 en 10 (lo que admite getItems) y sin pasar del ritmo
        de la API (1 petición por segundo; si devuelve 429 espera y reintenta una vez)."""
        found: dict[str, dict] = {}
        wanted = list(dict.fromkeys(a.upper() for a in asins if a))
        for start in range(0, len(wanted), 10):
            chunk = wanted[start:start + 10]
            if start:
                time.sleep(pause)
            body = {"itemIds": chunk, "itemIdType": "ASIN", "resources": PRICE_RESOURCES}
            try:
                data = self.call("getItems", body)
            except ApiError as exc:
                if "HTTP 429" not in str(exc):
                    raise
                time.sleep(pause * 3)
                data = self.call("getItems", body)
            for item in _get(data, "itemsResult", "items", default=[]) or []:
                asin = str(_get(item, "asin", default="")).upper()
                if asin in chunk:
                    found[asin] = {"asin": asin, "title": _get(item, "itemInfo", "title", "displayValue", default=""),
                                   "image": _get(item, "images", "primary", "large", "url"), **self._offer(item)}
        return found

    def find_by_ean(self, ean: str) -> dict:
        """Devuelve el artículo de Amazon.es cuyo EAN coincide (ASIN, padre, precio, stock)."""
        data = self.call("searchItems", {"keywords": ean, "itemCount": 3, "resources": PRICE_RESOURCES})
        items = _get(data, "searchResult", "items", default=[]) or []
        if not items:
            raise ApiError(f"Ningún resultado para el EAN {ean}")
        item = items[0]
        return {
            "asin": _get(item, "asin"),
            "parent": _get(item, "parentASIN") or _get(item, "parentAsin"),
            "title": _get(item, "itemInfo", "title", "displayValue", default=""),
            "image": _get(item, "images", "primary", "large", "url"),
            **self._offer(item),
        }

    def variations(self, parent_asin: str, max_pages: int = 4) -> list[dict]:
        """Todas las variantes (tallas/colores) con su precio y stock en vivo."""
        out = []
        for page in range(1, max_pages + 1):
            data = self.call("getVariations", {
                "asin": parent_asin, "variationCount": 9, "variationPage": page,
                "resources": PRICE_RESOURCES + ["variationSummary.variationDimension"],
            })
            items = _get(data, "variationsResult", "items", default=[]) or []
            for item in items:
                attrs = {}
                for attr in _get(item, "variationAttributes", default=[]) or []:
                    name = str(_get(attr, "name", default="")).lower()
                    value = _get(attr, "value") or _get(attr, "displayValue")
                    if name and value:
                        attrs[name] = str(value)
                out.append({"asin": _get(item, "asin"), "attrs": attrs, **self._offer(item)})
            if len(items) < 9:
                break
        if not out:
            raise ApiError(f"Sin variantes para {parent_asin}")
        return out


def size_of(attrs: dict) -> str | None:
    for key, value in attrs.items():
        if "size" in key or "talla" in key or "tamaño" in key:
            return value
    return None


def color_of(attrs: dict) -> str | None:
    for key, value in attrs.items():
        if "color" in key or "colour" in key:
            return value
    return None
