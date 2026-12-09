"""Conexión con el cerebro central HYAKIAERA (para monitorear todo desde su panel).

No cambia cómo se hacen ni se publican los videos: solo AVISA al cerebro lo que pasa
(videos creados, publicaciones, errores, vistas) y atiende unas pocas órdenes seguras.
Si no hay cerebro configurado, o no responde, la fábrica trabaja exactamente igual.

Casillas (FABRICA.md, sección 24):
  HYAKIAERA_URL            dirección del cerebro (principal)
  HYAKIAERA_URL_RESPALDO   dirección de respaldo, si la principal no responde
  HYAKIAERA_INVITACION     código de invitación (secreto)
  HYAKIAERA_CIFRADO        en GitHub: una contraseña tuya para guardar la clave del cerebro
                           cifrada entre corridas (el repositorio es público)
  HYAKIAERA_CLAVE          opcional: la clave de la herramienta, si el cerebro te la da
  HYAKIAERA_INSTANCIA      nombre de esta copia (en GitHub: "github"; en tu PC: "PC-CASA", etc.)

En cada corrida deja estado/conexiones.md con un punto de color por conexión
(cerebro, tu API, YouTube 2, Upload-Post, Drive, YouTube API).
"""
import atexit
import base64
import json
import logging
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger

from fabrica.config import RAIZ, secreto

FICHA = RAIZ / "hyakiaera" / "ficha.json"
ESTADO_DIR = RAIZ / "hyakiaera" / "estado"          # clave y pendientes (en .gitignore)
GUARDADO = RAIZ / "estado" / "cerebro_clave.enc"   # en GitHub: lo mismo, pero cifrado
CONEXIONES = RAIZ / "estado" / "conexiones.md"
CONEXIONES_JSON = RAIZ / "estado" / "conexiones.json"
MAX_ERRORES = 20

PUNTOS = {"verde": "🟢", "amarillo": "🟡", "rojo": "🔴", "gris": "⚪"}

_cerebro = None
_conexiones: dict[str, dict] = {}
_errores: list[str] = []
_enviando = threading.local()


# --- Configuración -------------------------------------------------------------------------
def en_github() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def configurado() -> bool:
    return bool(secreto("HYAKIAERA_URL") or secreto("HYAKIAERA_URL_RESPALDO") or buzon())


def buzon() -> bool:
    """Buzón en GitHub (rama hyakiaera-buzon): lo activa el cerebro con el secreto HYAKIAERA_BUZON=1."""
    return os.environ.get("HYAKIAERA_BUZON", "").strip() == "1"


def _responde(url: str) -> bool:
    try:
        urllib.request.urlopen(url.rstrip("/") + "/", timeout=6)
        return True
    except urllib.error.HTTPError:
        return True  # contestó (aunque sea "no encontrado"): está vivo
    except Exception:
        return False


def elegir_url() -> str:
    """La principal si responde; si no, la de respaldo; si ninguna, la principal (reintenta sola)."""
    opciones = [u for u in (secreto("HYAKIAERA_URL"), secreto("HYAKIAERA_URL_RESPALDO")) if u]
    for url in opciones:
        if _responde(url):
            return url
    return opciones[0] if opciones else ""


def _fernet():
    contrasena = secreto("HYAKIAERA_CIFRADO")
    if not contrasena:
        return None
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=b"fabrica-videos-hyakiaera", iterations=200_000)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(contrasena.encode())))


def restaurar_guardado() -> None:
    """En GitHub cada corrida empieza de cero: se recupera la clave (cifrada) de la corrida anterior."""
    f = _fernet()
    if not f or not GUARDADO.exists():
        return
    try:
        datos = json.loads(f.decrypt(GUARDADO.read_bytes()))
    except Exception:
        logger.warning("HYAKIAERA: no pude abrir la clave guardada (¿cambiaste HYAKIAERA_CIFRADO?)")
        return
    ESTADO_DIR.mkdir(parents=True, exist_ok=True)
    for nombre, texto in datos.items():
        if nombre in ("clave.txt", "solicitud.json") and texto:
            (ESTADO_DIR / nombre).write_text(texto, encoding="utf-8")


