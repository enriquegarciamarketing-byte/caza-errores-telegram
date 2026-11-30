import unittest

import cupones


class Cupones(unittest.TestCase):
    def test_lee_cupones_de_amazon(self):
        casos = {
            "Enviado por Amazon.✅Aplicar cupón de 2,46€ 🛡https://michollo.to/pmcwj": {"valor": 2.46, "tipo": "€"},
            "❗️Aplica el cupón de 4 € antes de finalizar la compra.": {"valor": 4.0, "tipo": "€"},
            "Marca el cupón del 20% en la ficha": {"valor": 20.0, "tipo": "%"},
            "Con cupón 15 % de descuento": {"valor": 15.0, "tipo": "%"},
        }
        for texto, esperado in casos.items():
            self.assertEqual(cupones.desde_texto(texto), esperado, texto)

    def test_descarta_lo_que_no_es_cupon_de_amazon(self):
        for texto in ("✂️ CUPÓN: ESBF50 🛡https://michollo.to/x",
                      "‼️Aplica el cupón vendedor🛒Añade 2 unidades al carrito",
                      "❗️Aplica el cupón de 12€ del Black Friday y paga con Sequra",
                      "Regístrate en la web y podrías conseguir un cupón de 5 €",
                      "LIDL - Cupón 50% CyberDays",
                      "Sin cupones hoy"):
            self.assertIsNone(cupones.desde_texto(texto), texto)

    def test_aplica_y_linea(self):
        self.assertEqual(cupones.aplicar(49.99, {"valor": 10, "tipo": "€"}), 39.99)
        self.assertEqual(cupones.aplicar(50.0, {"valor": 15, "tipo": "%"}), 42.5)
        self.assertEqual(cupones.aplicar(5.0, {"valor": 10, "tipo": "€"}), 5.0)  # no cuadra: se queda igual
        self.assertEqual(cupones.aplicar(20.0, None), 20.0)
        self.assertEqual(cupones.linea({"valor": 10.0, "tipo": "€"}), "🎟️ Aplica el cupón de 10€")
        self.assertEqual(cupones.linea({"valor": 2.46, "tipo": "€"}), "🎟️ Aplica el cupón de 2,46€")
        self.assertEqual(cupones.linea({"valor": 15.0, "tipo": "%"}), "🎟️ Aplica el cupón del 15%")


if __name__ == "__main__":
    unittest.main()
