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

    # El punto de conexión para la pantalla de la herramienta (verde = conectada)
    e = cerebro.estado_conexion()   # {"color": "verde", "texto": "Conectada al cerebro HYAKIAERA", ...}

    # Pedir una función a otra herramienta, sin saber cuál la hace
    pedido = cerebro.pedir("voz.generar", {"texto": "Hola"}, instrucciones="Voz de niña, alegre")
    resultado = cerebro.esperar(pedido, minutos=10)   # None si aún no termina

Variables de entorno:
    HYAKIAERA_URL           dirección del cerebro, por ejemplo http://127.0.0.1:8790
    HYAKIAERA_INVITACION    código de invitación (solo la primera vez)
    HYAKIAERA_CLAVE         clave de la herramienta (opcional: el conector la recibe solo)
    HYAKIAERA_INSTANCIA     nombre de esta computadora, solo si la herramienta está en varias
    HYAKIAERA_CLAVE_API     clave de la API de TU herramienta, para que el cerebro la pueda usar
    HYAKIAERA_FICHA         ruta de la ficha (por defecto hyakiaera/ficha.json)
    HYAKIAERA_ESTADO        carpeta donde guarda clave y pendientes (por defecto hyakiaera/estado)
                            ¡Pon esa carpeta en .gitignore!