def guardar_cifrado() -> None:
    f = _fernet()
    if not f:
        return
    datos = {}
    for nombre in ("clave.txt", "solicitud.json"):
        archivo = ESTADO_DIR / nombre
        if archivo.exists() and archivo.read_text(encoding="utf-8").strip():
            datos[nombre] = archivo.read_text(encoding="utf-8").strip()
    if datos:
        GUARDADO.parent.mkdir(parents=True, exist_ok=True)
        GUARDADO.write_bytes(f.encrypt(json.dumps(datos).encode()))


class _AlRegistro(logging.Handler):
    """Lo que escribe el conector (logging) sale en el registro de la fábrica (loguru)."""
    def emit(self, record):
        nivel = {"WARNING": "WARNING", "ERROR": "ERROR", "CRITICAL": "ERROR"}.get(record.levelname, "INFO")
        logger.log(nivel, record.getMessage())


# --- Arranque ------------------------------------------------------------------------------
def iniciar():
    """Al empezar cada corrida. Nunca detiene la fábrica."""
    global _cerebro
    atexit.register(terminar)
    try:
        revisar_conexiones()
        if not configurado():
            _punto("cerebro", "gris", "Sin cerebro HYAKIAERA (la fábrica trabaja sola)")
            return None
        if en_github() and not (secreto("HYAKIAERA_CLAVE") or secreto("HYAKIAERA_CIFRADO")):
            # Sin dónde guardar la clave, cada corrida pediría conexión de nuevo y llenaría tu panel.
            logger.warning("HYAKIAERA: falta el secreto HYAKIAERA_CIFRADO en GitHub (una contraseña tuya); "
                           "sin él no me conecto para no llenar tu panel de solicitudes")
            _punto("cerebro", "rojo", "Falta el secreto HYAKIAERA_CIFRADO en GitHub")
            return None
        restaurar_guardado()
        log = logging.getLogger("hyakiaera")
        if not log.handlers:
            log.addHandler(_AlRegistro())
            log.setLevel(logging.INFO)
            log.propagate = False
        from hyakiaera.hyakiaera_conector import Conector
        # Las direcciones (principal y respaldo) las lee y prueba el conector solo.
        _cerebro = Conector(ficha=str(FICHA), estado=str(ESTADO_DIR),
                            instancia=os.environ.get("HYAKIAERA_INSTANCIA", "") or ("github" if en_github() else ""))
        _atender_ordenes(_cerebro)
        logger.add(_avisar_error, level="ERROR", format="{message}")
        if en_github():
            # Cada corrida es una máquina nueva: sin hilo de fondo (sección 5d). Si el cerebro está
            # apagado, las órdenes, eventos y el pulso van por el buzón de GitHub.
            _cerebro.actividad("trabajando", "Corrida de la fábrica")
            try:
                _cerebro.conectar()
                _cerebro.pulso()
                if not os.environ.get("HYAKIAERA_SIN_ORDENES"):  # un video pedido por el cerebro no vuelve a leer órdenes
                    _cerebro.revisar_ordenes(esperar=True)
            except OSError as e:
                logger.info(f"HYAKIAERA: el cerebro no responde ({e}); la fábrica sigue sola")
            logger.info("HYAKIAERA: " + _cerebro.estado_conexion()["texto"]
                        + (" · buzón de GitHub activo" if _cerebro.buzon else ""))
        else:
            _cerebro.iniciar()
            logger.info("HYAKIAERA: conectando con el cerebro")
        return _cerebro
    except Exception as e:
        logger.warning(f"HYAKIAERA: no se pudo iniciar la conexión ({e}); la fábrica sigue sola")
        _cerebro = None
        return None


