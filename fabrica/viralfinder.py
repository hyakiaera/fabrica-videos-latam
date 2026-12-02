"""Publicar con TU propia API: ViralFinder Pro (desvergueofficial.com).

Publica en YouTube, Facebook e Instagram (las redes que conectaste en tu página), sin el límite
de 10 al mes de Upload-Post. Upload-Post queda solo para X y Threads.

Secreto en GitHub: VIRALFINDER_API_KEY (tu clave de PRODUCCIÓN de la página API settings).
Variable opcional VIRALFINDER_REDES (por defecto: youtube,facebook,instagram).
Variable opcional VIRALFINDER_ESPERA: "15-90" = cada video sale a una hora al azar entre 15 y 90 minutos
después (necesita el programador externo de tu página); por defecto "0" = al instante. Los Shorts del video horizontal nunca se publican.

Reglas de tu API que se respetan aquí:
  - title máx 100, description máx 4500, hashtags máx 400, format 9:16 | 16:9, clip_id único.
  - Mismo clip_id + mismo archivo devuelve lo ya publicado (no duplica): el clip_id sale del
    número del video, así un reintento nunca publica dos veces.
  - Si se corta la espera, se revisa el historial antes de volver a mandar nada.
"""
import os
import re
import time
import unicodedata
from pathlib import Path

import requests
from loguru import logger

from fabrica.config import secreto

BASE = "https://desvergueofficial.com/viralfinderpro/api/hyakiaera"
REDES = ("youtube", "facebook", "instagram")


def clave() -> str:
    return (secreto("VIRALFINDER_API_KEY") or secreto("VFP_API_KEY") or "").strip()


def activa() -> bool:
    return bool(clave())


# Redes por tipo de video (se cambian con las variables VIRALFINDER_REDES_<TIPO> en GitHub).
POR_TIPO = {"vertical": "youtube,facebook,instagram", "horizontal": "youtube,facebook", "anuncio": "facebook"}


def redes(tipo: str = "vertical") -> list[str]:
    elegidas = (os.environ.get(f"VIRALFINDER_REDES_{tipo.upper()}", "").strip()
                or (os.environ.get("VIRALFINDER_REDES", "").strip() if tipo == "vertical" else "")
                or POR_TIPO.get(tipo, POR_TIPO["vertical"]))
    lista = [r.strip().lower() for r in elegidas.split(",") if r.strip()]
    return [r for r in lista if r in REDES]


def _cabeceras() -> dict:
    return {"Authorization": f"Bearer {clave()}"}


def ping() -> bool:
    try:
        r = requests.get(f"{BASE}/ping", headers=_cabeceras(), timeout=30)
        return r.ok and r.json().get("ok") is True
    except Exception:
        return False


def despertar(intentos: int = 4) -> bool:
    """Toca la puerta de tu página SOLO cuando hay algo que publicar (Replit la duerme si nadie
    la visita; la primera visita la despierta y puede tardar un poco). Nada de tenerla despierta siempre."""
    for intento in range(intentos):
        try:
            r = requests.get(f"{BASE}/ping", headers=_cabeceras(), timeout=90)
            if r.ok:
                return True
        except Exception:
            pass
        time.sleep(15 * (intento + 1))
    return False


def id_del_clip(datos: dict, video: Path) -> str:
    """Identificador estable del clip (número del video + título): el mismo video, el mismo id."""
    base = unicodedata.normalize("NFKD", datos.get("titulo", "")).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:40] or video.stem[:40]
    numero = datos.get("numero")
    return f"fabrica-{int(numero):04d}-{base}" if isinstance(numero, int) else f"fabrica-{base}"


def _titulo(texto: str) -> str:
    texto = (texto or "Video").strip()
    if len(texto) > 100:
        texto = texto[:100].rsplit(" ", 1)[0].rstrip(" ,.:;-")
    return texto


def _resultado(respuesta: dict) -> dict:
    links = respuesta.get("links") or (respuesta.get("response") or {}).get("links") or {}
    ok = bool(respuesta.get("ok")) and respuesta.get("status") in ("publicado", "programado", None)
    return {"success": ok, "status": respuesta.get("status"), "links": links,
            "error": respuesta.get("error", ""), "plataformas": list(links)}


def historial() -> list[dict]:
    try:
        r = requests.get(f"{BASE}/clips", headers=_cabeceras(), timeout=60)
        return r.json().get("clips", []) if r.ok else []
    except Exception:
        return []


def buscar(clip_id: str) -> dict | None:
    return next((c for c in historial() if c.get("clip_id") == clip_id), None)


def hora_de_salida(ahora=None) -> str | None:
    """Hora de salida al azar (por defecto entre 15 y 90 minutos después), para que tus videos no
    salgan siempre al mismo minuto como un robot. Variable VIRALFINDER_ESPERA: "15-90", o "0" = al instante."""
    import random
    from datetime import datetime, timedelta, timezone
    # Por defecto al instante: programar necesita que tu página tenga el programador externo
    # (run-due cada minuto) funcionando de verdad. Con él listo, pon VIRALFINDER_ESPERA = 15-90.
    rango = (os.environ.get("VIRALFINDER_ESPERA", "") or "0").strip()
    try:
        bajo, _, alto = rango.partition("-")
        bajo, alto = int(bajo), int(alto or bajo)
    except ValueError:
        bajo, alto = 15, 90
    if alto <= 0:
        return None
    ahora = ahora or datetime.now(timezone.utc)
    salida = ahora + timedelta(minutes=random.randint(max(5, bajo), max(5, bajo, alto)), seconds=random.randint(0, 59))
    return salida.replace(microsecond=0).isoformat()


