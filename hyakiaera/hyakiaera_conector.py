"""Conector HYAKIAERA (contrato v0.1) — copia este archivo dentro de tu herramienta.

Solo usa la biblioteca estándar de Python 3.9+. Si el cerebro no está configurado o no
responde, NO hace nada que detenga a la herramienta: guarda lo pendiente y reintenta.

Uso:
    from hyakiaera_conector import Conector
    cerebro = Conector()          # lee la configuración de las variables de entorno
    cerebro.iniciar()             # se conecta, se registra y manda pulsos (en segundo plano)
    cerebro.evento("publicacion.hecha", marca="desvergue",
                   datos={"plataforma": "youtube", "url": "https://youtu.be/...", "titulo": "..."})

    # Qué está haciendo y qué le falta (se ve en el panel del cerebro)
    cerebro.actividad("trabajando", "Video: Las 5 ciudades más caras")
    cerebro.actividad("descansando")
    cerebro.necesito("Renovar el token de YouTube de @NOTENGORESPUESTAS")

    # Recibir órdenes del cerebro: una función por acción. Devuelve un dict con el resultado
    # (incluye "resumen" o "motivo" en palabras sencillas). Si lanza un error, la orden
    # queda como fallida con ese motivo.
    @cerebro.al_recibir("voz.generar")
    def hacer_voz(orden):
        audio = generar_voz(orden["datos"]["texto"])
        return {"resumen": "Voz lista", "archivo": audio}

    @cerebro.al_recibir("diagnostico.reparar")      # el jefe de producción la usa cuando algo falla
    def diagnosticar(orden):
        return {"resumen": "El token de YouTube venció; lo renové y publiqué de nuevo"}

    # Admin → «Conexión al cerebro»: el dueño pega direcciones, invitación o clave y se guardan para siempre
    cerebro.guardar_ajustes(url="http://127.0.0.1:8790", url_respaldo="https://cerebro.desvergueofficial.com",
                            invitacion="...", clave="")   # clave: solo si el dueño creó una clave manual
    cerebro.ajustes()                 # para mostrar lo guardado y el punto de conexión

    # Lo que el dueño pidió recordar (sus gustos y reglas): respétalo siempre
    reglas = cerebro.notas_del_dueno()      # también llega en cada orden: orden["notas_del_dueno"]

    # El punto de conexión para la pantalla de la herramienta (verde = conectada)
    e = cerebro.estado_conexion()   # {"color": "verde", "texto": "Conectada al cerebro HYAKIAERA", ...}

    # Pedir una función a otra herramienta, sin saber cuál la hace
    pedido = cerebro.pedir("voz.generar", {"texto": "Hola"}, instrucciones="Voz de niña, alegre")
    resultado = cerebro.esperar(pedido, minutos=10)   # None si aún no termina

    # --- Nuevo en 0.8 -------------------------------------------------------------------
    # Despertar / apagar / reiniciar: el cerebro manda «herramienta.apagar» o «herramienta.reiniciar».
    # Solo se hace si la herramienta no está trabajando. Di cómo se apaga tu herramienta:
    @cerebro.al_apagar
    def apagar():
        servidor.detener()          # lo que cierre tu herramienta con cuidado

    # Archivos: bajar lo que te mandan en una orden (orden["datos"]["archivos"]) a una carpeta
    rutas = cerebro.bajar_archivos(orden, "entradas/")

    # Publicar sin doble publicación: pregunta antes y avisa después (con la orden y el archivo)
    if not cerebro.ya_publicado(orden=orden["id"], archivo="video.mp4")["publicado"]:
        url = subir_a_youtube("video.mp4")
        cerebro.publicado("youtube", url, marca="desvergue", titulo="...", cuenta="@DESVERGUEOFFICIAL",
                          orden=orden["id"], archivo="video.mp4", porque="Lo pidió el dueño / tocaba por horario")

    # Buzón de alertas del cerebro (muéstralo en la pantalla de la herramienta)
    for a in cerebro.alertas():     # [{"tipo": "actualizacion|error|info", "texto": ..., "fecha": ...}]
        ...
    cerebro.marcar_leidas()

    # Las APIs que conoce el cerebro (las de tus otras herramientas y las del dueño, sin claves)
    menu = cerebro.apis()

    # Se actualiza solo: baja el conector nuevo SOLO de su propio cerebro, guarda copia del viejo en
    # hyakiaera/estado/ y el nuevo se usa al reiniciar. Para no hacerlo: HYAKIAERA_AUTOACTUALIZAR=0

Variables de entorno:
    HYAKIAERA_URL           dirección del cerebro, por ejemplo http://127.0.0.1:8790
    HYAKIAERA_URL_RESPALDO  otras direcciones (separadas por coma) por si la principal no responde
                            (lo guardado en la pantalla de Ajustes manda sobre estas variables)
    HYAKIAERA_INVITACION    código de invitación (solo la primera vez)
    HYAKIAERA_CLAVE         clave de la herramienta (opcional: el conector la recibe solo)
    HYAKIAERA_INSTANCIA     nombre de esta computadora, solo si la herramienta está en varias
                            (así el cerebro reparte el trabajo: la orden va a la PC libre)
    HYAKIAERA_CLAVE_API     clave de la API de TU herramienta, para que el cerebro la pueda usar
    HYAKIAERA_FICHA         ruta de la ficha (por defecto hyakiaera/ficha.json)
    HYAKIAERA_ESTADO        carpeta donde guarda clave y pendientes (por defecto hyakiaera/estado)
                            ¡Pon esa carpeta en .gitignore!
"""
import base64
import json
import logging
import os
import platform
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("hyakiaera")
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ESPERAS = (60, 300, 900, 3600)  # reintentos: 1 min, 5 min, 15 min, 1 h
VERSION = "0.12"
_SECRETO = re.compile(r"clave|password|contrase|token|secret|api_?key|cookie|pin\b", re.I)
# Quién puede pedir diagnóstico y reparación del conector (nunca otra herramienta)
_ORIGENES_CEREBRO = ("dueno", "jefe", "cerebro", "puente", "piloto", "proyecto", "receta")


def nuevo_id() -> str:
    """Id único ordenado por tiempo (ULID)."""
    n = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    return "".join(_CROCKFORD[(n >> (5 * i)) & 31] for i in range(25, -1, -1))


