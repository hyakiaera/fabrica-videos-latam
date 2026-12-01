"""Publicar automáticamente en tu SEGUNDO canal de YouTube, directo con la API oficial de YouTube
(YouTube Data API v3 + permiso OAuth de ese canal).

Secretos en GitHub (cómo sacarlos: FABRICA.md, sección 21):
    YT2_CLIENT_ID, YT2_CLIENT_SECRET, YT2_REFRESH_TOKEN
Variables:
    YT2_TIPOS = qué videos van a ese canal: vertical, horizontal y/o anuncio (ej. "vertical,horizontal,anuncio")
    YT2_PRIVACIDAD = public (por defecto), unlisted o private
    YT2_MAXIMO = cuántos videos como máximo por día (por defecto 4)

Subir con la API oficial está permitido por YouTube. Lo que YouTube castiga es el spam: videos
repetidos, títulos/descripciones vacías o copiadas, ráfagas de subidas a la misma hora. Por eso aquí:
  - nunca se sube dos veces el mismo video, y hay un máximo por día;
  - cada video sale a una hora distinta (se programa entre 15 y 90 minutos después, al azar);
  - título, descripción, etiquetas y categoría propias de cada video;
  - los Shorts sacados del video horizontal NO se suben (solo están en Drive);
  - se declara honestamente que tiene contenido hecho con IA (YouTube lo exige; ocultarlo sí trae castigos).

YouTube da 10,000 "unidades" gratis al día y cada video subido gasta 1,600: unos 6 videos al día.
"""
import json
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from loguru import logger

from fabrica import config
from fabrica.config import secreto

TOKEN = "https://oauth2.googleapis.com/token"
SUBIDA = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
REGISTRO = config.RAIZ / "estado" / "youtube_canal2.json"

# Categorías de YouTube según el tema del video.
CATEGORIAS = {"deport": "17", "futbol": "17", "fútbol": "17", "noticia": "25", "polit": "25", "econom": "25",
              "cripto": "25", "dinero": "25", "tecno": "28", "ciencia": "28", "espacio": "28", "videojuego": "20",
              "gaming": "20", "gta": "20", "musica": "10", "música": "10", "historia": "27", "geograf": "27",
              "curios": "27", "educa": "27", "famos": "24", "entreten": "24", "cine": "24", "viaje": "19",
              "lugar": "19", "anuncio": "22", "mueble": "22"}


def activo() -> bool:
    return all(secreto(k) for k in ("YT2_CLIENT_ID", "YT2_CLIENT_SECRET", "YT2_REFRESH_TOKEN"))


def tipos() -> set[str]:
    texto = os.environ.get("YT2_TIPOS", "").replace("(", "").replace(")", "")
    return {t.strip().lower() for t in texto.replace(";", ",").replace(" ", ",").split(",") if t.strip()}


def le_toca(datos: dict) -> bool:
    return activo() and datos.get("tipo_video", "vertical") in tipos() and not datos.get("es_short_del_largo")


def _registro() -> dict:
    try:
        return json.loads(REGISTRO.read_text())
    except Exception:
        return {"subidos": []}


def _guardar(reg: dict) -> None:
    REGISTRO.parent.mkdir(parents=True, exist_ok=True)
    reg["subidos"] = reg["subidos"][-300:]
    REGISTRO.write_text(json.dumps(reg, ensure_ascii=False, indent=1))


def _clave(datos: dict) -> str:
    return f"{datos.get('numero', '')}|{(datos.get('titulo') or '').strip().lower()}"


def ya_subido(datos: dict, reg: dict | None = None) -> bool:
    return any(s.get("clave") == _clave(datos) for s in (reg or _registro())["subidos"])


def subidos_hoy(reg: dict | None = None, ahora: datetime | None = None) -> int:
    ahora = ahora or datetime.now(timezone.utc)
    desde = ahora - timedelta(hours=24)
    return sum(1 for s in (reg or _registro())["subidos"]
               if datetime.fromisoformat(s.get("fecha", "2000-01-01T00:00:00+00:00")) >= desde)


def categoria(datos: dict) -> str:
    texto = f"{datos.get('tipo_video', '')} {datos.get('categoria', '')}".lower()
    return next((c for palabra, c in CATEGORIAS.items() if palabra in texto), "24")


def descripcion(datos: dict) -> str:
    texto = (datos.get("descripcion") or "").strip()
    if not texto:  # nunca vacía: YouTube ve mal las descripciones vacías o repetidas
        texto = (datos.get("titulo") or "").strip()
    etiquetas = [h if h.startswith("#") else f"#{h}" for h in datos.get("hashtags", []) if h][:5]
    if etiquetas:
        texto += "\n\n" + " ".join(etiquetas)
    if datos.get("credito_musica"):
        texto += f"\n\n{datos['credito_musica']}"
    return texto[:4900]


