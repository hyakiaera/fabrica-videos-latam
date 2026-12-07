"""Qué hacer con cada video terminado. Las tres opciones son independientes y
se pueden combinar: guardar para descargar, subir a Google Drive y publicar."""

import os
import shutil
import subprocess
from pathlib import Path

from loguru import logger

from fabrica.config import secreto


def ficha_texto(datos: dict, tema: dict, creditos: list[str], conteo: dict | None = None) -> str:
    """Texto listo para copiar y pegar al publicar a mano."""
    lineas = [
        f"TÍTULO:\n{datos['titulo']}\n",
        f"DESCRIPCIÓN:\n{datos.get('descripcion', '')}\n\n{' '.join(datos.get('hashtags', []))}\n",
        f"CATEGORÍA: {tema.get('categoria', '')}   ESTILO: {tema.get('estilo', '')}",
        f"POR QUÉ ESTE TEMA: {tema.get('por_que', '')}\n",
        "FUENTES (verifica los datos antes de publicar):",
        *[f"- {t} ({f}) {u}" for t, f, u in tema.get("fuentes", [])],
    ]
    if datos.get("voz_usada", {}).get("voz"):
        v = datos["voz_usada"]
        lineas += ["", f"VOZ: {v['voz']}" + (f"\n   motivo: {v['motivo']}" if v.get("motivo") else "")]
    if datos.get("animadas"):
        lineas += [f"ESCENAS ANIMADAS CON IA: {datos['animadas']}"]
    if datos.get("musica_usada"):
        lineas += [f"MÚSICA: {datos['musica_usada']}"]
    if datos.get("credito_musica"):
        lineas += ["", "CRÉDITO DE LA MÚSICA (ya va escrito dentro del video, al final):", datos["credito_musica"]]
    if datos.get("calidad"):
        lineas += [f"⚠️ NO SE PUBLICÓ (revisión automática): {'; '.join(datos['calidad'])}"]
    if datos.get("nota_gancho") is not None:
        lineas += [f"GANCHO: {datos['nota_gancho']}/100 — «{datos.get('guion', '').split('.')[0][:90]}»"]
    if datos.get("nota") is not None:
        lineas += [f"NOTA PARA 'MEJOR DEL DÍA': {datos['nota']}/100" + (f" — {datos['nota_por_que']}" if datos.get("nota_por_que") else "")]
    if datos.get("avatar_usado"):
        lineas += [f"AVATAR: {datos['avatar_usado']}"]
    if conteo:
        graficas = sum(1 for e in datos.get("escenas", []) if e.get("grafica"))
        lineas += ["", f"IMÁGENES: {conteo.get('propias', 0)} tuyas, {conteo.get('ia', 0)} con IA, {conteo.get('real', 0)} fotos/logos reales, "
                       f"{conteo.get('stock', 0)} de stock, {graficas} gráficas, "
                       f"{conteo.get('rechazadas', 0)} rechazadas por no encajar, "
                       f"{conteo.get('estilizadas', 0)} fotos reales pasadas al estilo del video, "
                       f"{conteo.get('clips', 0)} clips de video reales"]
    if conteo and conteo.get("_sin_cuota"):
        lineas += [f"SIN CUOTA HOY (se usaron fotos en su lugar): {', '.join(conteo['_sin_cuota'])}"]
    if creditos:
        lineas += ["", "CRÉDITOS DE FOTOS (pégalos en la descripción):", *creditos]
    lineas += ["", "GUION:", datos["guion"]]
    return "\n".join(lineas)


def guardar_local(carpeta_dia: Path, nombre: str, video: Path, ficha: str,
                  miniatura: Path | None) -> Path:
    carpeta_dia.mkdir(parents=True, exist_ok=True)
    destino = carpeta_dia / f"{nombre}.mp4"
    shutil.copy(video, destino)
    (carpeta_dia / f"{nombre}.txt").write_text(ficha, encoding="utf-8")
    if miniatura and miniatura.exists():
        shutil.copy(miniatura, carpeta_dia / f"{nombre}.jpg")
    logger.success(f"Guardado para descargar: {destino}")
    return destino