def terminar() -> None:
    """Al acabar: manda lo pendiente, dice que descansa, guarda la clave cifrada y el estado."""
    try:
        if _cerebro is not None:
            _cerebro.actividad("descansando")
            if _cerebro.conectado or _cerebro.buzon:
                try:
                    _cerebro._pulso_buzon = 0.0  # el pulso final siempre se deja
                    _cerebro.pulso()
                except OSError:
                    pass
                try:
                    _cerebro.vaciar_bandeja()
                except OSError:
                    pass
            _cerebro.detener()
            guardar_cifrado()
            e = _cerebro.estado_conexion()
            if not _cerebro.conectado and not _cerebro._visto and e["color"] == "gris" and not _cerebro.buzon:
                local = any(x in _cerebro.url for x in ("localhost", "127.0.0.1"))
                e = {"color": "rojo", "texto": "El cerebro no responde" + (
                    ": su dirección es localhost (tu PC) y GitHub no puede llegar ahí" if local and en_github() else "")}
            if _cerebro.buzon and not _cerebro.conectado and _cerebro._pulso_buzon:
                e = {"color": "verde", "texto": "Conectada al cerebro por el buzón de GitHub (el cerebro lo revisa cada 2 minutos)"}
            _punto("cerebro", e["color"], e["texto"])
    except Exception as e:
        logger.warning(f"HYAKIAERA: no se pudo cerrar bien la conexión ({e})")
    escribir_conexiones()


def estado_conexion() -> dict:
    if _cerebro is not None:
        return _cerebro.estado_conexion()
    return {"estado": "sin_cerebro", "color": "gris", "texto": "Sin cerebro HYAKIAERA (la fábrica trabaja sola)"}


# --- Avisos al cerebro ---------------------------------------------------------------------
def marca_de(datos: dict) -> str:
    if datos.get("tipo_video") == "anuncio" or datos.get("formato") == "anuncio":
        return "muebleria"
    return "desvergue"


def evento(tipo: str, datos: dict | None = None, marca: str | None = None) -> None:
    if _cerebro is None:
        return
    try:
        _enviando.activo = True
        _cerebro.evento(tipo, datos or {}, marca)
    except Exception as e:
        logger.debug(f"HYAKIAERA: evento {tipo} no enviado ({e})")
    finally:
        _enviando.activo = False


def actividad(que: str, haciendo: str = "") -> None:
    if _cerebro is not None:
        _cerebro.actividad(que, haciendo[:200])


def necesito(*cosas: str) -> None:
    if _cerebro is not None:
        _cerebro.necesito(*cosas)


def _avisar_error(mensaje) -> None:
    texto = str(mensaje).strip()
    if getattr(_enviando, "activo", False) or texto.startswith("HYAKIAERA") or texto in _errores:
        return
    _errores.append(texto)
    if len(_errores) <= MAX_ERRORES:
        evento("error.ocurrido", {"mensaje": texto[:1500], "que_hacia": "corrida de la fábrica"})


def video_hecho(datos: dict, tema: dict, archivo: Path, ruta_drive: str | None) -> None:
    """Después de armar un video (y subirlo a Drive, si toca)."""
    marca = "muebleria" if tema.get("formato") == "anuncio" else "desvergue"
    tipo = "video.creado"
    evento(tipo, {"titulo": datos.get("titulo", ""), "archivo": Path(archivo).name,
                  "duracion_s": datos.get("duracion_s"), "nota_calidad": datos.get("nota"),
                  "categoria": tema.get("categoria", ""), "estilo": tema.get("estilo", "")}, marca)
    if ruta_drive:
        evento("archivo.subido", {"ruta": ruta_drive, "enlace": "", "tipo": "video", "marca": marca})


def copiar_resultado(cfg: dict, video: Path, marca: str) -> None:
    """Copia del video final en Mi unidad/HYAKIAERA CEREBRO/fabrica-videos/<marca>/ (solo con cerebro)."""
    if not configurado() or not shutil.which("rclone") or not Path(video).exists():
        return
    remoto = cfg.get("drive", {}).get("remoto", "drive")
    destino = f"{remoto}:HYAKIAERA CEREBRO/fabrica-videos/{marca}/{Path(video).name}"
    try:
        subprocess.run(["rclone", "copyto", str(video), destino], check=True, capture_output=True, timeout=900)
    except Exception as e:
        logger.warning(f"HYAKIAERA: no se pudo copiar el video a la carpeta del cerebro ({e})")


