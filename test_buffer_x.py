import os
import unittest
from pathlib import Path
from unittest import mock

import aviso_x
import buffer_x


class BufferX(unittest.TestCase):
    def test_cierre(self):
        t = buffer_x.texto_x("💎 #CHOLLO (-50%)\n\nAmazon la baja de 20,00€ ➡️ 10,00€\n\n🛒 https://x")
        self.assertTrue(t.endswith("\n\nVisto en t.me/caza_errores #Ad #Afiliado"))

    def test_solo_con_clave_y_canal(self):
        with mock.patch.dict(os.environ, {"BUFFER_API_KEY": ""}):
            self.assertFalse(buffer_x.activo("caza_errores"))
        with mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k"}):
            self.assertTrue(buffer_x.activo("caza_errores"))
            self.assertFalse(buffer_x.activo("cazachollos"))  # el free sigue yendo solo a tu privado

    def test_publica_y_avisa(self):
        hechos = {}
        with mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k", "ADMIN_CHAT_ID": "1"}), \
                mock.patch.object(aviso_x, "gif", return_value=Path("x.gif")), \
                mock.patch.object(buffer_x, "publicar", side_effect=lambda t, g: hechos.update(t=t, g=g) or "p1"), \
                mock.patch.object(aviso_x, "_aviso_texto") as aviso, \
                mock.patch.object(aviso_x, "enviar") as enviar:
            ok = aviso_x.avisar("tok", "Taladro Bosch", 10.0, 100.0, "https://www.amazon.es/dp/B000000001",
                                seccion="Bricolaje", nombre="B000000001", when="07/12 · 10:00")
        self.assertTrue(ok)
        self.assertIn("tag=cazaerroresx-21", hechos["t"])
        self.assertTrue(hechos["t"].endswith("#Ad #Afiliado"))
        aviso.assert_called_once()
        enviar.assert_not_called()

    def test_si_buffer_falla_va_al_privado(self):
        with mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k", "ADMIN_CHAT_ID": "1"}), \
                mock.patch.object(aviso_x, "gif", return_value=Path("x.gif")), \
                mock.patch.object(buffer_x, "publicar", side_effect=RuntimeError("caído")), \
                mock.patch.object(aviso_x, "enviar", return_value={"document": {}}) as enviar:
            self.assertTrue(aviso_x.avisar("tok", "Taladro", 10.0, 100.0, "https://www.amazon.es/dp/B000000001",
                                           seccion="", nombre="B000000001", when="x"))
        texto = enviar.call_args[0][3]
        self.assertIn("No ha salido solo en X", texto)
        self.assertIn("#Ad #Afiliado", texto)

    def test_tope_del_dia(self):
        with mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k"}), \
                mock.patch.object(buffer_x, "ids", return_value=("o", "c")), \
                mock.patch.object(buffer_x, "enviados_hoy", return_value=(20, None)), \
                mock.patch.object(buffer_x, "gql") as gql:
            with self.assertRaises(RuntimeError):
                buffer_x.publicar("hola")
            gql.assert_not_called()

    def test_metadata_tus(self):
        capt = {}
        with mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k"}), \
                mock.patch.object(buffer_x, "_post", side_effect=lambda u, d, h, timeout=60: capt.update(h=h, u=u)
                                  or (201, {"id": "a1"})):
            p = Path("/tmp/prueba.gif"); p.write_bytes(b"GIF89a")
            self.assertEqual(buffer_x.subir(p, "org1"), "a1")
        self.assertEqual(capt["u"], "https://uploads.buffer.com/uploads")
        self.assertEqual(capt["h"]["Upload-Length"], "6")
        self.assertIn("organizationId b3JnMQ==", capt["h"]["Upload-Metadata"])

    def test_ab_alterna(self):
        with mock.patch.object(buffer_x, "config", return_value={**buffer_x.config(), "gif": "alternar"}):
            self.assertEqual([buffer_x.usar_gif(n) for n in range(4)], [True, False, True, False])
        with mock.patch.object(buffer_x, "config", return_value={**buffer_x.config(), "gif": False}):
            self.assertFalse(buffer_x.usar_gif(0))

    def test_ab_publica_sin_gif_en_impar(self):
        subidas = []
        with mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k"}), \
                mock.patch.object(buffer_x, "config", return_value={**buffer_x.config(), "gif": "alternar"}), \
                mock.patch.object(buffer_x, "ids", return_value=("o", "c")), \
                mock.patch.object(buffer_x, "enviados_hoy", return_value=(3, None)), \
                mock.patch.object(buffer_x, "subir", side_effect=lambda g, o: subidas.append(g) or "a"), \
                mock.patch.object(buffer_x, "gql", return_value={"createPost": {"__typename": "PostActionSuccess",
                                                                               "post": {"id": "p9"}}}):
            self.assertEqual(buffer_x.publicar("hola", Path("x.gif")), "p9 · B sin GIF")
        self.assertEqual(subidas, [])


    def test_programar_a_hora(self):
        entradas = []
        with mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k"}), \
                mock.patch.object(buffer_x, "ids", return_value=("o", "c")), \
                mock.patch.object(buffer_x, "gql", side_effect=lambda q, v: entradas.append(v["input"]) or
                                  {"createPost": {"__typename": "PostActionSuccess", "post": {"id": "p1"}}}):
            self.assertEqual(buffer_x.programar("Hola", "2099-01-02T09:41:00+01:00"), "p1")
            with self.assertRaises(RuntimeError):
                buffer_x.programar("Hola", "2020-01-02T09:41:00+01:00")
        self.assertEqual(entradas[0]["mode"], "customScheduled")
        self.assertEqual(entradas[0]["dueAt"], "2099-01-02T08:41:00Z")


if __name__ == "__main__":
    unittest.main()
