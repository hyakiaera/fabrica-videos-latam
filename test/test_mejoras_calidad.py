"""Mejoras de calidad: letras dentro del margen, música baja en todos los videos, guion sin
fuentes, fotos de dentro de la noticia y anuncio con la voz de Jorge."""
import unittest
from pathlib import Path
from unittest import mock


class SinFuentes(unittest.TestCase):
    def test_quita_atribuciones(self):
        from fabrica.sin_fuentes import sin_fuentes
        self.assertEqual(sin_fuentes("Según ESPN, Messi firmó con el club."), "Messi firmó con el club.")
        self.assertEqual(sin_fuentes("El equipo ganó 3 a 1, informó el diario Récord."), "El equipo ganó 3 a 1.")
        self.assertEqual(sin_fuentes("(EFE) El presidente habló hoy."), "El presidente habló hoy.")
        self.assertEqual(sin_fuentes("Medios locales reportan que hubo un sismo."), "Hubo un sismo.")
        self.assertNotIn("www", sin_fuentes("Mira www.ejemplo.com hoy."))

    def test_no_toca_palabras_normales(self):
        from fabrica.sin_fuentes import sin_fuentes
        self.assertEqual(sin_fuentes("Marca un gol en el minuto 90."), "Marca un gol en el minuto 90.")

    def test_limpia_todo_el_guion(self):
        from fabrica.sin_fuentes import limpiar_datos
        datos = {"guion": "Según Reuters, subió el dólar.", "titulo": "Sube el dólar - Infobae",
                 "escenas": [{"texto": "Según Reuters, subió el dólar."}]}
        limpiar_datos(datos, [("Sube el dólar", "Infobae", "https://x")])
        self.assertEqual(datos["guion"], "Subió el dólar.")
        self.assertEqual(datos["titulo"], "Sube el dólar")
        self.assertEqual(datos["escenas"][0]["texto"], "Subió el dólar.")


class FotosDeLaNota(unittest.TestCase):
    HTML = """<html><article><p>texto largo """ + "x" * 600 + """</p>
      <img src="/fotos/messi-inter-miami-gol.jpg" alt="Messi celebra su gol con Inter Miami" width="1200">
      <img src="/img/logo-diario.png" alt="Logo">
      <img src="/img/autor.jpg" alt="Juan Pérez, autor">
      <img src="/img/otra.jpg" alt="Receta de tamales">
      <img src="/img/foto2.jpg" alt="Inter Miami y Messi en el estadio" width="800">
      <div class="related-news"><img src="/img/rel.jpg" alt="Messi Inter Miami otra nota"></div>
    </article></html>"""

    def test_solo_las_de_la_noticia(self):
        from fabrica.fotos_web import fotos_de_la_nota
        fotos = fotos_de_la_nota(self.HTML, "https://diario.com/nota", "Messi marca doblete con Inter Miami")
        self.assertEqual(fotos, ["https://diario.com/fotos/messi-inter-miami-gol.jpg", "https://diario.com/img/foto2.jpg"])


class Letras(unittest.TestCase):
    def test_margen_seguro(self):
        from app.services.video import _safe_subtitle_width
        self.assertLessEqual(_safe_subtitle_width(1080, 70, 3, None, False), int(1080 * 0.8))
        self.assertLess(_safe_subtitle_width(1080, 70, 0, "#000000", False), int(1080 * 0.8))

    def test_looks_no_tan_grandes(self):
        from fabrica.edicion import LOOKS
        self.assertTrue(all(l["font_size"] <= 76 for l in LOOKS.values()))


class Musica(unittest.TestCase):
    def test_vertical_tambien_se_baja(self):
        fuente = (Path(__file__).resolve().parent.parent / "fabrica" / "video.py").read_text(encoding="utf-8")
        self.assertIn('v.get("musica_lufs", -32)', fuente)


