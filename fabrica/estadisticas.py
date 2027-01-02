"""Lo que funciona en tu canal: lee las vistas de tus videos de YouTube (gratis, con una
clave de la API de YouTube) y ajusta la mezcla de temas hacia las categorías que más vistas
tienen, sin dejar de hacer las demás. También le da a la IA ejemplos de tus videos que mejor
funcionaron para que elija temas parecidos.

Se configura con el secreto YOUTUBE_API_KEY y la variable YOUTUBE_CANAL (tu @usuario o el ID)."""

import json
from datetime import datetime, timedelta

import requests
from loguru import logger

from fabrica.config import RAIZ, secreto

ARCHIVO = RAIZ / "estado" / "rendimiento.json"
API = "https://www.googleapis.com/youtube/v3"


def _get(ruta: str, **params) -> dict:
    # La clave va en una cabecera (Google la acepta igual que en la dirección).
    r = requests.get(f"{API}/{ruta}", params=params, timeout=30,
                     headers={"X-Goog-Api-Key": secreto("YOUTUBE_API_KEY") or ""})
    r.raise_for_status()
    return r.json()


def limpiar_canal(canal: str) -> str:
    """Acepta el canal como sea: "@desvergueofficial", "desvergueofficial", el link
    (youtube.com/@..., youtube.com/channel/UC...) o el ID (UC...)."""
    import re
    canal = (canal or "").strip().rstrip("/")
    m = re.search(r"youtube\.com/(?:channel/)?(@?[\w.\-]+)", canal)
    if m:
        canal = m.group(1)
    if canal.startswith("UC") and len(canal) == 24:
        return canal
    return canal if canal.startswith("@") else f"@{canal}"


def videos_del_canal(canal: str, maximo: int = 100) -> list[dict]:
    """[{titulo, vistas, likes, comentarios, fecha, id}] de los últimos videos del canal."""
    canal = limpiar_canal(canal)
    if canal.startswith("@"):
        datos = _get("channels", part="snippet,contentDetails", forHandle=canal)
    else:
        datos = _get("channels", part="snippet,contentDetails", id=canal)
    items = datos.get("items", [])
    if not items:
        raise RuntimeError(f"no encontré el canal {canal}")
    subidos = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    nombre_canal = f"{items[0].get('snippet', {}).get('title', '')} ({canal})"
    ids, pagina = [], None
    while len(ids) < maximo:
        lista = _get("playlistItems", part="contentDetails", playlistId=subidos, maxResults=50,
                     **({"pageToken": pagina} if pagina else {}))
        ids += [i["contentDetails"]["videoId"] for i in lista.get("items", [])]
        pagina = lista.get("nextPageToken")
        if not pagina:
            break
    videos = []
    for k in range(0, len(ids[:maximo]), 50):
        for v in _get("videos", part="snippet,statistics,contentDetails", id=",".join(ids[k:k + 50])).get("items", []):
            e = v.get("statistics", {})
            videos.append({"titulo": v["snippet"]["title"], "fecha": v["snippet"]["publishedAt"][:10],
                           "vistas": int(e.get("viewCount", 0)), "likes": int(e.get("likeCount", 0)),
                           "comentarios": int(e.get("commentCount", 0)), "id": v["id"],
                           "duracion": v.get("contentDetails", {}).get("duration", ""), "canal": nombre_canal})
    return videos


def calcular(historial: list[dict], videos: list[dict]) -> dict:
    """Une cada video de YouTube con su categoría (por el título) y saca un factor por categoría."""
    from fabrica.mezcla import parecido

    por_categoria: dict[str, list[int]] = {}
    unidos = []
    for v in videos:
        mejor = max(historial, key=lambda e: parecido(v["titulo"], e.get("titulo", "")), default=None)
        if mejor and mejor.get("mezcla") and parecido(v["titulo"], mejor.get("titulo", "")) >= 0.6:
            por_categoria.setdefault(mejor["mezcla"], []).append(v["vistas"])
            unidos.append({**v, "mezcla": mejor["mezcla"]})
    todos = [x for lista in por_categoria.values() for x in lista]
    promedio = sum(todos) / len(todos) if todos else 0
    factores = {}
    for cat, vistas in por_categoria.items():
        if len(vistas) >= 3 and promedio > 0:
            # Entre 0.7 y 1.4: lo que funciona sube, lo demás baja un poco pero nunca desaparece.
            factores[cat] = round(max(0.7, min(1.4, (sum(vistas) / len(vistas)) / promedio)), 2)
    mejores = sorted(unidos, key=lambda v: -v["vistas"])[:8]
    return {"fecha": datetime.now().isoformat(timespec="minutes"), "factores": factores,
            "mejores": [{"titulo": v["titulo"], "vistas": v["vistas"], "mezcla": v["mezcla"]} for v in mejores],
            "videos_unidos": len(unidos)}