"""
import json
import logging
import os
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
VERSION = "0.3"


def nuevo_id() -> str:
    """Id único ordenado por tiempo (ULID)."""
    n = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    return "".join(_CROCKFORD[(n >> (5 * i)) & 31] for i in range(25, -1, -1))


class Conector:
    def __init__(self, url=None, invitacion=None, clave=None, instancia=None, clave_api=None,
                 ficha=None, estado=None, cada_s=60):
        e = os.environ.get
        self.url = (url or e("HYAKIAERA_URL", "")).rstrip("/")
        self.invitacion = invitacion or e("HYAKIAERA_INVITACION", "")
        self.instancia = instancia if instancia is not None else e("HYAKIAERA_INSTANCIA", "")
        self.clave_api = clave_api or e("HYAKIAERA_CLAVE_API", "")
        self.ruta_ficha = Path(ficha or e("HYAKIAERA_FICHA", "hyakiaera/ficha.json"))
        self.estado = Path(estado or e("HYAKIAERA_ESTADO", "hyakiaera/estado"))
        self.cada_s = cada_s
        self._clave = clave or e("HYAKIAERA_CLAVE", "") or self._leer("clave.txt")
        self._lock = threading.Lock()
        self._registrada = False
        self._visto = 0.0  # última vez que el cerebro respondió bien
        self._detener = threading.Event()
        self._manejadores = {}
        self._actividad = {"actividad": "descansando", "haciendo": "", "necesita": []}

    # --- Utilidades --------------------------------------------------------------------
    @property
    def activo(self) -> bool:
        return bool(self.url)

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
        datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
        req = urllib.request.Request(self.url + ruta, data=datos, method=metodo)
        req.add_header("Content-Type", "application/json")
        if self._clave:
            req.add_header("Authorization", "Bearer " + self._clave)
        if self.instancia:
            req.add_header("X-Hyakiaera-Instancia", self.instancia)
        for k, v in (cabeceras or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as err:
            try:
                return err.code, json.loads(err.read() or b"{}")
            except ValueError:
                return err.code, {}

    # --- Conexión ----------------------------------------------------------------------
    def conectar(self) -> bool:
        """Un paso de la conexión. Devuelve True cuando ya está registrada."""
        if not self.activo:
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
        return False

    # --- Pulso, actividad y necesidades ------------------------------------------------
    def actividad(self, que: str, haciendo: str = "") -> None:
        """que: trabajando, descansando o esperando. Se manda en el siguiente pulso."""
        self._actividad.update(actividad=que, haciendo=haciendo)

    def necesito(self, *cosas: str) -> None:
        """Lo que la herramienta necesita del dueño o de otras (vacío = nada)."""
        self._actividad["necesita"] = list(cosas)

    def pulso(self, estado: str = "ok", detalle: str = "") -> bool:
        if not self.conectado:
            return False
        ficha_id = self.ficha()["id"]
        status, _ = self._pedir("POST", f"/v1/herramientas/{ficha_id}/pulso",
                                   {"estado": estado, "detalle": detalle, "instancia": self.instancia,
                                    "conector": VERSION, **self._actividad})
        if status == 404:
            self._registrada = False
        if status == 200:
            self._visto = time.time()
        return status == 200

    def estado_conexion(self) -> dict:
        """Para mostrar en la pantalla de la herramienta un punto de color con su texto."""
        if not self.activo:
            return {"estado": "sin_cerebro", "color": "gris", "texto": "Sin cerebro HYAKIAERA (trabaja sola)"}
        if self.conectado and time.time() - self._visto < 3 * self.cada_s:
            return {"estado": "conectada", "color": "verde", "texto": "Conectada al cerebro HYAKIAERA"}
        if self.conectado:
            return {"estado": "sin_respuesta", "color": "rojo", "texto": "El cerebro no responde (la herramienta sigue trabajando)"}
        if self._leer("solicitud.json"):
            return {"estado": "esperando", "color": "amarillo", "texto": "Esperando que el dueño apruebe la conexión en el panel"}
        return {"estado": "conectando", "color": "gris", "texto": "Conectando con el cerebro HYAKIAERA…"}

    # --- Órdenes ------------------------------------------------------------------------
    def al_recibir(self, accion: str):
        """Decorador: la función que atiende las órdenes de esa acción ("*" = cualquiera)."""
        def registrar(funcion):
            self._manejadores[accion] = funcion
            return funcion
        return registrar

    def revisar_ordenes(self) -> int:
        """Pide al cerebro las órdenes pendientes y las atiende en segundo plano."""
        if not self.conectado:
            return 0
        status, ordenes = self._pedir("GET", "/v1/ordenes/mias")
        if status != 200:
            return 0
        for orden in ordenes:
            threading.Thread(target=self._atender, args=(orden,), name=f"orden-{orden['id']}", daemon=True).start()
        return len(ordenes)

    def _atender(self, orden: dict) -> None:
        manejador = self._manejadores.get(orden["accion"]) or self._manejadores.get("*")
        if manejador is None:
            self._responder(orden["id"], "fallida", motivo=f"Esta herramienta todavía no sabe hacer «{orden['accion']}» por orden del cerebro")
            return
        self._responder(orden["id"], "aceptada")
        try:
            resultado = manejador(orden) or {}
            self._responder(orden["id"], "terminada", resultado=resultado)
        except Exception as e:  # la orden falla, la herramienta no
            log.exception("HYAKIAERA: la orden %s falló", orden["id"])
            self._responder(orden["id"], "fallida", motivo=f"{type(e).__name__}: {e}"[:2000])

    def _responder(self, oid: str, estado: str, resultado: dict | None = None, motivo: str = "") -> None:
        try:
            self._pedir("POST", f"/v1/ordenes/{oid}/respuesta", {"estado": estado, "resultado": resultado or {}, "motivo": motivo})
        except (urllib.error.URLError, OSError) as e:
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
        if not self.conectado:
            return 0
        with self._lock:
            archivo = self._bandeja()
            if not archivo.exists():
                return 0
            pendientes = [json.loads(l) for l in archivo.read_text(encoding="utf-8").splitlines() if l.strip()]
            quedan, enviados = [], 0
            for ev in pendientes:
                try:
                    status, resp = self._pedir("POST", "/v1/eventos", ev)
                except (urllib.error.URLError, OSError):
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
                if self.conectado or self.conectar():
                    if self.pulso():
                        self.vaciar_bandeja()
                        self.revisar_ordenes()
                fallos = 0
            except (urllib.error.URLError, OSError, ValueError) as e:
                fallos += 1
                log.info("HYAKIAERA: el cerebro no responde (%s); la herramienta sigue sola", type(e).__name__)
            espera = self.cada_s if fallos == 0 else _ESPERAS[min(fallos, len(_ESPERAS)) - 1]
            self._detener.wait(espera)
