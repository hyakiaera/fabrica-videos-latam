"""Conexión con el cerebro HYAKIAERA: con un cerebro de mentira en esta misma computadora."""
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from fabrica import cerebro


class CerebroFalso(BaseHTTPRequestHandler):
    aprobado = False
    eventos: list = []
    solicitudes = 0

    def log_message(self, *a):
        pass

    def _responder(self, codigo, datos):
        cuerpo = json.dumps(datos).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _leer(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path.startswith("/v1/conectar/"):
            if CerebroFalso.aprobado:
                return self._responder(200, {"clave": "clave-de-prueba"})
            return self._responder(200, {"estado": "pendiente"})
        if self.path == "/v1/ordenes/mias":
            return self._responder(200, [])
        self._responder(404, {})

    def do_POST(self):
        cuerpo = self._leer()
        if self.path == "/v1/conectar":
            CerebroFalso.solicitudes += 1
            assert self.headers.get("X-Hyakiaera-Invitacion") == "inv_prueba"
            return self._responder(200, {"solicitud": "s1", "recoger": "r1"})
        if self.headers.get("Authorization") != "Bearer clave-de-prueba":
            return self._responder(403, {})
        if self.path == "/v1/herramientas/registro":
            assert cuerpo["id"] == "fabrica-videos"
            return self._responder(200, {"ok": True})
        if self.path.endswith("/pulso"):
            return self._responder(200, {"ok": True})
        if self.path == "/v1/eventos":
            CerebroFalso.eventos.append(cuerpo)
            return self._responder(200, {"ok": True})
        self._responder(404, {})


class TestCerebro(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.parches = [mock.patch.object(cerebro, "ESTADO_DIR", d / "hk"),
                        mock.patch.object(cerebro, "GUARDADO", d / "cerebro_clave.enc"),
                        mock.patch.object(cerebro, "CONEXIONES", d / "conexiones.md"),
                        mock.patch.object(cerebro, "CONEXIONES_JSON", d / "conexiones.json"),
                        mock.patch.object(cerebro, "revisar_conexiones", return_value={}),
                        mock.patch("atexit.register")]
        for p in self.parches:
            p.start()
        cerebro._cerebro = None
        cerebro._conexiones.clear()
        CerebroFalso.aprobado, CerebroFalso.eventos, CerebroFalso.solicitudes = False, [], 0

    def tearDown(self):
        if cerebro._cerebro is not None:
            cerebro._cerebro.detener()
        cerebro._cerebro = None
        for p in self.parches:
            p.stop()
        self.tmp.cleanup()

    def _servidor(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), CerebroFalso)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}"

    def test_sin_cerebro_trabaja_igual(self):
        with mock.patch.dict(os.environ, {"HYAKIAERA_URL": "", "HYAKIAERA_URL_RESPALDO": ""}):
            self.assertIsNone(cerebro.iniciar())
            cerebro.publicaciones({"titulo": "x"}, ["✅ Facebook: https://fb.com/1"])  # no falla
            cerebro.video_hecho({"titulo": "x"}, {}, Path("x.mp4"), None)
            self.assertEqual(cerebro.estado_conexion()["color"], "gris")

    def test_github_sin_contrasena_no_pide_conexion(self):
        url = self._servidor()
        with mock.patch.dict(os.environ, {"HYAKIAERA_URL": url, "HYAKIAERA_INVITACION": "inv_prueba",
                                          "GITHUB_ACTIONS": "true", "HYAKIAERA_CIFRADO": "", "HYAKIAERA_CLAVE": ""}):
            self.assertIsNone(cerebro.iniciar())
        self.assertEqual(CerebroFalso.solicitudes, 0)
        self.assertEqual(cerebro._conexiones["cerebro"]["color"], "rojo")

    def test_conexion_completa_y_avisos_con_marca(self):
        url = self._servidor()
        with mock.patch.dict(os.environ, {"HYAKIAERA_URL": url, "HYAKIAERA_INVITACION": "inv_prueba",
                                          "GITHUB_ACTIONS": "", "HYAKIAERA_CIFRADO": ""}):
            from hyakiaera.hyakiaera_conector import Conector
            with mock.patch.object(Conector, "iniciar"):  # sin hilo: se maneja a mano, paso a paso
                c = cerebro.iniciar()
            self.assertIsNotNone(c)
            c.conectar()
            self.assertEqual(c.estado_conexion()["color"], "amarillo")
            CerebroFalso.aprobado = True
            self.assertTrue(c.conectar())
            self.assertEqual(c.estado_conexion()["color"], "verde")
            cerebro.publicaciones({"titulo": "Messi", "tipo_video": "vertical"}, [
                "✅ Facebook: https://facebook.com/reel/1",
                "❌ YouTube: La cuenta no está conectada",
                "✅ YouTube 2º canal: https://www.youtube.com/watch?v=abc"])
            cerebro.publicaciones({"titulo": "Salas", "tipo_video": "anuncio"}, ["✅ Facebook: https://facebook.com/reel/2"])
        tipos = [(e["tipo"], e["datos"]["plataforma"], e.get("marca")) for e in CerebroFalso.eventos]
        self.assertIn(("publicacion.hecha", "facebook", "desvergue"), tipos)
        self.assertIn(("publicacion.fallida", "youtube", "desvergue"), tipos)
        self.assertIn(("publicacion.hecha", "youtube", "notengorespuestas"), tipos)
        self.assertIn(("publicacion.hecha", "facebook", "muebleria"), tipos)
        self.assertEqual(cerebro._conexiones["pub_youtube_desvergue"]["color"], "rojo")

    def test_github_con_clave_se_conecta_al_empezar_sin_hilo(self):
        url = self._servidor()
        from hyakiaera.hyakiaera_conector import Conector
        with mock.patch.dict(os.environ, {"HYAKIAERA_URL": url, "HYAKIAERA_CLAVE": "clave-de-prueba",
                                          "GITHUB_ACTIONS": "true", "HYAKIAERA_BUZON": "", "HYAKIAERA_CIFRADO": ""}), \
             mock.patch.object(Conector, "iniciar") as hilo:
            c = cerebro.iniciar()
            hilo.assert_not_called()
            self.assertEqual(c.estado_conexion()["color"], "verde")
            cerebro.video_hecho({"titulo": "Messi"}, {}, Path("v.mp4"), None)
            cerebro.terminar()
        self.assertIn(("video.creado", "desvergue"), [(e["tipo"], e.get("marca")) for e in CerebroFalso.eventos])

    def test_github_cerebro_apagado_no_detiene(self):
        with mock.patch.dict(os.environ, {"HYAKIAERA_URL": "http://127.0.0.1:1", "HYAKIAERA_CLAVE": "x",
                                          "GITHUB_ACTIONS": "true", "HYAKIAERA_BUZON": ""}):
            c = cerebro.iniciar()
            self.assertIsNotNone(c)
            self.assertEqual(c.estado_conexion()["color"], "rojo")
            cerebro.terminar()

    def test_ordenes_como_si_fuera_el_dueno(self):
        with mock.patch.dict(os.environ, {"VAR_PUBLICAR": "mejor,manual,anuncios", "IN_LOGO": "@DESVERGUEOFFICIAL",
                                          "IN_DURACION": "1", "IN_VOZ": "hombre"}):
            a = cerebro.argumentos_como_dueno("vertical", {"tema": "Messi gana", "estilo": "caricatura"})
            self.assertIn("descargar,drive,publicar", a)            # "manual": lo pedido se publica
            self.assertEqual(a[a.index("--tema") + 1], "Messi gana")
            self.assertIn("--texto-marca", a)
            sin = cerebro.argumentos_como_dueno("vertical", {"tema": "x", "publicar": False})
            self.assertIn("descargar,drive", sin)
            self.assertNotIn("descargar,drive,publicar", sin)
            self.assertIn("--anuncio", cerebro.argumentos_como_dueno("anuncio", {}))
            self.assertIn("descargar,drive,publicar", cerebro.argumentos_como_dueno("anuncio", {}))
        with mock.patch.dict(os.environ, {"VAR_PUBLICAR": "mejor"}):   # sin "manual": solo a Drive
            self.assertIn("descargar,drive", cerebro.argumentos_como_dueno("vertical", {"tema": "x"}))
            self.assertNotIn("descargar,drive,publicar", cerebro.argumentos_como_dueno("vertical", {"tema": "x"}))
        with mock.patch.dict(os.environ, {"VAR_PUBLICAR": "si", "IN_VOZ": "mi voz"}):
            a = cerebro.argumentos_como_dueno("vertical", {"tema": "x", "voz": "rm -rf"})
            self.assertEqual(a[a.index("--voz") + 1], "hombre")      # solo voces conocidas

    def test_orden_de_video_dice_que_salio(self):
        historial = Path(self.tmp.name) / "historial.json"
        historial.write_text("[]")
        def correr(*a, **k):
            historial.write_text('[{"titulo": "Messi gana", "drive": "2026-12-09/x.mp4", "publicado": true, "nota": 80}]')
            self.assertEqual(k["env"]["HYAKIAERA_SIN_ORDENES"], "1")
            return mock.Mock(returncode=0)
        with mock.patch.object(cerebro, "RAIZ", Path(self.tmp.name)), \
             mock.patch("subprocess.run", side_effect=correr):
            (Path(self.tmp.name) / "estado").mkdir()
            historial.rename(Path(self.tmp.name) / "estado" / "historial.json")
            historial = Path(self.tmp.name) / "estado" / "historial.json"
            r = cerebro.hacer_como_dueno("vertical", {"datos": {"tema": "Messi gana"}})
        self.assertTrue(r["publicado"])
        self.assertIn("Messi gana", r["resumen"])

    def test_respaldo_si_la_principal_no_responde(self):
        url = self._servidor()
        with mock.patch.dict(os.environ, {"HYAKIAERA_URL": "http://127.0.0.1:1", "HYAKIAERA_URL_RESPALDO": url}):
            self.assertEqual(cerebro.elegir_url(), url)

    def test_clave_cifrada_entre_corridas(self):
        with mock.patch.dict(os.environ, {"HYAKIAERA_CIFRADO": "mi-contrasena"}):
            cerebro.ESTADO_DIR.mkdir(parents=True)
            (cerebro.ESTADO_DIR / "clave.txt").write_text("clave-secreta")
            cerebro.guardar_cifrado()
            self.assertNotIn(b"clave-secreta", cerebro.GUARDADO.read_bytes())
            (cerebro.ESTADO_DIR / "clave.txt").unlink()
            cerebro.restaurar_guardado()
            self.assertEqual((cerebro.ESTADO_DIR / "clave.txt").read_text(), "clave-secreta")

    def test_puntos_de_conexion(self):
        cerebro._punto("viralfinder", "verde", "Tu API: bien")
        cerebro._punto("youtube_2", "rojo", "YouTube 2: mal")
        cerebro.escribir_conexiones()
        texto = cerebro.CONEXIONES.read_text()
        self.assertIn("🟢 Tu API: bien", texto)
        self.assertIn("🔴 YouTube 2: mal", texto)

    def test_ficha_valida(self):
        ficha = json.loads(cerebro.FICHA.read_text())
        self.assertEqual(ficha["id"], "fabrica-videos")
        permitidas = {"hyakids", "desvergue", "notengorespuestas", "muebleria", "personal", "juego"}
        self.assertTrue(set(ficha["marcas"]) <= permitidas)
        self.assertTrue(all(d["marca"] in permitidas for d in ficha["destinos"]))
        self.assertTrue(all(d["via"] in ("directo", "desvergue_api", "publicador_cerebro") for d in ficha["destinos"]))
        self.assertTrue(all(not any(ch.isdigit() for ch in c["accion"]) for c in ficha["capacidades"]))
        acciones = {c["accion"] for c in ficha["capacidades"]}
        self.assertIn("diagnostico.reparar", acciones)
        # Solo NOMBRES de credenciales (como pide el contrato), nunca valores
        texto = cerebro.FICHA.read_text()
        for prohibido in ("inv_", "ya29.", "1//0", "Bearer "):
            self.assertNotIn(prohibido, texto)


if __name__ == "__main__":
    unittest.main()