REDES = {"YouTube 2º canal": ("youtube", "notengorespuestas"), "YouTube": ("youtube", None),
         "Facebook": ("facebook", None), "Instagram": ("instagram", None)}


def publicaciones(datos: dict, lineas: list[str]) -> None:
    """Lee el reporte de publicación (las líneas ✅/❌ de la ficha) y avisa al cerebro, red por red."""
    marca_base = marca_de(datos)
    for linea in lineas or []:
        ok = linea.startswith("✅")
        cuerpo = linea[1:].strip()
        nombre, _, detalle = cuerpo.partition(": ")
        if not detalle:
            continue
        plataforma, marca = next(((p, m) for k, (p, m) in REDES.items() if nombre.startswith(k)),
                                 (nombre.split(" (")[0].lower(), None))
        marca = marca or marca_base
        if "Upload-Post" in nombre:
            plataforma = "x_threads"
        _punto(f"pub_{plataforma}_{marca}", "verde" if ok else "rojo",
               f"{nombre} ({marca}): {'publicó bien' if ok else detalle[:150]}")
        if ok:
            evento("publicacion.hecha", {"plataforma": plataforma, "cuenta": nombre,
                                         "url": detalle if detalle.startswith("http") else "",
                                         "titulo": datos.get("titulo", ""), "formato": datos.get("tipo_video", "vertical"),
                                         "nota_calidad": datos.get("nota")}, marca)
        else:
            evento("publicacion.fallida", {"plataforma": plataforma, "cuenta": nombre, "motivo": detalle[:500]}, marca)


def metricas(videos: list[dict], marca: str, dias: int = 30) -> None:  # marca: desvergue o notengorespuestas
    """Vistas de los videos de YouTube de los últimos días (una vez al día, con las estadísticas)."""
    if _cerebro is None:
        return
    desde = (datetime.now(timezone.utc) - timedelta(days=dias)).date().isoformat()
    for v in videos:
        if v.get("fecha", "") >= desde:
            evento("resultado.metricas", {"url": f"https://www.youtube.com/watch?v={v.get('id', '')}",
                                          "titulo": v.get("titulo", ""), "vistas": v.get("vistas", 0),
                                          "likes": v.get("likes", 0), "comentarios": v.get("comentarios", 0),
                                          "plataforma": "youtube"}, marca)


# --- Órdenes del cerebro -------------------------------------------------------------------
# --- Hacer videos por orden del cerebro, como si los pidiera el dueño -----------------------
_UNO_A_LA_VEZ = threading.Lock()
VOCES = {"hombre", "mujer"}


def _salidas_como_dueno(tipo: str, datos: dict) -> str:
    """Las mismas reglas de tu variable PUBLICAR que cuando tú pides un video con «Run workflow»."""
    pub = os.environ.get("VAR_PUBLICAR", os.environ.get("PUBLICAR", "")).lower().replace(" ", "")
    lista = set(pub.split(","))
    if tipo == "anuncio":
        publica = pub == "si" or "anuncios" in lista
    elif tipo == "horizontal":
        publica = pub == "si" or "horizontal" in lista or "manual" in lista
    else:
        publica = pub == "si" or "manual" in lista
    if datos.get("publicar") is False or str(datos.get("publicar", "")).lower() in ("no", "false"):
        publica = False
    return "descargar,drive" + (",publicar" if publica else "")