def hora_de_salida(ahora: datetime | None = None) -> str:
    """Una hora al azar entre 15 y 90 minutos después, para que no salgan siempre al mismo minuto."""
    ahora = ahora or datetime.now(timezone.utc)
    salida = ahora + timedelta(minutes=random.randint(15, 90), seconds=random.randint(0, 59))
    return salida.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def cuerpo(datos: dict) -> dict:
    titulo = (datos.get("titulo") or "Video").strip()
    if len(titulo) > 100:
        titulo = titulo[:100].rsplit(" ", 1)[0].rstrip(" ,.:;-")
    privacidad = (os.environ.get("YT2_PRIVACIDAD", "") or "public").strip().lower()
    estado = {"selfDeclaredMadeForKids": False,
              "containsSyntheticMedia": True}  # aviso honesto de contenido hecho con IA (lo exige YouTube)
    if privacidad == "public":  # se programa: sube como privado y YouTube lo hace público a esa hora
        estado.update({"privacyStatus": "private", "publishAt": hora_de_salida()})
    else:
        estado["privacyStatus"] = privacidad
    etiquetas, vistas = [], set()
    for h in datos.get("hashtags", []):
        t = h.lstrip("#").strip()
        if t and t.lower() not in vistas:
            vistas.add(t.lower())
            etiquetas.append(t)
    return {"snippet": {"title": titulo, "description": descripcion(datos), "categoryId": categoria(datos),
                        "tags": etiquetas[:12], "defaultLanguage": "es", "defaultAudioLanguage": "es"},
            "status": estado}


def _acceso() -> str:
    r = requests.post(TOKEN, timeout=30, data={
        "client_id": secreto("YT2_CLIENT_ID"), "client_secret": secreto("YT2_CLIENT_SECRET"),
        "refresh_token": secreto("YT2_REFRESH_TOKEN"), "grant_type": "refresh_token"})
    datos = r.json() if r.content else {}
    if not r.ok or "access_token" not in datos:
        raise RuntimeError(f"YouTube no dio permiso ({datos.get('error_description') or datos.get('error') or r.status_code}). "
                           "Si dice 'invalid_grant', hay que sacar un REFRESH_TOKEN nuevo (sección 21).")
    return datos["access_token"]


def publicar(video: Path, datos: dict) -> dict:
    if not activo():
        return {"success": False, "error": "faltan los secretos YT2_*"}
    reg = _registro()
    if ya_subido(datos, reg):
        logger.info("Segundo canal de YouTube: este video ya se había subido, no se repite")
        return {"success": True, "links": {}}
    maximo = int(os.environ.get("YT2_MAXIMO", "") or 4)
    if subidos_hoy(reg) >= maximo:
        logger.warning(f"Segundo canal de YouTube: ya van {maximo} hoy, este queda para otro día")
        return {"success": False, "error": "máximo del día"}
    meta = cuerpo(datos)
    try:
        acceso = _acceso()
        inicio = requests.post(SUBIDA, timeout=60, data=json.dumps(meta), headers={
            "Authorization": f"Bearer {acceso}", "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(Path(video).stat().st_size)})
        if not inicio.ok or "Location" not in inicio.headers:
            raise RuntimeError(f"YouTube rechazó el video ({inicio.status_code}: {inicio.text[:300]})")
        with open(video, "rb") as archivo:
            subida = requests.put(inicio.headers["Location"], data=archivo, timeout=3600,
                                  headers={"Authorization": f"Bearer {acceso}", "Content-Type": "video/mp4"})
        if not subida.ok:
            raise RuntimeError(f"la subida falló ({subida.status_code}: {subida.text[:300]})")
        video_id = subida.json().get("id", "")
        enlace = f"https://www.youtube.com/watch?v={video_id}"
        reg["subidos"].append({"clave": _clave(datos), "id": video_id, "titulo": meta["snippet"]["title"],
                               "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        _guardar(reg)
        sale = meta["status"].get("publishAt")
        logger.success(f"Segundo canal de YouTube: subido → {enlace}" + (f" (sale público a las {sale} UTC)" if sale else ""))
        return {"success": True, "links": {"youtube_2": enlace}}
    except Exception as e:
        logger.error(f"Segundo canal de YouTube: no se publicó ({e})")
        return {"success": False, "error": str(e)}


def revisar() -> None:
    """Al inicio de cada corrida: dice en el registro si el segundo canal está bien conectado (no sube nada)."""
    faltan = [k for k in ("YT2_CLIENT_ID", "YT2_CLIENT_SECRET", "YT2_REFRESH_TOKEN") if not secreto(k)]
    if len(faltan) == 3 and not tipos():
        return
    if faltan:
        logger.warning(f"Segundo canal de YouTube: faltan los secretos {', '.join(faltan)}")
        return
    if not tipos():
        logger.warning("Segundo canal de YouTube: falta la variable YT2_TIPOS (ej. vertical,horizontal,anuncio)")
        return
    try:
        _acceso()
        logger.success(f"Segundo canal de YouTube: permiso OK — subirá: {', '.join(sorted(tipos()))}")
    except Exception as e:
        logger.error(f"Segundo canal de YouTube: {e}")