class VozAnuncioTurnada(unittest.TestCase):
    def test_se_turna(self):
        from fabrica.__main__ import voz_del_anuncio as v
        self.assertEqual(v({}, []), "jorge")  # los de antes eran con tu voz
        self.assertEqual(v({}, [{"categoria": "anuncio"}]), "jorge")
        self.assertEqual(v({}, [{"categoria": "anuncio", "voz_anuncio": "jorge"}]), "yo")
        self.assertEqual(v({}, [{"categoria": "anuncio", "voz_anuncio": "yo"},
                                {"categoria": "curiosidades", "voz_anuncio": ""}]), "jorge")

    def test_fija(self):
        from fabrica.__main__ import voz_del_anuncio as v
        self.assertEqual(v({"anuncios": {"voces": "yo"}}, [{"categoria": "anuncio", "voz_anuncio": "yo"}]), "yo")

    def test_un_solo_anuncio(self):
        from fabrica import __main__ as m
        from types import SimpleNamespace
        with mock.patch.object(m, "hacer_video") as hv, \
             mock.patch("fabrica.anuncios.tema_del_dia", return_value={"tema": "x", "categoria": "anuncio"}), \
             mock.patch("fabrica.anuncios.tachar"), mock.patch.object(m, "_historial",
                                                                       return_value=[{"categoria": "anuncio", "voz_anuncio": "yo"}]):
            m.video_anuncio({}, SimpleNamespace(salidas="descargar,drive,publicar"))
        self.assertEqual(hv.call_count, 1)
        cfg, tema, _ = hv.call_args[0]
        self.assertEqual(tema["voz_anuncio"], "jorge")
        self.assertEqual(cfg["voz"]["voz_hombre"], "es-MX-JorgeNeural-Male")


class TextoGrande(unittest.TestCase):
    def test_cabe_en_80_por_ciento(self):
        import tempfile
        from PIL import Image
        from fabrica import movimiento
        c = Path(tempfile.mkdtemp())
        for texto in ("OJO A ESTO", "¡NADIE LO SABÍA!", "3,169 KM", "X"):
            capa = Image.open(movimiento.capa_de_texto(texto, "9:16", c / "t.png"))
            x0, _, x1, _ = capa.getbbox()
            self.assertLessEqual(x1 - x0, 1080 * 0.8 + 2, texto)
            self.assertGreater(x0, 50)


class AvatarSegunLaNoticia(unittest.TestCase):
    VIDEOS = ["VID_1.mp4", "VID_2.mp4", "HYAKO COSAS IMPORTANTES.mp4", "HYAKO SACO PRESENTADOR.mp4"]

    def test_gravedad(self):
        from fabrica.avatar import gravedad
        self.assertEqual(gravedad({"gravedad": "super_seria"}), "super_seria")
        self.assertEqual(gravedad({"titulo": "Arrestan al exgobernador"}), "super_seria")
        self.assertEqual(gravedad({"titulo": "Desplome del mercado hoy"}), "super_seria")
        self.assertEqual(gravedad({}, {"categoria": "deportes"}), "seria")
        self.assertEqual(gravedad({}, {"categoria": "finanzas"}), "seria")
        self.assertEqual(gravedad({}, {"categoria": "entretenimiento"}), "ligera")

    def test_que_video_base(self):
        from fabrica.avatar import videos_para
        self.assertEqual(videos_para(self.VIDEOS, "super_seria"), ["HYAKO SACO PRESENTADOR.mp4"])
        self.assertEqual(videos_para(self.VIDEOS, "seria"), ["HYAKO COSAS IMPORTANTES.mp4"])
        self.assertEqual(videos_para(self.VIDEOS, "ligera"), ["VID_1.mp4", "VID_2.mp4"])
        # aún sin el de saco: lo súper serio usa el de cosas importantes
        self.assertEqual(videos_para(self.VIDEOS[:3], "super_seria"), ["HYAKO COSAS IMPORTANTES.mp4"])


if __name__ == "__main__":
    unittest.main()