def argumentos_como_dueno(tipo: str, datos: dict) -> list[str]:
    e = os.environ.get
    args = ["--salidas", _salidas_como_dueno(tipo, datos), "--cantidad", "1",
            "--duracion", str(datos.get("duracion") or e("IN_DURACION") or "1"),
            "--avatar", str(datos.get("avatar") or e("IN_AVATAR") or "no")]
    voz = str(datos.get("voz") or e("IN_VOZ") or "hombre").lower()
    args += ["--voz", voz if voz in VOCES else "hombre", "--clonar-voz", "no"]
    logo = e("IN_LOGO", "")
    if logo.startswith("http"):
        args += ["--logo-link", logo]
    elif logo:
        args += ["--texto-marca", logo]
    if e("IN_POSICION_LOGO"):
        args += ["--posicion-logo", e("IN_POSICION_LOGO")]
    if tipo == "anuncio":
        return args + ["--anuncio"]
    args += ["--estilo", str(datos.get("estilo") or "auto")]
    if tipo == "horizontal":
        return args + ["--horizontal"]
    tema = str(datos.get("tema") or datos.get("link") or datos.get("texto") or "").strip()
    if tema:
        args += ["--tema", tema[:500]]
    if datos.get("detalles"):
        args += ["--detalles", str(datos["detalles"])[:1000]]
    return args


def hacer_como_dueno(tipo: str, orden: dict) -> dict:
    """Corre la fábrica para esa orden (un video a la vez) y dice qué salió."""
    import sys
    datos = dict(orden.get("datos") or {})
    if orden.get("instrucciones") and not datos.get("tema") and tipo == "vertical":
        datos["tema"] = orden["instrucciones"]
    historial = RAIZ / "estado" / "historial.json"
    antes = len(json.loads(historial.read_text(encoding="utf-8"))) if historial.exists() else 0
    with _UNO_A_LA_VEZ:
        actividad("trabajando", f"Orden del cerebro: {tipo} {datos.get('tema', '')}"[:200])
        r = subprocess.run([sys.executable, "-m", "fabrica", *argumentos_como_dueno(tipo, datos)], cwd=RAIZ,
                           env={**os.environ, "HYAKIAERA_SIN_ORDENES": "1"}, timeout=3 * 3600)
    nuevos = json.loads(historial.read_text(encoding="utf-8"))[antes:] if historial.exists() else []
    if r.returncode != 0 or not nuevos:
        raise RuntimeError(f"la fábrica no terminó el video (código {r.returncode}); revisa el registro de la corrida")
    v = nuevos[-1]
    return {"resumen": f"Video listo: «{v.get('titulo', '')}»"
                       + (" — publicado" if v.get("publicado") else " — guardado en Drive (sin publicar)"),
            "titulo": v.get("titulo", ""), "archivo_drive": v.get("drive", ""),
            "publicado": bool(v.get("publicado")), "nota_calidad": v.get("nota"),
            "problemas": v.get("calidad", [])}


def _atender_ordenes(c) -> None:
    @c.al_recibir("video.crear")
    def video(orden):
        return hacer_como_dueno("vertical", orden)

    @c.al_recibir("video.horizontal")
    def video_largo(orden):
        return hacer_como_dueno("horizontal", orden)

    @c.al_recibir("anuncio.crear")
    def anuncio(orden):
        return hacer_como_dueno("anuncio", orden)

    @c.al_recibir("analisis.canal")
    def analisis(orden):
        canal = str((orden.get("datos") or {}).get("canal", "")).strip()
        partes = []
        for numero, archivo in (("1", "reporte_youtube.txt"), ("2", "reporte_youtube_2.txt")):
            ruta = RAIZ / "estado" / archivo
            if canal in ("", numero) and ruta.exists():
                partes.append(ruta.read_text(encoding="utf-8"))
        semanal = RAIZ / "estado" / "informe_semanal.txt"
        if not canal and semanal.exists():
            partes.append(semanal.read_text(encoding="utf-8"))
        if not partes:
            return {"resumen": "Todavía no hay informe: falta la clave YOUTUBE_API_KEY o aún no corre."}
        return {"resumen": "Informe de tus canales de YouTube", "informe": "\n\n".join(partes)[:20000]}

    @c.al_recibir("diagnostico.reparar")
    def diagnostico(orden):
        malas = [f"{v['texto']}" for v in _conexiones.values() if v["color"] in ("rojo", "amarillo")]
        partes = []
        if malas:
            partes.append("Conexiones con problema: " + " | ".join(malas))
        if _errores:
            partes.append("Últimos errores de esta corrida: " + " | ".join(e[:300] for e in _errores[-5:]))
        if not partes:
            partes.append("No veo errores en esta corrida y todas las conexiones están bien.")
        partes.append("La fábrica no cambia su producción sola: si hace falta arreglar algo, "
                      "pídeselo a Claude en la sesión de la fábrica con este diagnóstico.")
        return {"resumen": " ".join(partes)[:3000]}

    @c.al_recibir("mejora.aplicar")
    def mejora(orden):
        pedido = (orden.get("instrucciones") or "").strip()
        return {"resumen": "Recibida, pero la fábrica no cambia su producción sola. Para aplicarla, "
                           f"pásale esto a Claude en la sesión de la fábrica: «{pedido[:1500]}»"}