def publicar(video: Path, datos: dict, formato: str = "9:16", publicar_en: str | None = None) -> dict:
    """Publica el video. Instagram va aparte (acepta solo 5 hashtags); las demás redes juntas.
    Devuelve {"success", "links", "error", ...}."""
    if datos.get("es_short_del_largo"):  # los Shorts sacados del horizontal solo se guardan en Drive
        return {"success": False, "error": "los shorts del video horizontal no se publican"}
    todas = redes(datos.get("tipo_video", "vertical"))
    grupos = [[r for r in todas if r != "instagram"], ["instagram"] if "instagram" in todas else []]
    grupos = [g for g in grupos if g]
    if not grupos:
        return {"success": False, "error": "no hay redes elegidas"}
    publicar_en = publicar_en or hora_de_salida()
    if activa() and not despertar():
        logger.warning("ViralFinder: tu página no despertó a tiempo; se intenta publicar igual")
    resultados = [_publicar_grupo(video, datos, g, "-ig" if g == ["instagram"] and len(grupos) > 1 else "",
                                  formato, publicar_en) for g in grupos]
    links, fallos = {}, {}
    for g, r in zip(grupos, resultados):
        links.update(r.get("links") or {})
        fallos.update(r.get("fallos") or {})
        if not r.get("success"):
            for red in g:
                fallos.setdefault(red, r.get("error") or "no se publicó")
    ok = any(r.get("success") for r in resultados)
    return {"success": ok, "links": links, "status": next((r.get("status") for r in resultados if r.get("success")), None),
            "error": "; ".join(r.get("error", "") for r in resultados if not r.get("success") and r.get("error")),
            "plataformas": list(links), "fallos": fallos}


def _publicar_grupo(video: Path, datos: dict, targets: list[str], sufijo: str, formato: str,
                    publicar_en: str | None) -> dict:
    if not activa():
        return {"success": False, "error": "falta VIRALFINDER_API_KEY"}
    if Path(video).stat().st_size > 200 * 1024 * 1024:
        return {"success": False, "error": "el video pasa de 200 MB (límite de tu API)"}
    from fabrica import textos
    clip_id = id_del_clip(datos, Path(video)) + sufijo
    red_texto = "instagram" if targets == ["instagram"] else ("youtube" if "youtube" in targets else (targets or ["facebook"])[0])
    # El texto completo (título, tu @, descripción y los hashtags de esa red) va en la descripción;
    # el campo hashtags va vacío para que no salgan repetidos.
    campos = {
        "title": _titulo(datos.get("titulo", "")), "description": textos.texto(datos, red_texto)[:4500], "hashtags": "",
        "format": formato if formato in ("9:16", "16:9", "1:1") else "original", "clip_id": clip_id,
        "targets": ",".join(targets),
    }
    logger.info(f"ViralFinder: publicando «{campos['title']}» en {campos['targets']} (clip {clip_id})")
    try:
        with open(video, "rb") as archivo:
            r = requests.post(f"{BASE}/clip", headers=_cabeceras(), data=campos,
                              files={"video": (Path(video).name, archivo, "video/mp4")}, timeout=1800)
        try:
            respuesta = r.json()
        except ValueError:
            respuesta = {"ok": False, "error": f"respuesta rara de tu API (HTTP {r.status_code})"}
        if r.status_code == 409:
            respuesta.setdefault("error", "ese clip_id ya existe con otros datos")
    except requests.Timeout:
        # La publicación pudo seguir en tu servidor: se revisa el historial, no se reenvía.
        time.sleep(30)
        guardado = buscar(clip_id)
        if guardado:
            logger.info("ViralFinder: se cortó la espera, pero tu historial dice que sí se procesó")
            return _resultado(guardado)
        return {"success": False, "error": "se agotó el tiempo; revisa tu historial antes de reenviar"}
    except Exception as e:
        return {"success": False, "error": f"{type(e).__name__}: {e}"}
    resultado = _resultado(respuesta)
    nombres = {"yt": "youtube", "fb": "facebook", "ig": "instagram"}
    resultado["fallos"] = {}
    for red, r in (respuesta.get("results") or {}).items():  # una red puede fallar y las otras no
        if isinstance(r, dict) and r.get("ok") is False:
            resultado["fallos"][nombres.get(red, red)] = str(r.get("error", "sin detalle"))[:200]
            logger.warning(f"ViralFinder: {red} falló ({r.get('error', 'sin detalle')})")
    if resultado["success"]:
        enlaces = ", ".join(f"{k}: {v}" for k, v in resultado["links"].items()) or resultado["status"]
        logger.success(f"ViralFinder: {resultado['status']} → {enlaces}")
    else:
        logger.error(f"ViralFinder: no se publicó ({resultado['error'] or respuesta})")
    return resultado
