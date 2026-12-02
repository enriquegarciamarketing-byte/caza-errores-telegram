import json
import unittest
from pathlib import Path

import canal_nube as cn
import x_post


class FakeTG:
    def __init__(self):
        self.sent = []

    def call(self, method, params=None):
        self.sent.append((method, params))
        return {"message_id": 1}


class XPost(unittest.TestCase):
    def test_voice(self):
        text = x_post.build_x_post("XIAOMI TV Pro 32 Pulgadas 2026, QLED Smart TV", "Xiaomi",
                                   "https://amzn.example/x", seed="a", badge="CHOLLAZO")
        lines = text.split("\n\n")
        self.assertIn("tv de @XiaomiEspana (Xiaomi TV Pro 32 Pulgadas 2026)", text)
        self.assertTrue(all(l[0].isupper() or l[0] in "@h¿👇" for l in lines))
        self.assertEqual(lines[-1], "https://amzn.example/x")
        self.assertTrue(lines[-2].endswith("👇🏼"), "el enlace va debajo de la flechita")
        self.assertNotIn("afiliado", text)
        self.assertLessEqual(x_post.x_length(text), 280)

    def test_templates_rotate(self):
        recent, firsts = [], []
        for i in range(10):
            text = x_post.build_x_post("Cecotec Conga 2290 Robot aspirador", "Cecotec", "https://a.example/x",
                                       seed=f"s{i % 2}", recent=recent, hour=16, month=11, day=7)
            firsts.append(text.split("\n\n")[0])
            self.assertLessEqual(x_post.x_length(text), 280)
        self.assertEqual(len(set(firsts[:8])), 8, "no se repite el gancho en 8 posts seguidos")

    def test_season_and_error_templates(self):
        ids = {t["id"] for t in x_post.TEMPLATES if x_post._fits(t, "CHOLLO", "esta tv", 15, 12, 5)}
        self.assertNotIn("black-friday", ids)
        self.assertNotIn("error", ids)
        self.assertIn("error", {t["id"] for t in x_post.TEMPLATES
                                if x_post._fits(t, "ERROR DE PRECIO", "", 15, 11, 7)})
        self.assertEqual(x_post.indefinite("esta tv"), "una tv")

    def test_aliexpress_numbers(self):
        text = x_post.build_x_post("Auriculares Soundcore P40i", "Soundcore", "https://s.click.aliexpress.com/e/_x",
                                   badge="CHOLLAZO", price=24.5, reference=49.0, numbers=True)
        self.assertIn("24,50€", text)
        self.assertIn("49€", text)
        self.assertIn("50%", text)

    def test_amazon_compliant(self):
        deal = {"title": "Gillette Fusion5 Cuchillas de Afeitar Hombre", "brand": "Gillette", "asin": "B04",
                "price": 34.99, "reference": 54.33}
        text = cn.x_text(deal, "https://www.amazon.es/dp/B04?tag=t-21", {})
        for banned in ("€", "%", "Amazon", "AMAZON", "⭐", "valoraciones"):
            self.assertNotIn(banned, text)
        self.assertIn("esta afeitadora gillette fusion5", text.lower())

    def test_unknown_brand_not_tagged_and_amazon_brand_dropped(self):
        self.assertEqual(x_post.brand_mention("CECOTEC"), "Cecotec")
        self.assertEqual(x_post.brand_mention("Amazon Basics"), "")
        self.assertEqual(x_post.brand_mention("Dreame", {"dreame": "DreameES"}), "@DreameES")

    def test_draft_goes_to_admin_only(self):
        tg = FakeTG()
        state = {"private_chats": {"x": 42}}
        rules = {"admin_username": "x", "chat_id": "@cazachollos_com"}
        cn.send_x_draft(tg, state, rules, {"title": "Xiaomi TV", "brand": "Xiaomi", "asin": "B1"},
                        "https://www.amazon.es/dp/B1?tag=t-21", log=lambda *_: None, manual=True)
        self.assertEqual(len(tg.sent), 1)
        method, params = tg.sent[0]
        self.assertEqual(params["chat_id"], 42)
        self.assertIn("Paid partnership", params["text"])

    def test_prices_only_with_api_flag(self):
        deal = {"title": "Corsair Vengeance 16GB DDR4", "brand": "Corsair", "asin": "B1", "discount": 65,
                "price": 19.9, "reference": 69.9}
        without = cn.x_text(deal, "https://www.amazon.es/dp/B1?tag=t-21", cn.rules_from({}))
        self.assertNotIn("€", without)
        with_api = cn.x_text(deal, "https://www.amazon.es/dp/B1?tag=t-21", dict(cn.rules_from({}), x_prices=True))
        self.assertIn("19,90€", with_api)

    def test_draft_can_be_turned_off(self):
        tg = FakeTG()
        cn.send_x_draft(tg, {"admin_chat_id": 42}, {"x_drafts": False}, {"title": "t", "asin": "1"}, "u")
        self.assertEqual(tg.sent, [])