def subir_drive(cfg: dict, carpeta_local: Path, ruta_relativa: str) -> bool:
    """Sube con rclone a la carpeta de Drive configurada. El remoto se llama
    'drive' y se configura una vez con `rclone config` (ver FABRICA.md)."""
    d = cfg.get("drive", {})
    if not shutil.which("rclone"):
        logger.error("Drive: rclone no está instalado; el video quedó solo en la carpeta local")
        return False
    destino = f"{d.get('remoto', 'drive')}:{d.get('carpeta', 'Fabrica de Videos')}/{ruta_relativa}"
    try:
        subprocess.run(["rclone", "copy", str(carpeta_local), destino], check=True, timeout=1800)
        logger.success(f"Subido a Google Drive: {destino}")
        return True
    except Exception as e:
        logger.error(f"Drive: la subida falló: {e}")
        return False


def perfil_upload_post(clave: str, escrito: str) -> str:
    """El nombre EXACTO del perfil en Upload-Post. Si el que guardaste no existe (mayúsculas,
    espacios, o pusiste el nombre de la clave en vez del perfil), se busca en tu cuenta."""
    import requests
    try:
        r = requests.get("https://api.upload-post.com/api/uploadposts/users",
                         headers={"Authorization": f"Apikey {clave}"}, timeout=30)
        datos = r.json() if r.ok else {}
    except Exception:
        return escrito
    perfiles = datos.get("profiles") or datos.get("users") or datos.get("data") or []
    nombres = [x.get("username") or x.get("name") for x in perfiles if isinstance(x, dict)]
    nombres = [n for n in nombres if n]
    if not nombres:
        return escrito
    if escrito in nombres:
        return escrito
    parecido = [n for n in nombres if n.lower().replace(" ", "") == escrito.lower().replace(" ", "")]
    if parecido:
        logger.warning(f"Upload-Post: el perfil se llama '{parecido[0]}' (guardaste '{escrito}'); uso el correcto")
        return parecido[0]
    if len(nombres) == 1:
        logger.warning(f"Upload-Post: '{escrito}' no es un perfil; tu único perfil es '{nombres[0]}' y uso ese. "
                       "Corrige el secreto UPLOAD_POST_USERNAME.")
        return nombres[0]
    logger.error(f"Upload-Post: '{escrito}' no es un perfil. Tus perfiles: {', '.join(nombres)}. "
                 "Pon uno de esos en el secreto UPLOAD_POST_USERNAME.")
    return escrito


def publicar(cfg: dict, video: Path, datos: dict) -> dict:
    """Publica el video. Primero con TU API (ViralFinder Pro: YouTube, Facebook, Instagram, sin
    límite al mes); lo que falte (X, Threads) o si tu API falla, con Upload-Post. Si tu API publicó,
    cuenta como publicado aunque Upload-Post no tenga cupo."""
    datos["_upload_post"] = []
    resultado = _publicar(cfg, video, datos)
    from fabrica import youtube_canal2
    canal2 = None
    if youtube_canal2.le_toca(datos):  # además, tu segundo canal de YouTube (si este tipo de video le toca)
        canal2 = youtube_canal2.publicar(video, datos)
    datos["reporte_publicacion"] = reporte_publicacion(datos, datos.get("_publicado_propio"),
                                                       datos.pop("_upload_post", []), canal2)
    propio = datos.pop("_publicado_propio", None)
    if propio and propio.get("success") and not resultado.get("success"):
        resultado = propio
    resultado = dict(resultado or {})
    resultado["reporte"] = datos["reporte_publicacion"]
    try:  # aviso al cerebro HYAKIAERA, red por red (si está configurado)
        from fabrica import cerebro
        cerebro.publicaciones(datos, datos["reporte_publicacion"])
    except Exception:
        pass
    return resultado


NOMBRES_REDES = {"youtube": "YouTube", "facebook": "Facebook", "instagram": "Instagram", "x": "X", "threads": "Threads"}


