"""Publicar automáticamente en tu SEGUNDO canal de YouTube, directo con la API de YouTube
(YouTube Data API v3 + permiso OAuth de ese canal).

Secretos en GitHub (cómo sacarlos: FABRICA.md, sección 21):
    YT2_CLIENT_ID, YT2_CLIENT_SECRET, YT2_REFRESH_TOKEN
Variable:
    YT2_TIPOS = qué videos van a ese canal: vertical, horizontal y/o anuncio (ej. "horizontal")
    YT2_PRIVACIDAD = public (por defecto), unlisted o private

YouTube da 10,000 "unidades" gratis al día y cada video subido gasta 1,600: unos 6 videos al día.
"""
import json
import os
from pathlib import Path

import requests
from loguru import logger

from fabrica.config import secreto

TOKEN = "https://oauth2.googleapis.com/token"
SUBIDA = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"


def activo() -> bool:
    return all(secreto(k) for k in ("YT2_CLIENT_ID", "YT2_CLIENT_SECRET", "YT2_REFRESH_TOKEN"))


def tipos() -> set[str]:
    return {t.strip().lower() for t in os.environ.get("YT2_TIPOS", "").split(",") if t.strip()}


def le_toca(datos: dict) -> bool:
    return activo() and datos.get("tipo_video", "vertical") in tipos()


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
    titulo = (datos.get("titulo") or "Video").strip()
    if len(titulo) > 100:
        titulo = titulo[:100].rsplit(" ", 1)[0].rstrip(" ,.:;-")
    descripcion = (datos.get("descripcion") or "").strip()
    if datos.get("hashtags"):
        descripcion += "\n\n" + " ".join(datos["hashtags"][:8])
    if datos.get("credito_musica"):
        descripcion += f"\n\n{datos['credito_musica']}"
    cuerpo = {
        "snippet": {"title": titulo, "description": descripcion[:4900], "categoryId": "22",
                    "tags": [h.lstrip("#") for h in datos.get("hashtags", [])][:15],
                    "defaultLanguage": "es", "defaultAudioLanguage": "es"},
        "status": {"privacyStatus": os.environ.get("YT2_PRIVACIDAD", "public") or "public",
                   "selfDeclaredMadeForKids": False,
                   "containsSyntheticMedia": True},  # aviso de contenido hecho con IA (lo pide YouTube)
    }
    try:
        acceso = _acceso()
        inicio = requests.post(SUBIDA, timeout=60, data=json.dumps(cuerpo), headers={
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
        logger.success(f"Segundo canal de YouTube: publicado → {enlace}")
        return {"success": True, "links": {"youtube_2": enlace}}
    except Exception as e:
        logger.error(f"Segundo canal de YouTube: no se publicó ({e})")
        return {"success": False, "error": str(e)}