class AlertStyleTest(unittest.TestCase):
    DYSON = ("Dyson PencilWash Fregona Eléctrica, Copper, 30 Minutos de Autonomía | Mango Ultrafino y Ligero, "
             "Rodillo Motorizado Autopropulsado, Limpieza Higiénica")

    def test_formato_alerta(self):
        text = x_post.build_alert_post(self.DYSON, "https://www.amazon.es/dp/B0GJT26L7Z?tag=t-21", 199.0, 349.0)
        blocks = text.split("\n\n")
        self.assertEqual(blocks[0], "¡DYSON PENCILWASH FREGONA ELÉCTRICA BAJA DE 200 €!")
        self.assertEqual(blocks[1], "Baja de 349 € a 199 €")
        self.assertEqual(blocks[2], "Amazon: https://www.amazon.es/dp/B0GJT26L7Z?tag=t-21")
        self.assertTrue(blocks[3].startswith("Fregona eléctrica con 30 minutos de autonomía"))
        self.assertEqual(blocks[-1], "#ad")
        self.assertLessEqual(x_post.x_length(text), 280)

    def test_condicion_y_sin_referencia(self):
        text = x_post.build_alert_post("GoPro HERO, 4K60", "https://a.example/x", 169.99, None,
                                       condition="Precio solo para Prime")
        self.assertIn("Ahora a 169,99 €", text)
        self.assertIn("\n\nPrecio solo para Prime\n\n#ad", text)

    def test_umbral(self):
        self.assertEqual([x_post.price_threshold(v) for v in (169.99, 199, 47.9, 9.99, 200)], [170, 200, 50, 10, 210])

    def test_no_pasa_de_280(self):
        title = "Marca " + " ".join(["Palabra"] * 30) + ", " + ", ".join(["Dato Largo Muy Largo De Verdad"] * 10)
        text = x_post.build_alert_post(title, "https://a.example/x", 49.99, 99.99, condition="Con cupón en la ficha")
        self.assertLessEqual(x_post.x_length(text), 280)

if __name__ == "__main__":
    unittest.main()