def reporte_publicacion(datos: dict, propio: dict | None, upload_post: list, canal2: dict | None) -> list[str]:
    """Una línea por red: ✅ dónde salió (con el link) o ❌ por qué no."""
    from fabrica import viralfinder
    lineas = []
    tipo = datos.get("tipo_video", "vertical")
    if viralfinder.activa():
        propio = propio or {}
        links, fallos = propio.get("links") or {}, propio.get("fallos") or {}
        for red in viralfinder.redes(tipo):
            nombre = NOMBRES_REDES.get(red, red)
            if links.get(red):
                lineas.append(f"✅ {nombre}: {links[red]}")
            elif propio.get("success") and not fallos.get(red):
                lineas.append(f"✅ {nombre}: publicado")
            else:
                lineas.append(f"❌ {nombre}: {fallos.get(red) or propio.get('error') or 'no se publicó'}")
    else:
        lineas.append("❌ Tu API (ViralFinder): falta el secreto VIRALFINDER_API_KEY en GitHub")
    for redes, r in upload_post:
        nombres = ", ".join(NOMBRES_REDES.get(x, x) for x in redes)
        error = str(r.get("error", ""))
        if r.get("success"):
            lineas.append(f"✅ {nombres} (Upload-Post): publicado")
        elif "429" in error:
            lineas.append(f"❌ {nombres} (Upload-Post): se acabaron las 10 publicaciones gratis del mes")
        else:
            lineas.append(f"❌ {nombres} (Upload-Post): {error[:200] or 'no se publicó'}")
    if canal2 is not None:
        enlaces = canal2.get("links") or {}
        if canal2.get("success"):
            lineas.append(f"✅ YouTube 2º canal: {enlaces.get('youtube_2') or 'ya estaba subido'}")
        else:
            lineas.append(f"❌ YouTube 2º canal: {canal2.get('error') or 'no se publicó'}")
    return lineas


def anotar_publicacion(cfg: dict, ficha: Path, lineas: list[str], ruta_drive: str | None = None) -> None:
    """Agrega al final de la ficha (texto de información del video) qué pasó al publicar, y la
    vuelve a subir a Drive para que lo veas ahí."""
    from datetime import datetime
    try:
        from zoneinfo import ZoneInfo
        ahora = datetime.now(ZoneInfo("America/Chicago"))
    except Exception:
        ahora = datetime.now()
    hora = ahora.strftime("%d/%m/%Y %I:%M %p").lower()
    bloque = "\n".join(["", "=" * 40, f"PUBLICACIÓN ({hora}, hora de Houston):", *lineas, "=" * 40, ""])
    try:
        texto = ficha.read_text(encoding="utf-8") if ficha.exists() else ""
        ficha.write_text(texto.rstrip() + "\n" + bloque, encoding="utf-8")
    except Exception as e:
        logger.warning(f"Ficha: no se pudo anotar la publicación ({e})")
        return
    if ruta_drive and shutil.which("rclone"):
        d = cfg.get("drive", {})
        destino = f"{d.get('remoto', 'drive')}:{d.get('carpeta', 'Fabrica de Videos')}/{ruta_drive}"
        try:
            subprocess.run(["rclone", "copyto", str(ficha), destino], check=True, timeout=300)
        except Exception as e:
            logger.warning(f"Ficha: no se pudo actualizar en Drive ({e})")


