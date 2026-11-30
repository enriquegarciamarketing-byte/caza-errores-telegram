"""Cupones de Amazon en los chollos de todos los canales (30/11/2026, Enrique).

«Si son chollos que van con cupón, aplica todo el descuento en ese chollo y comenta que apliquen el cupón»:
el precio que se publica es el final con el cupón ya descontado y el post lleva una sola línea
«🎟️ Aplica el cupón de 10€» (o «del 15%»).

La API de Amazon no da los cupones (el precio que devuelve es sin cupón), así que el cupón se lee del texto del
canal de donde sale el chollo («Aplicar cupón de 2,46€», «Aplica el cupón de 4 €», «cupón del 20%»…).
Solo cuentan los cupones de la ficha de Amazon con su cantidad: los códigos para pegar al pagar (CUPÓN: ESBF50),
los de PayPal / Sequra / cumpleaños / chat y los que no dicen cuánto descuentan no se aplican.
"""
from __future__ import annotations

import re

_CUPON = re.compile(
    r"cup[oó]n\s+(?:de\s+descuento\s+)?(?:de\s+|del\s+|-\s*)?(\d{1,4}(?:[.,]\d{1,2})?)\s?(€|%|euros?\b)", re.I)
_NO_AMAZON = re.compile(r"sequra|paypal|cumplea|chat|reg[ií]str|newsletter|app\b|aliexpress|lidl|ikea|"
                        r"c[oó]digo|primera compra|nuevos? clientes?", re.I)


def desde_texto(texto: str) -> dict | None:
    """{"valor": 10.0, "tipo": "€"|"%"} del primer cupón de Amazon con cantidad que diga el texto; None si no hay."""
    for line in re.split(r"[\n\r]+|(?<=[.!])\s+", texto or ""):
        if _NO_AMAZON.search(line):
            continue
        m = _CUPON.search(line)
        if not m:
            continue
        valor = float(m.group(1).replace(",", "."))
        tipo = "%" if m.group(2) == "%" else "€"
        if valor <= 0 or (tipo == "%" and valor > 90):
            continue
        return {"valor": valor, "tipo": tipo}
    return None


def aplicar(precio: float, cupon: dict | None) -> float:
    """Precio final con el cupón descontado (dos decimales). Sin cupón, o si no cuadra, el mismo precio."""
    if not cupon:
        return precio
    final = precio * (1 - cupon["valor"] / 100) if cupon["tipo"] == "%" else precio - cupon["valor"]
    final = round(final + 1e-9, 2)
    return final if 0 < final < precio else precio


def _num(valor: float) -> str:
    return (f"{valor:.2f}".replace(".", ",")).removesuffix(",00")


def linea(cupon: dict) -> str:
    """La única línea extra del post: «🎟️ Aplica el cupón de 10€» o «🎟️ Aplica el cupón del 15%»."""
    if cupon["tipo"] == "%":
        return f"🎟️ Aplica el cupón del {_num(cupon['valor'])}%"
    return f"🎟️ Aplica el cupón de {_num(cupon['valor'])}€"