def actualizar(cfg: dict, historial: list[dict]) -> dict:
    """Lee YouTube como mucho una vez al día y guarda el resultado en estado/rendimiento.json."""
    import os
    guardado = json.loads(ARCHIVO.read_text(encoding="utf-8")) if ARCHIVO.exists() else {}
    canal = os.environ.get("YOUTUBE_CANAL", "").strip() or cfg.get("estadisticas", {}).get("canal", "")
    canal2 = os.environ.get("YOUTUBE_CANAL2", "").strip()
    if not (secreto("YOUTUBE_API_KEY") and (canal or canal2)):
        return guardado
    try:
        if guardado and datetime.fromisoformat(guardado["fecha"]) > datetime.now() - timedelta(hours=20):
            return guardado
    except (KeyError, ValueError):
        pass
    canales = []  # para el informe semanal
    if canal2:  # tu segundo canal: solo el informe (no cambia la mezcla de temas del principal)
        try:
            videos2 = videos_del_canal(canal2)
            _al_cerebro(videos2, "notengorespuestas")
            canales.append((videos2[0]["canal"] if videos2 else canal2, videos2))
            guardar_reporte(cfg, reporte(videos2, historial), segundo=True)
        except Exception as e:
            logger.warning(f"Estadísticas: no se pudo leer tu segundo canal ({e})")
    if not canal:
        _semanal(cfg, historial, canales)
        return guardado
    try:
        videos = videos_del_canal(canal)
        _al_cerebro(videos, "desvergue")
        canales.insert(0, (videos[0]["canal"] if videos else canal, videos))
        _semanal(cfg, historial, canales)
        nuevo = calcular(historial, videos)
        ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
        ARCHIVO.write_text(json.dumps(nuevo, ensure_ascii=False, indent=1), encoding="utf-8")
        guardar_reporte(cfg, reporte(videos, historial))
        logger.info(f"Estadísticas: {nuevo['videos_unidos']} videos con datos; factores {nuevo['factores']}")
        return nuevo
    except Exception as e:
        logger.warning(f"Estadísticas: no se pudo leer YouTube ({e})")
        return guardado


def _al_cerebro(videos: list[dict], marca: str) -> None:
    try:
        from fabrica import cerebro
        cerebro.metricas(videos, marca)
    except Exception:
        pass


def _semanal(cfg: dict, historial: list[dict], canales: list) -> None:
    try:
        from fabrica import semanal
        semanal.hacer(cfg, historial, canales)
    except Exception as e:
        logger.warning(f"Informe semanal: no se pudo hacer ({e})")


def guardar_reporte(cfg: dict, texto: str, segundo: bool = False) -> None:
    """El informe queda en estado/reporte_youtube.txt y en tu Drive (Fabrica de Videos/Informes/reporte canal.txt);
    el del segundo canal en reporte_youtube_2.txt y 'Informes/reporte canal 2.txt'."""
    import shutil
    import subprocess
    ruta = RAIZ / "estado" / ("reporte_youtube_2.txt" if segundo else "reporte_youtube.txt")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto + "\n", encoding="utf-8")
    logger.info(f"Estadísticas: informe del {'segundo canal' if segundo else 'canal'}\n" + texto)
    if shutil.which("rclone"):
        d = cfg.get("drive", {})
        subprocess.run(["rclone", "copyto", str(ruta),
                        f"{d.get('remoto', 'drive')}:{d.get('carpeta', 'Fabrica de Videos')}/Informes/reporte canal{' 2' if segundo else ''}.txt"],
                       capture_output=True, timeout=120)


def leer() -> dict:
    return json.loads(ARCHIVO.read_text(encoding="utf-8")) if ARCHIVO.exists() else {}


def reporte(videos: list[dict], historial: list[dict]) -> str:
    """Informe en español: qué videos y qué tipo de contenido funcionan mejor en tu canal."""
    from fabrica.mezcla import parecido
    if not videos:
        return "Sin videos para analizar."
    ordenados = sorted(videos, key=lambda v: -v["vistas"])
    total = sum(v["vistas"] for v in videos)
    promedio = total / len(videos)
    lineas = [f"INFORME DE TU CANAL {videos[0].get('canal', '')} ({len(videos)} videos, {total:,} vistas, promedio {promedio:,.0f})".replace(",", " "), ""]
    lineas.append("LOS 10 QUE MEJOR FUNCIONARON:")
    for v in ordenados[:10]:
        interaccion = (v.get("likes", 0) + v.get("comentarios", 0)) / max(1, v["vistas"]) * 100
        lineas.append(f"  {v['vistas']:>8,} vistas · {interaccion:4.1f}% interacción · {v['fecha']} · {v['titulo'][:70]}"
                      .replace(",", " "))
    lineas += ["", "LOS 5 QUE MENOS:"]
    for v in ordenados[-5:]:
        lineas.append(f"  {v['vistas']:>8,} vistas · {v['fecha']} · {v['titulo'][:70]}".replace(",", " "))
    # Por categoría y estilo (uniendo cada video con lo que la fábrica sabe de él)
    grupos: dict[str, dict[str, list[int]]] = {"categoria": {}, "estilo": {}, "arranque": {}}
    for v in videos:
        mejor = max(historial, key=lambda e: parecido(v["titulo"], e.get("titulo", "")), default=None)
        if not mejor or parecido(v["titulo"], mejor.get("titulo", "")) < 0.6:
            continue
        for clave, valor in (("categoria", mejor.get("mezcla") or mejor.get("categoria")),
                             ("estilo", mejor.get("estilo")),
                             ("arranque", "¿Sabías…?" if str(mejor.get("arranque", "")).lower().startswith(("¿sab", "sab"))
                              else ("pregunta" if str(mejor.get("arranque", "")).startswith("¿") else "otro"))):
            if valor:
                grupos[clave].setdefault(valor, []).append(v["vistas"])
    for clave, titulo in (("categoria", "POR CATEGORÍA"), ("estilo", "POR ESTILO DE IMAGEN"),
                          ("arranque", "POR TIPO DE GANCHO")):
        if grupos[clave]:
            lineas += ["", f"{titulo} (promedio de vistas):"]
            for valor, vistas in sorted(grupos[clave].items(), key=lambda kv: -sum(kv[1]) / len(kv[1])):
                lineas.append(f"  {sum(vistas) / len(vistas):>8,.0f} · {valor} ({len(vistas)} videos)".replace(",", " "))
    return "\n".join(lineas)