def _publicar(cfg: dict, video: Path, datos: dict) -> dict:
    from fabrica import viralfinder
    p = cfg.get("publicar", {})
    propio = None
    if viralfinder.activa():
        propio = viralfinder.publicar(video, datos, formato=datos.get("formato_video", "9:16"))
        datos["_publicado_propio"] = propio
    if not secreto("UPLOAD_POST_API_KEY"):
        if propio is not None:
            return propio
        logger.warning("Publicar: falta UPLOAD_POST_API_KEY; no se publicó")
        return {"success": False, "error": "sin clave"}
    if propio and propio.get("success"):
        # Esas redes ya salieron por tu API: Upload-Post solo para las demás (X, Threads...).
        ya = set(viralfinder.redes(datos.get("tipo_video", "vertical")))
        elegidas = os.environ.get("PLATAFORMAS", "").strip()
        resto = [x.strip().lower() for x in elegidas.split(",") if x.strip()] if elegidas \
            else p.get("plataformas", ["youtube", "facebook", "x", "threads"])
        resto = [r for r in resto if r not in ya]
        if datos.get("tipo_video") in ("horizontal", "anuncio"):
            resto = []  # horizontales y anuncios: SOLO las redes elegidas para ellos (nada de X ni Threads)
        if not resto:
            return propio
        os.environ["_PLATAFORMAS_RESTANTES"] = ",".join(resto)
    from app.services.upload_post import cross_post_video
    cuenta = {
        "upload_post_api_key": secreto("UPLOAD_POST_API_KEY").strip(),
        "upload_post_username": perfil_upload_post(secreto("UPLOAD_POST_API_KEY").strip(),
                                                   (secreto("UPLOAD_POST_USERNAME") or p.get("usuario", "")).strip()),
        "upload_post_enabled": True,
    }
    from fabrica import textos
    titulo = textos.texto(datos, "threads")[:2000]
    elegidas = os.environ.pop("_PLATAFORMAS_RESTANTES", "") or os.environ.get("PLATAFORMAS", "").strip()
    plataformas = ([x.strip().lower() for x in elegidas.split(",") if x.strip()] if elegidas
                   else p.get("plataformas", ["youtube", "facebook", "x", "threads"]))
    # X (Twitter) solo acepta 280 letras: título, tu @ y 2 hashtags.
    corto = textos.texto(datos, "x")[:280]
    # YouTube acepta títulos de máximo 100 letras.
    extra_yt = {"selfDeclaredMadeForKids": False, "youtube_title": textos.titulo_youtube(datos["titulo"]),
                "youtube_description": textos.texto(datos, "youtube")}

    def subir(redes):
        texto = corto if redes == ["x"] else (titulo[:500] if redes == ["threads"] else titulo)
        r = cross_post_video(str(video), texto, platforms=redes, youtube_extra=extra_yt, account=cuenta)
        datos.setdefault("_upload_post", []).append((list(redes), r if isinstance(r, dict) else {}))
        return r

    if "x" in plataformas and len(plataformas) > 1:
        otras = [r for r in plataformas if r != "x"]
        r_otras, r_x = subir(otras), subir(["x"])
        if r_otras.get("success") and r_x.get("success"):
            logger.success(f"Publicado en {plataformas}")
            return {"success": True, "plataformas": plataformas}
        if r_otras.get("success") or r_x.get("success"):
            # una de las dos tandas salió: se reintenta solo lo que falló, red por red
            plataformas = ["x"] if r_otras.get("success") else otras
            ya = otras if r_otras.get("success") else ["x"]
            for red in plataformas:
                if subir([red]).get("success"):
                    ya.append(red)
            logger.success(f"Publicado en {ya}")
            return {"success": True, "plataformas": ya}
        resultado = r_otras
    else:
        resultado = subir(plataformas)
    if resultado.get("success"):
        logger.success(f"Publicado en {plataformas}")
        return resultado
    logger.error(f"Publicar falló: {resultado.get('error')}")
    if "429" in str(resultado.get("error", "")):
        # Se acabó el cupo del mes de Upload-Post (plan gratis: 10): no tiene caso probar red por red.
        logger.warning("Upload-Post: se acabaron las publicaciones del mes (plan gratis = 10). El video "
                       "quedó en Drive; se puede publicar a mano o con un plan pago de Upload-Post.")
        return resultado
    if len(plataformas) > 1 and "unconfirmed" not in str(resultado.get("error", "")):
        # Si una red no está conectada en Upload-Post, se rechaza todo: se prueba una por una.
        bien = []
        for red in plataformas:
            r = subir([red])
            if r.get("success"):
                bien.append(red)
            else:
                logger.warning(f"Publicar en {red}: {r.get('error')}")
        if bien:
            logger.success(f"Publicado en {bien} (las demás redes fallaron)")
            return {"success": True, "plataformas": bien}
    return resultado