class Conector:
    def __init__(self, url=None, invitacion=None, clave=None, instancia=None, clave_api=None,
                 ficha=None, estado=None, cada_s=60):
        e = os.environ.get
        # En qué computadora está esta copia (0.11): si no se dice, el nombre de la PC. Así, si la misma
        # herramienta está en dos PCs, el cerebro las distingue y pasa el trabajo a la otra si una se apaga.
        self.instancia = instancia if instancia is not None else (
            e("HYAKIAERA_INSTANCIA", "") or re.sub(r"[^a-z0-9-]+", "-", platform.node().lower()).strip("-")[:40])
        self.clave_api = clave_api or e("HYAKIAERA_CLAVE_API", "")
        self.ruta_ficha = Path(ficha or e("HYAKIAERA_FICHA", "hyakiaera/ficha.json"))
        self.estado = Path(estado or e("HYAKIAERA_ESTADO", "hyakiaera/estado"))
        # Direcciones del cerebro: lo guardado en la pantalla de Ajustes manda; si no, el .env.
        # Se guardan en hyakiaera/estado/ajustes.json, que ninguna actualización debe borrar.
        self._url_inicial = (url or e("HYAKIAERA_URL", "")).rstrip("/")
        self._respaldo_inicial = e("HYAKIAERA_URL_RESPALDO", "")
        self._invitacion_inicial = invitacion or e("HYAKIAERA_INVITACION", "")
        self._cargar_ajustes()
        self.cada_s = cada_s
        self._clave = clave or e("HYAKIAERA_CLAVE", "") or self._leer("clave.txt")
        self._lock = threading.Lock()
        self._registrada = False
        self._visto = 0.0  # última vez que el cerebro respondió bien
        self._detener = threading.Event()
        self._manejadores = {}
        self._botones: dict[str, str] = {}   # acción → para qué sirve (botones del dueño)
        self._ajustes: dict[str, dict] = {}  # ajustes que el cerebro puede cambiar
        self._actividad = {"actividad": "descansando", "haciendo": "", "necesita": []}
        # Buzón en GitHub (herramientas que corren en GitHub Actions): si el cerebro no responde por
        # internet, las órdenes, respuestas, eventos y el pulso viajan por la rama hyakiaera-buzon
        # del propio repositorio. Lo activa el secreto HYAKIAERA_BUZON=1 que pone el cerebro.
        self.repo_github = e("GITHUB_REPOSITORY", "")
        self._token_github = e("GITHUB_TOKEN", "")
        self.buzon = e("HYAKIAERA_BUZON", "") == "1" and bool(self.repo_github and self._token_github)
        self._del_buzon: set[str] = set()
        self._pulso_buzon = 0.0
        self._ultimo_error = ""
        self._al_apagar = None
        self._al_reiniciar = None
        self._trabajando = 0
        self._alertas: list[dict] = []
        self._revisado_alertas = 0.0
        self._revisado_conector = 0.0
        self.autoactualizar = e("HYAKIAERA_AUTOACTUALIZAR", "1") != "0"
        # Órdenes que toda herramienta atiende (si la herramienta registra la suya, manda la suya)
        self._manejadores.update({"herramienta.apagar": self._orden_apagar, "herramienta.reiniciar": self._orden_reiniciar,
                                  "herramienta.despertar": lambda o: {"resumen": "Estoy despierta y conectada"},
                                  "conector.actualizar": lambda o: self.actualizar_conector(forzar=True),
                                  "conector.diagnostico": self._orden_diagnostico, "conector.reparar": self._orden_reparar,
                                  "ajustes.ver": self._orden_ajustes_ver, "ajustes.cambiar": self._orden_ajustes_cambiar,
                                  "herramienta.actualizar": self._orden_actualizar})
        self._al_actualizar = None

    # --- Ajustes: direcciones del cerebro (pantalla de Ajustes de la herramienta) ---------
    def _cargar_ajustes(self) -> None:
        try:
            guardado = json.loads(self._leer("ajustes.json") or "{}")
        except ValueError:
            guardado = {}
        principal = (guardado.get("url") or self._url_inicial).rstrip("/")
        respaldo = guardado.get("url_respaldo", self._respaldo_inicial)
        self.invitacion = guardado.get("invitacion") or self._invitacion_inicial
        try:
            aprendidas = json.loads(self._leer("direcciones.json") or "[]")
        except ValueError:
            aprendidas = []
        urls = [principal] + [u.strip() for u in str(respaldo).split(",")] + aprendidas
        self.urls = list(dict.fromkeys(u.rstrip("/") for u in urls if u and u.strip()))
        self.url = self.urls[0] if self.urls else ""

    def ajustes(self) -> dict:
        """Lo que muestra la sección «Conexión al cerebro» de los Ajustes (sin la clave)."""
        respaldo = [u for u in self.urls[1:]]
        return {"url": self.urls[0] if self.urls else "", "url_respaldo": ", ".join(respaldo),
                "invitacion": self.invitacion, "tiene_clave": bool(self._clave),   # la clave nunca se muestra
                "usando": self.url, **self.estado_conexion()}

    def guardar_ajustes(self, url: str = "", url_respaldo: str = "", invitacion: str = "", clave: str = "") -> dict:
        """Guarda lo que el dueño pegó en Admin → «Conexión al cerebro» y prueba la conexión enseguida.
        clave: la clave manual que el dueño creó en el panel del cerebro (🔑); no necesita aprobación."""
        if clave.strip():
            self._clave, self._registrada = clave.strip(), False
            self._escribir("clave.txt", self._clave)
            self._escribir("solicitud.json", "")
        anterior = json.loads(self._leer("ajustes.json") or "{}")
        self._escribir("ajustes.json", json.dumps({
            "url": url.strip().rstrip("/") or anterior.get("url", ""),
            "url_respaldo": url_respaldo.strip() if url_respaldo is not None else anterior.get("url_respaldo", ""),
            "invitacion": invitacion.strip() or anterior.get("invitacion", ""),
        }, ensure_ascii=False))
        self._cargar_ajustes()
        try:
            self.conectar()
        except OSError:
            pass
        return self.ajustes()

    # --- Utilidades --------------------------------------------------------------------
    @property
    def activo(self) -> bool:
        return bool(self.url) or self.buzon

    @property
    def conectado(self) -> bool:
        return bool(self._clave) and self._registrada

    def _leer(self, nombre: str) -> str:
        archivo = self.estado / nombre
        return archivo.read_text(encoding="utf-8").strip() if archivo.exists() else ""

    def _escribir(self, nombre: str, texto: str) -> None:
        self.estado.mkdir(parents=True, exist_ok=True)
        (self.estado / nombre).write_text(texto, encoding="utf-8")

    def ficha(self) -> dict:
        return json.loads(self.ruta_ficha.read_text(encoding="utf-8"))

    def _pedir(self, metodo: str, ruta: str, cuerpo=None, cabeceras=None):
        """Prueba la dirección que funcionó la última vez y, si no responde, las de respaldo."""
        orden = [self.url] + [u for u in self.urls if u != self.url]
        ultimo_error = None
        for base in orden:
            try:
                resultado = self._pedir_a(base, metodo, ruta, cuerpo, cabeceras)
            except OSError as err:  # sin respuesta (apagado, sin internet): se prueba la siguiente
                ultimo_error = err
                continue
            if base != self.url:
                log.info("HYAKIAERA: ahora uso la dirección %s", base)
                self.url = base
            return resultado
        raise ultimo_error or OSError("Sin dirección del cerebro")

    def _pedir_a(self, base: str, metodo: str, ruta: str, cuerpo=None, cabeceras=None):
        datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
        req = urllib.request.Request(base + ruta, data=datos, method=metodo)
        req.add_header("Content-Type", "application/json")
        # Cloudflare bloquea el nombre que Python manda por defecto (Python-urllib): con este pasa.
        req.add_header("User-Agent", f"HYAKIAERA-Conector/{VERSION} (+https://github.com/hyakiaera)")
        if self._clave:
            req.add_header("Authorization", "Bearer " + self._clave)
        if self.instancia:
            req.add_header("X-Hyakiaera-Instancia", self.instancia)
        for k, v in (cabeceras or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                texto = r.read() or b"{}"
            try:
                return r.status, json.loads(texto)
            except ValueError:  # una página web en vez del cerebro (aviso de Cloudflare, otro programa)
                self._ultimo_error = f"{base} no es el cerebro (contestó una página web)"
                raise OSError(self._ultimo_error) from None
        except urllib.error.HTTPError as err:
            try:
                return err.code, json.loads(err.read() or b"{}")
            except ValueError:
                # No contestó el cerebro sino algo en medio (Cloudflare, el túnel caído, otro
                # programa en ese puerto): se cuenta como «no responde» y se prueba la siguiente dirección.
                self._ultimo_error = f"{base} respondió {err.code} (no es el cerebro: ¿Cloudflare o túnel caído?)"
                raise OSError(self._ultimo_error) from None
        except OSError as err:
            self._ultimo_error = f"{base}: {err}"
            raise

    # --- Conexión ----------------------------------------------------------------------
    def conectar(self) -> bool:
        """Un paso de la conexión. Devuelve True cuando ya está registrada."""
        if not self.activo:
            return False
        if self.buzon:
            try:
                return self._conectar()
            except OSError:
                log.info("HYAKIAERA: el cerebro no responde por internet; uso el buzón de GitHub")
                return False
        return self._conectar()

    def _conectar(self) -> bool:
        if not self.url:
            return False
        if not self._clave and not self._pedir_clave():
            return False
        status, resp = self._pedir("POST", "/v1/herramientas/registro", self.ficha())
        if status == 403:  # la clave ya no sirve: se pide de nuevo
            log.warning("HYAKIAERA: la clave fue rechazada; se pedirá otra")
            self._clave = ""
            self._escribir("clave.txt", "")
            return False
        if status != 200:
            log.warning("HYAKIAERA: el registro respondió %s: %s", status, resp)
            return False
        self._registrada = True
        self._visto = time.time()
        log.info("HYAKIAERA: conectada al cerebro")
        return True

    def _pedir_clave(self) -> bool:
        pendiente = self._leer("solicitud.json")
        if pendiente:
            sol = json.loads(pendiente)
            status, resp = self._pedir("GET", f"/v1/conectar/{sol['id']}",
                                       cabeceras={"X-Hyakiaera-Recoger": sol["recoger"]})
            if status == 200 and resp.get("clave"):
                self._clave = resp["clave"]
                self._escribir("clave.txt", self._clave)
                self._escribir("solicitud.json", "")
                return True
            if status == 200 and resp.get("estado") == "pendiente":
                log.info("HYAKIAERA: esperando que el dueño apruebe la conexión en el panel")
                return False
            # rechazada, perdida o ya entregada: se vuelve a pedir
            self._escribir("solicitud.json", "")
        if not self.invitacion:
            log.warning("HYAKIAERA: falta HYAKIAERA_INVITACION (o HYAKIAERA_CLAVE)")
            return False
        status, resp = self._pedir("POST", "/v1/conectar",
                                   {"ficha": self.ficha(), "instancia": self.instancia, "clave_api": self.clave_api},
                                   {"X-Hyakiaera-Invitacion": self.invitacion})
        if status == 200:
            self._escribir("solicitud.json", json.dumps({"id": resp["solicitud"], "recoger": resp["recoger"]}))
            log.info("HYAKIAERA: solicitud enviada; el dueño debe aprobarla en el panel del cerebro")
        else:
            log.warning("HYAKIAERA: la solicitud respondió %s: %s", status, resp)
            self._ultimo_error = (f"el cerebro respondió {status}: "
                                  + str(resp.get("detail") if isinstance(resp, dict) else resp)[:200])
        return False

    # --- Pulso, actividad y necesidades ------------------------------------------------
    def actividad(self, que: str, haciendo: str = "") -> None:
        """que: trabajando, descansando o esperando. Se manda en el siguiente pulso."""
        self._actividad.update(actividad=que, haciendo=haciendo)

    def necesito(self, *cosas: str) -> None:
        """Lo que la herramienta necesita del dueño o de otras (vacío = nada)."""
        self._actividad["necesita"] = list(cosas)

    def pulso(self, estado: str = "ok", detalle: str = "") -> bool:
        if self.buzon:
            try:
                if self.conectado and self._pulso_http(estado, detalle):
                    return True
            except OSError:
                pass
            return self._pulso_al_buzon(estado, detalle)
        if not self.conectado:
            return False
        return self._pulso_http(estado, detalle)

    def _pulso_http(self, estado: str, detalle: str) -> bool:
        ficha_id = self.ficha()["id"]
        status, resp = self._pedir("POST", f"/v1/herramientas/{ficha_id}/pulso",
                                   {"estado": estado, "detalle": detalle, "instancia": self.instancia,
                                    # en qué computadora está (para que el cerebro reparta el trabajo)
                                    "equipo": platform.node(), "conector": VERSION, **self._actividad,
                                    # dónde está y todo lo que de verdad sabe hacer (0.9)
                                    "ruta_conector": str(Path(__file__).resolve()), "sabe": self.sabe(),
                                    # botones del dueño y ajustes que el cerebro puede cambiar (0.11)
                                    "botones": self._botones, "ajustes": self.ajustes_herramienta(),
                                    "actualizable": self._al_actualizar is not None})
        if status == 404:
            self._registrada = False
        if status == 200:
            self._visto = time.time()
            if resp.get("registrate"):  # el dueño pulsó «🔄 Reconectar»: se manda la ficha otra vez
                self._registrada = False
            nuevas = [u.rstrip("/") for u in (resp.get("direcciones") or []) if isinstance(u, str) and u.startswith("http")]
            if nuevas and set(nuevas) - set(self.urls):
                # El cerebro avisa sus otras direcciones (túnel, otras computadoras): se guardan solas
                usando = self.url
                self._escribir("direcciones.json", json.dumps(nuevas[:10]))
                self._cargar_ajustes()
                self.url = usando if usando in self.urls else self.url
        return status == 200

    def notas_del_dueno(self) -> list[str]:
        """Lo que el dueño pidió recordar para esta herramienta (reglas, gustos, detalles).
        También llegan en cada orden como orden["notas_del_dueno"]."""
        if not self.conectado:
            return []
        status, resp = self._pedir("GET", "/v1/notas/mias")
        return [n["texto"] for n in resp] if status == 200 and isinstance(resp, list) else []

    def estado_conexion(self) -> dict:
        """Para mostrar en la pantalla de la herramienta un punto de color con su texto."""
        if not self.activo:
            return {"estado": "sin_cerebro", "color": "gris", "texto": "Sin cerebro HYAKIAERA (trabaja sola)"}
        if self.conectado and time.time() - self._visto < 3 * self.cada_s:
            nuevas = sum(1 for a in self._alertas if not a.get("leida"))
            return {"estado": "conectada", "color": "verde", "texto": "Conectada al cerebro HYAKIAERA"
                    + (f" · 📬 {nuevas} alertas" if nuevas else ""), "alertas": nuevas}
        if self.conectado:
            return {"estado": "sin_respuesta", "color": "rojo", "texto": "El cerebro no responde (la herramienta sigue trabajando)"}
        if self._leer("solicitud.json"):
            return {"estado": "esperando", "color": "amarillo", "texto": "Esperando que el dueño apruebe la conexión en el panel"}
        if self._ultimo_error:
            return {"estado": "sin_respuesta", "color": "rojo", "texto": f"No llego al cerebro: {self._ultimo_error}"}
        return {"estado": "conectando", "color": "gris", "texto": "Conectando con el cerebro HYAKIAERA…"}

    # --- Órdenes ------------------------------------------------------------------------
    def al_recibir(self, accion: str):
        """Decorador: la función que atiende las órdenes de esa acción ("*" = cualquiera)."""
        def registrar(funcion):
            self._manejadores[accion] = funcion
            return funcion
        return registrar

    # --- Tus botones = funciones del cerebro, y tus pasos (0.11) ------------------------
    def boton(self, accion: str, descripcion: str = ""):
        """Decorador para CADA botón que el dueño aprieta a mano. La misma función:
        - la puede pedir el cerebro como orden (igual que @al_recibir), y
        - cuando el dueño la usa a mano, le avisa al cerebro el paso (qué hizo y con qué datos),
          para que el cerebro aprenda sus recetas y las repita.
        La función recibe un dict con sus datos (como orden["datos"]) y devuelve {"resumen": ...}.

            @cerebro.boton("clip.crear", "Clip de un link de YouTube")
            def clip_ahora(datos):
                ...
                return {"resumen": "Clip listo", "archivo": ruta}

            clip_ahora({"url": link})     # cuando el dueño aprieta «clip ahora» en la pantalla
        """
        def registrar(funcion):
            self._botones[accion] = descripcion or (funcion.__doc__ or "").strip().split("\n")[0][:200]
            self._manejadores[accion] = lambda orden: funcion(dict(orden.get("datos") or {},
                                                                   _orden=orden["id"], _instrucciones=orden.get("instrucciones", "")))

            def a_mano(datos=None, **mas):
                datos = {**(datos or {}), **mas}
                inicio = time.time()
                try:
                    r = funcion(datos)
                except Exception as err:
                    self.paso(accion, datos, {"error": f"{type(err).__name__}: {err}"[:300]}, time.time() - inicio)
                    raise
                self.paso(accion, datos, r, time.time() - inicio)
                return r
            a_mano.__name__ = getattr(funcion, "__name__", accion)
            a_mano.funcion = funcion
            return a_mano
        return registrar

    def paso(self, accion: str, datos: dict | None = None, resultado=None, segundos: float | None = None) -> None:
        """Avisa al cerebro un paso que el dueño hizo a mano (sin claves). Nunca falla."""
        limpio = {k: v for k, v in (datos or {}).items()
                  if not k.startswith("_") and not _SECRETO.search(k) and isinstance(v, (str, int, float, bool, list, dict))}
        r = resultado if isinstance(resultado, dict) else {"resumen": str(resultado)[:300]} if resultado is not None else {}
        self.evento("dueno.paso", {"accion": accion, "datos": json.loads(json.dumps(limpio, default=str)),
                                   "resumen": str(r.get("resumen") or r.get("error") or "")[:300],
                                   "archivo": str(r.get("archivo") or "")[:400], "error": bool(r.get("error")),
                                   "segundos": round(segundos, 1) if segundos is not None else None})

    def progreso(self, orden_id: str, datos: dict) -> None:
        """Guarda cómo va una orden larga (por ejemplo {"paso": 3, "carpeta": ...}). Si esta PC se apaga, la
        misma herramienta en otra PC recibe la orden con datos["progreso"] y puede seguir o empezar de nuevo."""
        if self.conectado:
            try:
                self._pedir("POST", f"/v1/ordenes/{orden_id}/progreso", {"progreso": datos})
            except OSError:
                pass

    # --- Ajustes que el cerebro puede cambiar (0.11) -------------------------------------
    def ajuste(self, nombre: str, leer, cambiar, descripcion: str = "", opciones: list | None = None):
        """Un ajuste importante que el cerebro puede ver y cambiar como el dueño (duración del clip, widgets de la
        escena, canal, calidad…). Nunca claves ni contraseñas. leer() → valor; cambiar(valor) → aplica."""
        if _SECRETO.search(nombre):
            raise ValueError("Las claves no son ajustes: nunca se cambian desde el cerebro")
        self._ajustes[nombre] = {"leer": leer, "cambiar": cambiar, "descripcion": descripcion, "opciones": opciones}

    def ajustes_herramienta(self) -> list[dict]:
        """Los ajustes de la herramienta que el cerebro puede ver y cambiar (no los de la conexión)."""
        salida = []
        for n, a in self._ajustes.items():
            try:
                valor = a["leer"]()
            except Exception as err:  # noqa: BLE001
                valor = f"(no se pudo leer: {err})"
            salida.append({"nombre": n, "descripcion": a["descripcion"], "opciones": a["opciones"],
                           "valor": valor if isinstance(valor, (str, int, float, bool)) or valor is None else str(valor)[:200]})
        return salida

    def _orden_ajustes_ver(self, orden: dict) -> dict:
        return {"resumen": f"{len(self._ajustes)} ajustes", "ajustes": self.ajustes_herramienta()}

    def _orden_ajustes_cambiar(self, orden: dict) -> dict:
        cambios = (orden.get("datos") or {}).get("cambios") or {}
        hecho, antes = [], {}
        for n, v in cambios.items():
            a = self._ajustes.get(n)
            if not a:
                hecho.append(f"«{n}» no es un ajuste de esta herramienta")
                continue
            if a["opciones"] and v not in a["opciones"]:
                hecho.append(f"«{v}» no es una opción de «{n}»")
                continue
            antes[n] = a["leer"]()
            a["cambiar"](v)
            hecho.append(f"{n}: {antes[n]} → {v}")
        return {"resumen": "; ".join(hecho) or "Nada que cambiar", "antes": antes, "ajustes": self.ajustes_herramienta()}

    def revisar_ordenes(self, esperar: bool = False) -> int:
        """Pide al cerebro las órdenes pendientes y las atiende en segundo plano.
        esperar=True: espera a terminarlas (para corridas que se apagan solas, como GitHub Actions)."""
        ordenes = []
        if self.conectado:
            try:
                status, resp = self._pedir("GET", "/v1/ordenes/mias")
                ordenes = resp if status == 200 else []
            except OSError:
                if not self.buzon:
                    raise
        if self.buzon:
            ordenes += self._ordenes_del_buzon()
        hilos = [threading.Thread(target=self._atender, args=(orden,), name=f"orden-{orden['id']}", daemon=True)
                 for orden in ordenes]
        for hilo in hilos:
            hilo.start()
        if esperar:
            for hilo in hilos:
                hilo.join()
        return len(ordenes)

    def _atender(self, orden: dict) -> None:
        manejador = self._manejadores.get(orden["accion"])
        if manejador is None and not orden["accion"].startswith(("herramienta.", "conector.", "ajustes.")):
            manejador = self._manejadores.get("*")
        if manejador is None:
            self._responder(orden["id"], "fallida", motivo=f"no_soportada: esta herramienta todavía no sabe hacer «{orden['accion']}» "
                                                        "(no hay una función real para eso; no se simula)")
            return
        if (orden["accion"].startswith(("conector.", "ajustes.")) or orden["accion"] == "herramienta.actualizar") \
                and orden.get("origen") not in _ORIGENES_CEREBRO:
            self._responder(orden["id"], "fallida", motivo="Solo el cerebro (o el dueño) puede pedir esto")
            return
        self._responder(orden["id"], "aceptada")
        propia = not orden["accion"].startswith(("herramienta.", "conector.", "ajustes."))
        self._trabajando += propia
        try:
            resultado = manejador(orden) or {}
            self._responder(orden["id"], "terminada", resultado=resultado)
        except Exception as e:  # la orden falla, la herramienta no
            log.exception("HYAKIAERA: la orden %s falló", orden["id"])
            self._responder(orden["id"], "fallida", motivo=f"{type(e).__name__}: {e}"[:2000])
        finally:
            self._trabajando -= propia

    # --- Actualizarse cuando el cerebro se lo pide (0.12) ------------------------------
    def al_actualizar(self, funcion):
        """Decorador: cómo se actualiza la herramienta (lo mismo que hace su botón «Actualizar»). Así, si el botón falla
        o el dueño no está, el cerebro se lo pide con herramienta.actualizar. Devuelve un dict con «resumen»."""
        self._al_actualizar = funcion
        return funcion

    def _orden_actualizar(self, orden: dict) -> dict:
        if self._al_actualizar is None:
            raise RuntimeError("no_soportada: esta herramienta todavía no le dio al conector su función de actualizar "
                               "(@cerebro.al_actualizar, ver CONECTAR.md 6e)")
        return self._al_actualizar() or {"resumen": "Actualizada"}

    # --- Despertar, apagar y reiniciar (0.8) --------------------------------------------
    def al_apagar(self, funcion):
        """Decorador: cómo se apaga la herramienta con cuidado (el cerebro lo pide con herramienta.apagar)."""
        self._al_apagar = funcion
        return funcion

    def al_reiniciar(self, funcion):
        self._al_reiniciar = funcion
        return funcion

    def _ocupada(self) -> bool:
        return self._trabajando > 0 or self._actividad.get("actividad") == "trabajando"

    def _orden_apagar(self, orden: dict) -> dict:
        return self._cerrar(self._al_apagar, "apagar")

    def _orden_reiniciar(self, orden: dict) -> dict:
        return self._cerrar(self._al_reiniciar, "reiniciar")

    def _cerrar(self, funcion, que: str) -> dict:
        if self._ocupada():
            raise RuntimeError(f"Está trabajando: no me {que} ahora (lo intento cuando termine si el cerebro lo pide otra vez)")
        if funcion is None:
            raise RuntimeError(f"Esta herramienta no sabe {que}se sola: en su código falta @cerebro.al_{que}")
        threading.Timer(3, funcion).start()  # primero contesta al cerebro, luego se apaga
        return {"resumen": f"Listo: me voy a {que} en 3 segundos"}

    # --- Diagnóstico y reparación: solo para el cerebro (0.9) -----------------------------
    def diagnostico(self) -> dict:
        """Todo lo que el cerebro necesita para saber qué le pasa (sin claves)."""
        def lineas(nombre, n=5):
            a = self.estado / nombre
            return a.read_text(encoding="utf-8").splitlines()[-n:] if a.exists() else []
        try:
            ficha = self.ficha()
            ficha_ok = bool(ficha.get("id") and ficha.get("capacidades"))
        except (OSError, ValueError) as err:
            ficha, ficha_ok = {}, False
            self._ultimo_error = f"ficha: {err}"
        return {"conector": VERSION, "python": platform.python_version(), "sistema": platform.platform(),
                "equipo": platform.node(), "ruta_conector": str(Path(__file__).resolve()),
                "ficha_ok": ficha_ok, "ficha_id": ficha.get("id", ""), "version_herramienta": ficha.get("version", ""),
                "direcciones": self.urls, "usando": self.url, "conectada": self.conectado,
                "estado": self.estado_conexion(), "ultimo_error": self._ultimo_error,
                "sabe": self.sabe(), "trabajando": self._trabajando, "actividad": self._actividad,
                "bandeja_pendientes": len(lineas("bandeja.jsonl", 10000)),
                "rechazados": [json.loads(l).get("motivo") for l in lineas("rechazados.jsonl") if l.strip()],
                "buzon_github": self.buzon, "autoactualizar": self.autoactualizar}

    def sabe(self) -> list[str]:
        """Las funciones que de verdad atiende (las de la herramienta, no las del conector)."""
        return sorted(a for a in self._manejadores if a != "*" and not a.startswith(("herramienta.", "conector.", "ajustes.")))

    def _orden_diagnostico(self, orden: dict) -> dict:
        d = self.diagnostico()
        problemas = [x for x in (
            "" if d["ficha_ok"] else "La ficha hyakiaera/ficha.json falta o está mal",
            f"Último error: {d['ultimo_error']}" if d["ultimo_error"] else "",
            f"{len(d['rechazados'])} avisos rechazados por el cerebro" if d["rechazados"] else "",
            f"{d['bandeja_pendientes']} avisos sin enviar" if d["bandeja_pendientes"] else "") if x]
        return {"resumen": "Todo bien en la conexión" if not problemas else "; ".join(problemas), "diagnostico": d}

    def _orden_reparar(self, orden: dict) -> dict:
        """Arreglos conocidos y seguros (nunca código libre): reconectar, direcciones, bandeja, actualizar, reiniciar."""
        pedidos = (orden.get("datos") or {}).get("que") or ["reconectar", "bandeja"]
        pedidos = [pedidos] if isinstance(pedidos, str) else list(pedidos)
        hecho = []
        for que in pedidos:
            if que == "reconectar":
                self._registrada = False
                hecho.append("Mandaré la ficha otra vez")
            elif que == "direcciones":
                (self.estado / "direcciones.json").unlink(missing_ok=True)
                self._cargar_ajustes()
                hecho.append("Olvidé las direcciones aprendidas y volví a las de Ajustes")
            elif que == "bandeja":
                r = self.estado / "rechazados.jsonl"
                if r.exists():
                    with self._lock:
                        with open(self._bandeja(), "a", encoding="utf-8") as f:
                            for l in r.read_text(encoding="utf-8").splitlines():
                                if l.strip():
                                    f.write(json.dumps(json.loads(l)["evento"], ensure_ascii=False) + "\n")
                        r.rename(self.estado / f"rechazados-{int(time.time())}.jsonl")
                hecho.append(f"Reenvié {self.vaciar_bandeja()} avisos")
            elif que == "actualizar":
                hecho.append(self.actualizar_conector(forzar=True)["resumen"])
            elif que == "reiniciar":
                hecho.append(self._orden_reiniciar(orden)["resumen"])
            else:
                hecho.append(f"«{que}» no es un arreglo conocido (no se hace nada)")
        return {"resumen": "; ".join(hecho), "diagnostico": self.diagnostico()}

    # --- Archivos (0.8) ------------------------------------------------------------------
    def bajar_archivos(self, orden: dict, carpeta: str | Path) -> list[str]:
        """Baja los archivos que llegan en la orden: datos.archivos = [{"url": ...} | {"orden": id, "n": 0}
        | "ruta local"]. Devuelve las rutas en esta PC."""
        destino = Path(carpeta)
        destino.mkdir(parents=True, exist_ok=True)
        rutas = []
        for i, a in enumerate((orden.get("datos") or {}).get("archivos") or []):
            a = {"ruta": a} if isinstance(a, str) and not a.startswith("http") else ({"url": a} if isinstance(a, str) else a)
            try:
                if a.get("ruta") and Path(a["ruta"]).exists():
                    rutas.append(str(Path(a["ruta"])))
                    continue
                if a.get("url"):
                    req = urllib.request.Request(a["url"], headers={"User-Agent": f"HYAKIAERA-Conector/{VERSION}"})
                    nombre = a.get("nombre") or Path(a["url"].split("?")[0]).name or f"archivo_{i}"
                elif a.get("orden") is not None:
                    req = urllib.request.Request(f"{self.url}/v1/herramientas/yo/archivo/{a['orden']}/{int(a.get('n', 0))}",
                                                 headers={"Authorization": "Bearer " + self._clave,
                                                          "User-Agent": f"HYAKIAERA-Conector/{VERSION}"})
                    nombre = a.get("nombre") or f"{a['orden']}_{a.get('n', 0)}"
                else:
                    continue
                ruta = destino / nombre
                with urllib.request.urlopen(req, timeout=300) as r, open(ruta, "wb") as f:
                    while True:
                        parte = r.read(1 << 20)
                        if not parte:
                            break
                        f.write(parte)
                rutas.append(str(ruta))
            except (OSError, ValueError) as err:
                log.warning("HYAKIAERA: no pude bajar el archivo %s: %s", a, err)
        return rutas

    # --- Publicaciones sin repetir (0.8) -------------------------------------------------
    @staticmethod
    def huella(archivo: str | Path) -> str:
        import hashlib
        h = hashlib.sha256()
        with open(archivo, "rb") as f:
            for parte in iter(lambda: f.read(1 << 20), b""):
                h.update(parte)
        return h.hexdigest()

    def ya_publicado(self, orden: str = "", archivo: str | Path | None = None, titulo: str = "") -> dict:
        """¿Ya está publicado y dónde? {"publicado": bool, "donde": [{plataforma, url, quien, fecha}]}.
        Si el cerebro no responde, contesta publicado=False (la herramienta decide como siempre)."""
        from urllib.parse import urlencode
        huella = self.huella(archivo) if archivo and Path(archivo).exists() else ""
        try:
            status, resp = self._pedir("GET", "/v1/herramientas/yo/publicado?" + urlencode(
                {"orden": orden, "huella": huella, "titulo": titulo}))
        except OSError:
            return {"publicado": False, "donde": [], "sin_cerebro": True}
        return resp if status == 200 else {"publicado": False, "donde": []}

    def publicado(self, plataforma: str, url: str, marca: str, titulo: str = "", cuenta: str = "", orden: str = "",
                  archivo: str | Path | None = None, porque: str = "", **mas) -> str:
        """Avisa que publicaste: dónde, qué y por qué (así el cerebro no lo publica otra vez)."""
        datos = {"plataforma": plataforma, "url": url, "titulo": titulo, "cuenta": cuenta, "orden": orden, "porque": porque, **mas}
        if archivo and Path(archivo).exists():
            datos["huella"] = self.huella(archivo)
        return self.evento("publicacion.hecha", {k: v for k, v in datos.items() if v not in ("", None)}, marca=marca)

    # --- Buzón de alertas y menú de APIs (0.8) ------------------------------------------
    def alertas(self, solo_nuevas: bool = False) -> list[dict]:
        """Lo que el cerebro le avisa a esta herramienta (actualizaciones, errores, lo que dijo el dueño)."""
        if self.conectado and time.time() - self._revisado_alertas > 60:
            try:
                status, resp = self._pedir("GET", "/v1/herramientas/yo/alertas")
                if status == 200:
                    self._alertas = resp.get("alertas") or []
                    self._revisado_alertas = time.time()
            except OSError:
                pass
        return [a for a in self._alertas if not (solo_nuevas and a.get("leida"))]

    def marcar_leidas(self, claves: list[str] | None = None) -> None:
        try:
            self._pedir("POST", "/v1/herramientas/yo/alertas/leidas", {"claves": claves})
            self._revisado_alertas = 0.0
        except OSError:
            pass

    def apis(self) -> dict:
        try:
            status, resp = self._pedir("GET", "/v1/herramientas/yo/apis")
            return resp if status == 200 else {}
        except OSError:
            return {}

    # --- Se actualiza solo (0.8) ---------------------------------------------------------
    def actualizar_conector(self, forzar: bool = False) -> dict:
        """Baja el conector nuevo de SU cerebro. Revisa que sea Python válido y más nuevo, guarda copia del
        viejo en hyakiaera/estado/ y lo reemplaza; se usa al reiniciar la herramienta."""
        if not (self.autoactualizar or forzar) or not self.conectado:
            return {"resumen": "Actualización automática apagada" if self.conectado else "Sin conexión con el cerebro"}
        self._revisado_conector = time.time()
        status, resp = self._pedir("GET", "/v1/herramientas/yo/conector")
        if status != 200:
            return {"resumen": f"El cerebro no dio el conector ({status})"}
        nuevo, codigo = str(resp.get("version") or "0"), str(resp.get("codigo") or "")
        version = lambda v: tuple(int(x) for x in v.split(".") if x.isdigit())  # noqa: E731
        if version(nuevo) <= version(VERSION):
            return {"resumen": f"El conector ya está al día ({VERSION})"}
        import hashlib
        if resp.get("sha256") and hashlib.sha256(codigo.encode()).hexdigest() != resp["sha256"]:
            raise RuntimeError("El conector llegó incompleto; no lo cambié")
        compile(codigo, "hyakiaera_conector.py", "exec")  # si no es Python válido, no se toca nada
        if f'VERSION = "{nuevo}"' not in codigo:
            raise RuntimeError("El conector nuevo no dice su versión; no lo cambié")
        actual = Path(__file__)
        self.estado.mkdir(parents=True, exist_ok=True)
        copia = self.estado / f"hyakiaera_conector-{VERSION}.py.bak"
        copia.write_text(actual.read_text(encoding="utf-8"), encoding="utf-8")
        temporal = actual.with_suffix(".nuevo")
        temporal.write_text(codigo, encoding="utf-8")
        os.replace(temporal, actual)
        log.info("HYAKIAERA: conector actualizado de %s a %s (copia del viejo en %s); se usa al reiniciar", VERSION, nuevo, copia)
        self.evento("conector.actualizado", {"de": VERSION, "a": nuevo})
        return {"resumen": f"Conector actualizado de {VERSION} a {nuevo}; se usa al reiniciar la herramienta",
                "copia": str(copia)}

    def _responder(self, oid: str, estado: str, resultado: dict | None = None, motivo: str = "") -> None:
        cuerpo = {"id": oid, "estado": estado, "resultado": resultado or {}, "motivo": motivo}
        if oid in self._del_buzon:
            self._responder_al_buzon(oid, cuerpo)
            return
        try:
            self._pedir("POST", f"/v1/ordenes/{oid}/respuesta", {"estado": estado, "resultado": resultado or {}, "motivo": motivo})
        except (urllib.error.URLError, OSError) as e:
            if self.buzon:
                self._responder_al_buzon(oid, cuerpo)
                return
            log.warning("HYAKIAERA: no pude responder la orden %s (%s)", oid, e)

    def pedir(self, accion: str, datos: dict | None = None, instrucciones: str = "") -> str | None:
        """Pide una función a otra herramienta por medio del cerebro. Devuelve el id de la orden."""
        if not self.conectado:
            return None
        status, resp = self._pedir("POST", "/v1/trabajos", {"accion": accion, "datos": datos or {}, "instrucciones": instrucciones})
        if status != 200:
            log.warning("HYAKIAERA: no se pudo pedir %s: %s", accion, resp)
            return None
        return resp["orden"]

    # --- Solo para un asistente (ficha con "rol": "asistente") (0.10) ------------------------
    def _asistente(self, metodo: str, ruta: str, cuerpo=None):
        if not self.conectado:
            return None
        status, resp = self._pedir(metodo, ruta, cuerpo)
        if status != 200:
            log.warning("HYAKIAERA: %s %s → %s %s", metodo, ruta, status, resp)
            return {"error": resp, "status": status}
        return resp

    def mapa(self) -> dict | None:
        """Todo lo que el cerebro sabe: herramientas, funciones, órdenes, rutas, problemas, permisos y reglas."""
        return self._asistente("GET", "/v1/asistente/mapa")

    def ver_orden(self, orden_id: str) -> dict | None:
        return self._asistente("GET", f"/v1/asistente/orden/{orden_id}")

    def informar(self, tipo: str, titulo: str, detalle: str = "", herramienta: str = "", pasos=None,
                 evidencia=None, prioridad: str = "media", rutina: dict | None = None) -> dict | None:
        """Manda una sugerencia o informe al cerebro (el dueño la aprueba o rechaza en el panel)."""
        return self._asistente("POST", "/v1/asistente/informe", {
            "tipo": tipo, "titulo": titulo, "detalle": detalle, "herramienta": herramienta, "pasos": pasos or [],
            "evidencia": evidencia or [], "prioridad": prioridad, "rutina": rutina})

    def probar(self, herramienta: str, accion: str, instrucciones: str = "", datos: dict | None = None) -> str | None:
        """Orden de PRUEBA (práctica: no se publica, sin dinero real, sin borrar). Devuelve el id de la orden."""
        r = self._asistente("POST", "/v1/asistente/tarea", {"herramienta": herramienta, "accion": accion,
                                                             "instrucciones": instrucciones, "datos": datos or {}, "prueba": True})
        return (r or {}).get("orden")

    def rutina(self, herramienta: str, accion: str, instrucciones: str = "", datos: dict | None = None) -> str | None:
        """Tarea de rutina: solo si el dueño la autorizó. Devuelve el id de la orden o None (el motivo va al registro)."""
        r = self._asistente("POST", "/v1/asistente/tarea", {"herramienta": herramienta, "accion": accion,
                                                             "instrucciones": instrucciones, "datos": datos or {}, "prueba": False})
        return (r or {}).get("orden")

    def esperar(self, orden_id: str | None, minutos: float = 10) -> dict | None:
        """Espera el resultado de un pedido. Devuelve la orden terminada/fallida o None."""
        limite = time.time() + minutos * 60
        while orden_id and time.time() < limite:
            status, orden = self._pedir("GET", f"/v1/ordenes/{orden_id}")
            if status == 200 and orden["estado"] in ("terminada", "fallida", "cancelada"):
                return orden
            time.sleep(5)
        return None

    def evento(self, tipo: str, datos: dict | None = None, marca: str | None = None) -> str:
        """Guarda el evento en la bandeja de salida y trata de enviarlo. Nunca falla."""
        ev = {"id": nuevo_id(), "tipo": tipo, "origen": self.ficha()["id"],
              "fecha": datetime.now(timezone.utc).isoformat(), "datos": datos or {}}
        if marca:
            ev["marca"] = marca
        if self.instancia:
            ev["instancia"] = self.instancia
        if self.activo:
            with self._lock:
                with open(self._bandeja(), "a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            self.vaciar_bandeja()
        return ev["id"]

    def _bandeja(self) -> Path:
        self.estado.mkdir(parents=True, exist_ok=True)
        return self.estado / "bandeja.jsonl"

    def vaciar_bandeja(self) -> int:
        """Envía lo pendiente. Lo que el cerebro rechaza por error de datos se aparta en
        rechazados.jsonl para revisarlo; lo que no pudo llegar se queda para después."""
        if not self.conectado and not self.buzon:
            return 0
        with self._lock:
            archivo = self._bandeja()
            if not archivo.exists():
                return 0
            pendientes = [json.loads(l) for l in archivo.read_text(encoding="utf-8").splitlines() if l.strip()]
            quedan, enviados = [], 0
            for ev in pendientes:
                try:
                    if not self.conectado:
                        raise OSError("sin conexión directa")
                    status, resp = self._pedir("POST", "/v1/eventos", ev)
                except (urllib.error.URLError, OSError):
                    if self.buzon and self._al_buzon(f"buzon/eventos/{ev['id']}.json", ev, f"evento {ev['tipo']}"):
                        enviados += 1
                    else:
                        quedan.append(ev)
                    continue
                if status == 200:
                    enviados += 1
                elif status in (403, 422):
                    with open(self.estado / "rechazados.jsonl", "a", encoding="utf-8") as f:
                        f.write(json.dumps({"evento": ev, "motivo": resp}, ensure_ascii=False) + "\n")
                    log.error("HYAKIAERA: evento rechazado: %s", resp)
                else:
                    quedan.append(ev)
            archivo.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in quedan), encoding="utf-8")
            return enviados

    # --- Buzón en GitHub ------------------------------------------------------------------
    def _github(self, metodo: str, ruta: str, cuerpo=None):
        req = urllib.request.Request(f"https://api.github.com/repos/{self.repo_github}/contents/{ruta}"
                                     + ("?ref=hyakiaera-buzon" if metodo == "GET" else ""),
                                     data=json.dumps(cuerpo).encode() if cuerpo is not None else None, method=metodo)
        req.add_header("Authorization", "Bearer " + self._token_github)
        req.add_header("Accept", "application/vnd.github+json")
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            return err.code, {}

    def _al_buzon(self, ruta: str, datos: dict, mensaje: str) -> bool:
        status, actual = self._github("GET", ruta)
        cuerpo = {"message": f"{self.ficha()['id']}: {mensaje}", "branch": "hyakiaera-buzon",
                  "content": base64.b64encode(json.dumps(datos, ensure_ascii=False).encode()).decode()}
        if status == 200 and isinstance(actual, dict) and actual.get("sha"):
            cuerpo["sha"] = actual["sha"]
        try:
            status, _ = self._github("PUT", ruta, cuerpo)
        except OSError:
            return False
        if status not in (200, 201):
            log.warning("HYAKIAERA: el buzón de GitHub respondió %s (¿el workflow tiene permissions: contents: write?)", status)
        return status in (200, 201)

    def _ordenes_del_buzon(self) -> list[dict]:
        try:
            status, archivos = self._github("GET", "buzon/ordenes")
        except OSError:
            return []
        if status != 200 or not isinstance(archivos, list):
            return []
        ordenes = []
        for a in archivos:
            oid = a["name"].removesuffix(".json")
            if oid in self._del_buzon:
                continue
            status, d = self._github("GET", a["path"])
            if status == 200:
                orden = json.loads(base64.b64decode(d["content"]))
                self._del_buzon.add(orden["id"])
                ordenes.append(orden)
        return ordenes

    def _responder_al_buzon(self, oid: str, cuerpo: dict) -> None:
        self._al_buzon(f"buzon/respuestas/{oid}-{cuerpo['estado']}.json", cuerpo, f"orden {oid} {cuerpo['estado']}")
        if cuerpo["estado"] in ("terminada", "fallida"):  # para que la próxima corrida no la repita
            status, d = self._github("GET", f"buzon/ordenes/{oid}.json")
            if status == 200:
                self._github("DELETE", f"buzon/ordenes/{oid}.json",
                             {"message": f"orden {oid} hecha", "sha": d["sha"], "branch": "hyakiaera-buzon"})

    def _pulso_al_buzon(self, estado: str, detalle: str) -> bool:
        if time.time() - self._pulso_buzon < 600:  # cada 10 minutos basta (cada uno es un commit)
            return True
        ok = self._al_buzon("buzon/pulso.json", {"estado": estado, "detalle": detalle, "conector": VERSION,
                                                 "fecha": datetime.now(timezone.utc).isoformat(), **self._actividad},
                            "pulso")
        if ok:
            self._pulso_buzon = time.time()
        return ok

    # --- Segundo plano -----------------------------------------------------------------
    def iniciar(self) -> None:
        """Arranca en segundo plano. Si HYAKIAERA_URL está vacía, no hace nada."""
        if not self.activo:
            log.info("HYAKIAERA: sin HYAKIAERA_URL, la herramienta trabaja sola")
            return
        threading.Thread(target=self._trabajar, name="hyakiaera", daemon=True).start()

    def detener(self) -> None:
        self._detener.set()

    def _trabajar(self) -> None:
        fallos = 0
        while not self._detener.is_set():
            try:
                if self.conectado or self.conectar() or self.buzon:
                    if self.pulso():
                        self.vaciar_bandeja()
                        self.revisar_ordenes()
                        if self.conectado:
                            self.alertas()
                            if time.time() - self._revisado_conector > 6 * 3600:
                                try:
                                    self.actualizar_conector()
                                except Exception as err:  # nunca detiene a la herramienta
                                    log.warning("HYAKIAERA: no pude actualizar el conector: %s", err)
                fallos = 0
            except (urllib.error.URLError, OSError, ValueError) as e:
                fallos += 1
                log.info("HYAKIAERA: el cerebro no responde (%s); la herramienta sigue sola", type(e).__name__)
            espera = self.cada_s if fallos == 0 else _ESPERAS[min(fallos, len(_ESPERAS)) - 1]
            self._detener.wait(espera)