class AlbumAmazon(unittest.TestCase):
    DEAL = {"asin": "B0TEST", "title": "XIAOMI TV Pro 32 Pulgadas 2026, QLED Smart TV", "price": 149.0,
            "reference": 229.0, "discount": 34.9, "ref_kind": "pvp", "seen_ts": 1793872000,
            "image": "https://m.media-amazon.com/images/I/test.jpg"}
    RULES = {"bargain_min_discount": 20, "error_min_discount": 60, "chollazo_min_discount": 40}

    def test_card_amazon_colors_without_brand(self):
        import aliexpress_card as ac
        rules = dict(cn.rules_from({}), **self.RULES)
        card = cn.make_card(dict(self.DEAL), rules)
        self.assertTrue(card.exists())
        self.assertTrue(card.name.startswith("amz-"))
        self.assertEqual(ac.HEADER, ("EN", "ALIEXPRESS"), "el tema de Amazon no debe quedarse puesto")
        self.assertNotIn("AMAZON", " ".join(ac.THEMES["amazon"]["HEADER"]).upper())

    def test_album_photo_by_url_untouched(self):
        sent = {}

        def fake_group(tg, chat, media, files):
            sent.update(media=media, files=files)
            return [{"message_id": 11}, {"message_id": 12}]

        original = cn._media_group
        cn._media_group = fake_group
        try:
            rules = dict(cn.rules_from({}), **self.RULES, post_style="album")
            msg = cn.publish(object(), "@c", dict(self.DEAL), rules, "texto", "https://www.amazon.es/dp/B0TEST")
        finally:
            cn._media_group = original
        self.assertEqual(msg["message_id"], 11)
        self.assertEqual(sent["media"][0]["media"], self.DEAL["image"])
        self.assertEqual(sent["media"][0]["caption"], "texto")
        self.assertEqual(list(sent["files"]), ["card"], "la foto de Amazon no se descarga ni se sube retocada")


    def test_two_separate_photos_by_default(self):
        calls = []

        class FakeTG:
            def call(self, method, params):
                calls.append((method, params))
                return {"message_id": 21}

            def send_photo(self, chat, image, caption, extra=None):
                calls.append(("sendPhoto-card", {"caption": caption, **(extra or {})}))
                return {"message_id": 22}

        rules = dict(cn.rules_from({}), **self.RULES)
        rules["post_style"] = "separadas"
        msg = cn.publish(FakeTG(), "@c", dict(self.DEAL), rules, "texto", "https://www.amazon.es/dp/B0TEST")
        self.assertEqual([c[0] for c in calls], ["sendPhoto", "sendPhoto-card"])
        self.assertEqual(calls[0][1]["photo"], self.DEAL["image"], "la foto de Amazon va por URL, sin retocar")
        self.assertTrue(calls[0][1]["disable_notification"])
        self.assertEqual(calls[1][1]["caption"], "texto")
        button = calls[1][1]["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual((button["text"], button["style"]), ("🛒 Comprar en Amazon", "success"))
        self.assertEqual((msg["message_id"], msg["photo_message_id"]), (22, 21))

    def test_solo_foto_del_producto_por_defecto(self):
        calls = []

        class FakeTG:
            def call(self, method, params):
                calls.append((method, params))
                return {"message_id": 30}

            def send_photo(self, *a, **k):
                raise AssertionError("no debe mandar la tarjeta")

        rules = dict(cn.rules_from({}), **self.RULES)
        rules.pop("post_style", None)
        deal = dict(self.DEAL, image="https://m.media-amazon.com/images/I/abc._AC_US100_.jpg")
        msg = cn.publish(FakeTG(), "@c", deal, rules, "texto", "https://www.amazon.es/dp/B0TEST")
        self.assertEqual(msg["message_id"], 30)
        self.assertEqual(len(calls), 1)
        params = calls[0][1]
        self.assertEqual(params["photo"], "https://m.media-amazon.com/images/I/abc._AC_SL1500_.jpg")
        self.assertEqual(params["caption"], "texto")
        self.assertEqual(params["reply_markup"]["inline_keyboard"][0][0]["text"], "🛒 Comprar en Amazon")

    def test_channel_own_affiliate_tag(self):
        cfg = {"affiliate_tag": "viejo-21", "amazon_channel": {"affiliate_tag": "cazachollos0c-21"}}
        self.assertEqual(cn.rules_from(cfg)["tag"], "cazachollos0c-21")
        self.assertEqual(cn.rules_from({"affiliate_tag": "viejo-21"})["tag"], "viejo-21")
        real = json.load(open(cn.ROOT / "config.json", encoding="utf-8"))
        self.assertEqual(cn.rules_from(real)["tag"], "cazachollos0c-21")
        self.assertNotIn("album_solo_pruebas", real["amazon_channel"])

    def test_summary_image_without_amazon_photos(self):
        items = [{"title": f"Producto {i}", "price": 10.0 + i, "reference": 30.0, "discount": 50, "image": "https://x/y.jpg"}
                 for i in range(4)]

        def no_download(url):
            raise AssertionError("la imagen de cierre no debe bajar fotos de Amazon")

        self.assertTrue(cn.make_summary_collage(items, download=no_download).is_file())
        self.assertIsNone(cn.make_summary_collage(items[:1]))

class FiltroX(unittest.TestCase):
    from datetime import datetime, timezone
    NOW = datetime(2026, 11, 5, 11, 0, tzinfo=timezone.utc)
    BASE = {"title": "Roborock Qrevo S", "asin": "B1", "price": 199.0, "reference": 399.0, "discount": 50,
            "interest": 100, "interest_label": "Aspiradoras"}

    def rules(self):
        return cn.rules_from(__import__("json").load(open("config.json")))

    def test_top_and_strong_passes(self):
        self.assertEqual(cn.x_worthy(dict(self.BASE), self.rules(), {}, self.NOW), "")

    def test_low_interest_category_out(self):
        why = cn.x_worthy(dict(self.BASE, interest=60, interest_label="Moda de marca"), self.rules(), {}, self.NOW)
        self.assertIn("categoría", why)

    def test_weak_discount_out(self):
        self.assertIn("descuento", cn.x_worthy(dict(self.BASE, discount=26, price=295), self.rules(), {}, self.NOW))

    def test_small_saving_out(self):
        self.assertIn("ahorro", cn.x_worthy(dict(self.BASE, price=6.0, reference=12.0), self.rules(), {}, self.NOW))

    def test_daily_cap_and_spacing(self):
        t = self.NOW.timestamp()
        self.assertIn("seguido", cn.x_worthy(dict(self.BASE), self.rules(), {"x_drafts": [t - 600]}, self.NOW))
        full = {"x_drafts": [t - 3600 * h for h in range(1, 7)]}
        self.assertIn("hoy", cn.x_worthy(dict(self.BASE), self.rules(), full, self.NOW))

    def test_auto_skips_but_manual_sends(self):
        tg = FakeTG()
        state = {"private_chats": {"x": 42}}
        rules = {**self.rules(), "admin_username": "x"}
        weak = dict(self.BASE, interest=55, interest_label="Textil hogar")
        cn.send_x_draft(tg, state, rules, weak, "u", log=lambda *_: None)
        self.assertEqual(tg.sent, [])
        cn.send_x_draft(tg, state, rules, weak, "u", log=lambda *_: None, manual=True)
        self.assertEqual(len(tg.sent), 1)


class TagX(unittest.TestCase):
    def test_x_uses_its_own_tag(self):
        deal = {"title": "Xiaomi TV", "brand": "Xiaomi", "asin": "B0TV", "discount": 50}
        rules = dict(cn.rules_from({}), x_affiliate_tag="nuevo-21")
        text = cn.x_text(deal, "https://www.amazon.es/dp/B0TV?tag=cazadores_errores-21", rules)
        self.assertIn("tag=nuevo-21", text)
        self.assertNotIn("cazadores_errores-21", text)


class FormatoCazaErroresEnChollos(unittest.TestCase):
    """29/11/2026: los posts de X de @cazachollos_com salen con el formato de Caza Errores."""

    def test_draft_con_precio_usa_copy_de_caza_errores(self):
        tg = FakeTG()
        deal = {"title": "Sudadera New Era NBA Oklahoma City Thunder", "asin": "B0D9FZS2YH", "price": 18.0,
                "reference": 33.58}
        cn.send_x_draft(tg, {"admin_chat_id": 42}, {"chat_id": "@cazachollos_com"}, deal,
                        "https://www.amazon.es/dp/B0D9FZS2YH?tag=otro-21", log=lambda *_: None, manual=True)
        text = tg.sent[0][1]["text"]
        self.assertTrue(text.startswith("💎 #CHOLLO"))
        self.assertIn("(-46%)", text.split("\n")[0])
        self.assertNotIn("POR MENOS DE", text)  # 02/12/2026: sin el nombre del producto
        self.assertNotIn("SUDADERA", text)
        self.assertIn("Amazon la baja de 33,58€ ➡️ 18,00€", text)
        self.assertIn("🛒 https://www.amazon.es/dp/B0D9FZS2YH?tag=cazachollosx-21", text)  # 02/12/2026: ID de X de Caza Chollos
        self.assertNotIn("otro-21", text)

    def test_marco_de_caza_chollos(self):
        import aviso_x
        self.assertEqual(aviso_x.MARCOS["cazachollos"], ("Caza Chollos", "t.me/cazachollos_com"))


class TagsPorCanal(unittest.TestCase):
    """02/12/2026 (Enrique): un ID de seguimiento por canal para ver cuál vende más en Amazon Afiliados."""

    def test_cada_canal_con_su_id(self):
        import affiliate
        import aviso_x
        import premium_manual
        import espejo_canales
        self.assertEqual(premium_manual.TAG, "cazaerrorestg-21")
        self.assertEqual(espejo_canales.TAG, "cazaerrorestg-21")
        self.assertEqual(aviso_x.tag_x("caza_errores"), "cazaerroresx-21")
        self.assertEqual(aviso_x.tag_x("cazachollos"), "cazachollosx-21")
        cfg = json.loads(Path(__file__).with_name("config.json").read_text(encoding="utf-8"))
        rules = cn.rules_from(cfg)
        self.assertEqual(rules["tag"], "cazachollos0c-21")            # solo Telegram Caza Chollos
        self.assertEqual(rules["x_affiliate_tag"], "cazachollosx-21")  # X de Caza Chollos
        self.assertEqual(cfg["affiliate_tag"], "cazaerrorestg-21")      # premium / escáner
        self.assertEqual(affiliate.TAG_API, "cazachollos0c-21")
        self.assertEqual(affiliate.TAG_WHATSAPP, "cazacholloswhats-21")

    def test_tweet_de_errores_cambia_el_tag_del_corto(self):
        import aviso_x
        tg = "https://www.amazon.es/dp/B0HPL85XWH?tag=cazaerrorestg-21"
        self.assertEqual(aviso_x.enlace_con_tag("https://link.amazon/abc", resolve=lambda u: tg),
                         "https://www.amazon.es/dp/B0HPL85XWH?tag=cazaerroresx-21")
        self.assertEqual(aviso_x.enlace_con_tag("https://link.amazon/abc", resolve=lambda u: tg, canal="cazachollos"),
                         "https://www.amazon.es/dp/B0HPL85XWH?tag=cazachollosx-21")
        x = "https://www.amazon.es/dp/B0HPL85XWH?tag=cazaerroresx-21"
        self.assertEqual(aviso_x.enlace_con_tag("https://link.amazon/abc", resolve=lambda u: x), "https://link.amazon/abc")

    def test_la_api_va_con_el_id_principal(self):
        import os
        from unittest import mock
        from amazon_api import CreatorsAPI
        with mock.patch.dict(os.environ, {"AMAZON_CREATORS_ID": "a", "AMAZON_CREATORS_SECRET": "b"}):
            os.environ.pop("AMAZON_PARTNER_TAG", None)
            self.assertEqual(CreatorsAPI.from_env("cazaerrorestg-21").partner_tag, "cazachollos0c-21")