# --- Puntos de color: todas las conexiones -------------------------------------------------
def _punto(clave: str, color: str, texto: str) -> None:
    _conexiones[clave] = {"color": color, "texto": texto}


def revisar_conexiones() -> dict:
    """Revisa SIN publicar nada y SIN despertar tu página de Replit."""
    from fabrica import viralfinder, youtube_canal2
    _punto("viralfinder", "verde" if viralfinder.activa() else "rojo",
           "Tu API ViralFinder: clave puesta (se confirma al publicar)" if viralfinder.activa()
           else "Tu API ViralFinder: falta VIRALFINDER_API_KEY")
    if youtube_canal2.activo():
        try:
            youtube_canal2._acceso()
            _punto("youtube_2", "verde", "YouTube 2º canal (@NOTENGORESPUESTAS): permiso OK")
        except Exception as e:
            _punto("youtube_2", "rojo", f"YouTube 2º canal: {e}"[:200])
    else:
        _punto("youtube_2", "gris", "YouTube 2º canal: sin configurar")
    _punto("upload_post", "verde" if secreto("UPLOAD_POST_API_KEY") else "gris",
           "Upload-Post (X y Threads): clave puesta" if secreto("UPLOAD_POST_API_KEY") else "Upload-Post: sin clave")
    _punto("youtube_api", "verde" if secreto("YOUTUBE_API_KEY") else "gris",
           "YouTube API (estadísticas): clave puesta" if secreto("YOUTUBE_API_KEY") else "YouTube API: sin clave")
    if shutil.which("rclone"):
        try:
            r = subprocess.run(["rclone", "lsf", "drive:", "--dirs-only", "--max-depth", "1"],
                               capture_output=True, text=True, timeout=60)
            _punto("drive", "verde" if r.returncode == 0 else "rojo",
                   "Google Drive: conectado" if r.returncode == 0 else "Google Drive: no conecta (revisa la conexión)")
        except Exception:
            _punto("drive", "rojo", "Google Drive: no respondió")
    else:
        _punto("drive", "gris", "Google Drive: rclone no instalado aquí")
    return _conexiones


def escribir_conexiones() -> None:
    """estado/conexiones.md (se ve en GitHub) y conexiones.json (lo lee el panel de la PC)."""
    if not _conexiones:
        return
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lineas = [f"# Conexiones de la fábrica", "", f"Última revisión: {ahora}", ""]
    lineas += [f"- {PUNTOS.get(v['color'], '⚪')} {v['texto']}" for v in _conexiones.values()]
    texto = "\n".join(lineas) + "\n"
    logger.info("Conexiones:\n" + "\n".join(lineas[4:]))
    try:
        CONEXIONES.parent.mkdir(parents=True, exist_ok=True)
        CONEXIONES.write_text(texto, encoding="utf-8")
        CONEXIONES_JSON.write_text(json.dumps({"fecha": ahora, "conexiones": _conexiones},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:
        logger.warning(f"No se pudo guardar el estado de las conexiones ({e})")
