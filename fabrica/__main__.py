"""Fábrica de videos. Ejemplos:

  python -m fabrica                         # usa las perillas de fabrica.toml
  python -m fabrica --cantidad 2 --estilo caricatura
  python -m fabrica --tema "Final de la Copa" --estilo comic --salidas descargar
  python -m fabrica --tema "quiero un video sobre el nuevo estadio del Barcelona, tono divertido"
  python -m fabrica --tema "https://www.youtube.com/watch?v=..."
  python -m fabrica --solo-tendencias       # ver qué temas elegiría, sin hacer videos
  python -m fabrica --repetir-cada 4        # modo PC: trabaja cada 4 horas mientras esté prendida
  python -m fabrica --estilos               # lista los estilos disponibles
  python -m fabrica --probar-logo           # imagen de prueba para acomodar tu logo
  python -m fabrica --voz mujer --clonar-voz si
"""

import argparse
import json
import os
import re
import shutil
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from loguru import logger

from fabrica import config, estilos, guion, imagenes, salidas, tendencias, video

HISTORIAL = config.RAIZ / "estado" / "historial.json"
SALIDAS_VALIDAS = {"descargar", "drive", "publicar"}


def _slug(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-")[:60] or "video"


def segundos(duracion: str) -> int:
    """'1' → 60, '1:30' → 90, '2.5' → 150. Entre 30 segundos y 5 minutos."""
    texto = str(duracion).strip().lower().replace("min", "").strip()
    if ":" in texto:
        minutos, seg = texto.split(":", 1)
        total = int(minutos or 0) * 60 + int(seg or 0)
    else:
        total = round(float(texto.replace(",", ".")) * 60)
    return max(30, min(300, total))


def _historial() -> list[dict]:
    if HISTORIAL.exists():
        return json.loads(HISTORIAL.read_text(encoding="utf-8"))
    return []


def _siguiente_numero() -> int:
    """Número consecutivo del video (va al final del nombre: "tema #012")."""
    entradas = _historial()
    return max((e.get("numero", 0) for e in entradas), default=0) + 1 if any(
        "numero" in e for e in entradas) else len(entradas) + 1


def _guardar_historial(entradas: list[dict]):
    HISTORIAL.parent.mkdir(parents=True, exist_ok=True)
    HISTORIAL.write_text(json.dumps(entradas[-500:], ensure_ascii=False, indent=1), encoding="utf-8")


def hacer_video(cfg: dict, tema: dict, opciones_salida: set[str]) -> Path:
    if not estilos.disponible(estilos.obtener(tema["estilo"])):
        logger.warning("El estilo videos_stock necesita PEXELS_API_KEY o PIXABAY_API_KEY; "
                       "se usa realista (fotos reales)")
        tema["estilo"] = "realista"
    estilo = estilos.obtener(tema["estilo"])
    hoy = datetime.now().strftime("%Y-%m-%d")
    numero = _siguiente_numero()
    nombre = f"{_slug(tema['tema'])} #{numero:03d}"
    trabajo = config.RAIZ / "storage" / "fabrica" / nombre
    logger.info(f"=== {tema['tema']} | {tema['categoria']} | estilo {estilo.nombre} ===")
    try:
        from fabrica import cerebro
        cerebro.actividad("trabajando", f"Video: {tema['tema']}")
    except Exception:
        pass

    fotos_propias = {}
    if tema.get("carpetas_fotos"):
        from fabrica import mis_fotos
        fotos_propias = mis_fotos.preparar(cfg, tema["carpetas_fotos"], trabajo, al_azar=bool(tema.get("campana")),
                                           raiz=tema.get("raiz_fotos"))
    if fotos_propias and "stock_video" in estilo.fuentes:
        # El estilo de videos de stock no usa fotos: con tus fotos se usa uno de imágenes.
        estilo = estilos.obtener("cinematografico")
        tema["estilo"] = "cinematografico"
    if tema["estilo"] == "geografia" and not tema.get("ficha"):
        # Datos reales del lugar para que el guion no invente cifras.
        from fabrica import ficha
        try:
            tema["ficha"] = ficha.datos(tema["tema"])
        except Exception as e:
            logger.warning(f"Ficha de datos: no disponible ({e})")
    tema.setdefault("evitar_arranques", [e.get("arranque", "") for e in _historial()[-10:] if e.get("arranque")])
    if tema.get("guion_listo"):  # (2ª versión del anuncio) el MISMO guion, otra voz
        import copy
        datos = copy.deepcopy(tema["guion_listo"])
    else:
        datos = guion.escribir(cfg, tema, estilo, fotos_propias)
        import copy
        tema["_guion_escrito"] = copy.deepcopy(datos)
    datos.setdefault("categoria", tema.get("categoria", ""))
    datos["estilo_clave"] = tema.get("estilo", "")
    if tema.get("miniatura"):
        datos["miniatura"] = tema["miniatura"]  # colores de la campaña (ej. neón para GTA)
    logger.info(f"Guion: tono {datos.get('tono', '?')}, tipo {datos.get('tipo_contenido', '?')}")
    aspecto = cfg.get("video", {}).get("aspecto", "9:16")
    fotos, creditos, conteo = [], [], {}
    if "stock_video" not in estilo.fuentes:
        fotos, creditos, conteo = imagenes.para_escenas(
            cfg, datos["escenas"], estilo, aspecto, trabajo / "imagenes",
            visual_global=datos.get("visual_global", ""), tema=tema["tema"], fotos_propias=fotos_propias,
            direccion=datos.get("direccion_visual", ""), personaje=datos.get("personaje", ""))

    if "stock_video" not in estilo.fuentes:
        from fabrica import animar
        fotos = animar.animar(cfg, datos["escenas"], fotos, trabajo, datos)
    try:
        crudo = video.armar(cfg, datos, estilo, fotos, trabajo)
    except RuntimeError as e:
        if "stock_video" not in estilo.fuentes:
            raise
        # El banco de videos falló (límite de descargas, nada encontrado...): mismo guion,
        # pero con imágenes, para no perder el video.
        logger.warning(f"Los videos de stock fallaron ({e}); se rehace con estilo cinematográfico")
        estilo = estilos.obtener("cinematografico")
        tema["estilo"] = "cinematografico"
        fotos, creditos, conteo = imagenes.para_escenas(
            cfg, datos["escenas"], estilo, aspecto, trabajo / "imagenes",
            visual_global=datos.get("visual_global", ""), tema=tema["tema"], fotos_propias=fotos_propias,
            direccion=datos.get("direccion_visual", ""), personaje=datos.get("personaje", ""))
        crudo = video.armar(cfg, datos, estilo, fotos, trabajo)
    from fabrica import efectos
    crudo = efectos.agregar(cfg, crudo, datos.get("cortes", []), trabajo / "con-efectos.mp4")
    from fabrica import avatar
    crudo = avatar.agregar(cfg, crudo, datos, _slug(tema.get("categoria", "general")), trabajo, numero)
    final = video.poner_logo(cfg, crudo, trabajo / f"{nombre}.mp4", titulo=datos.get("titulo", ""),
                             credito=datos.get("credito_musica", ""))
    if tema.get("formato") == "anuncio":
        # Anuncio de la mueblería: su logo grande al inicio y al final, y la dirección todo el video.
        from fabrica import anuncios, efectos
        try:
            final = anuncios.marcar_video(final, trabajo / f"{nombre}-anuncio.mp4", tema["anuncio"]["direccion"],
                                          anuncios.logo_de(fotos_propias), efectos.duracion(final),
                                          telefono=tema["anuncio"].get("telefono", ""))
        except Exception as e:
            logger.warning(f"Anuncio: no se pudo poner el logo y la dirección ({e})")
    from fabrica import calidad
    conteo["_escenas"] = sum(1 for e in datos.get("escenas", []) if not e.get("grafica") and not e.get("mapa"))
    conteo["_graficas"] = sum(1 for e in datos.get("escenas", []) if e.get("grafica") or e.get("mapa"))
    try:
        datos["calidad"] = calidad.revisar(final, conteo)
    except Exception as e:
        logger.warning(f"Revisión del video: no se pudo hacer ({e})")
        datos["calidad"] = []
    from fabrica import miniaturas
    mini = (miniaturas.crear(cfg, datos, fotos, final, trabajo / f"{nombre}.jpg")
            or video.miniatura(final, trabajo / f"{nombre}.jpg"))
    if tema.get("automatico"):
        from fabrica import mejor_del_dia
        try:
            mejor_del_dia.puntuar(cfg, datos, tema, conteo)
        except Exception as e:
            logger.warning(f"No se pudo calificar el video: {e}")
    ficha = salidas.ficha_texto(datos, tema, creditos, conteo)
    if cfg.get("imagenes", {}).get("guardar_generadas", True) and conteo.get("_generadas"):
        from fabrica import mis_fotos
        try:
            mis_fotos.guardar_generadas(cfg, conteo["_generadas"], _slug(tema.get("categoria", "general")), numero)
        except Exception as e:
            logger.warning(f"No se pudieron guardar las imágenes generadas: {e}")

    horizontal = tema.get("formato") == "horizontal"
    ruta_relativa = (f"videos horizontales/{hoy}" if horizontal else
                     f"anuncios muebleria/{hoy}" if tema.get("formato") == "anuncio" else
                     f"{hoy}/{_slug(tema['categoria'])}")
    if horizontal:
        from fabrica import efectos, horizontal as hz
        capitulos = hz.capitulos_en_descripcion(datos, efectos.duracion(final))
        if capitulos:  # quedan en la ficha; las publicaciones llevan solo título, tu @, descripción y hashtags
            datos["capitulos_texto"] = capitulos
    carpeta_dia = Path(cfg.get("salida", {}).get("carpeta", "salida"))
    if not carpeta_dia.is_absolute():
        carpeta_dia = config.RAIZ / carpeta_dia
    carpeta_dia = carpeta_dia / ruta_relativa
    guardado = salidas.guardar_local(carpeta_dia, nombre, final, ficha, mini)

    en_drive = False
    if "drive" in opciones_salida:
        # Se sube solo este video (y su ficha), no toda la carpeta del día.
        temporal = trabajo / "para-drive"
        temporal.mkdir(exist_ok=True)
        for ext in (".mp4", ".txt", ".jpg"):
            origen = carpeta_dia / f"{nombre}{ext}"
            if origen.exists():
                (temporal / origen.name).write_bytes(origen.read_bytes())
        if horizontal:  # 3 Shorts sacados del video largo, en la misma carpeta de Drive
            from fabrica import horizontal as hz
            for k, corto in enumerate(hz.shorts_del_largo(guardado, datos, trabajo / "shorts"), 1):
                shutil.copy(corto, temporal / f"{nombre} - short {k}.mp4")
        en_drive = salidas.subir_drive(cfg, temporal, ruta_relativa)
    try:  # aviso al cerebro HYAKIAERA (si está configurado); no cambia nada del video
        from fabrica import cerebro
        cerebro.video_hecho(datos, tema, guardado, f"{ruta_relativa}/{nombre}.mp4" if en_drive else None)
        cerebro.copiar_resultado(cfg, guardado, "muebleria" if tema.get("formato") == "anuncio" else "desvergue")
    except Exception:
        pass
    publicado = False
    if "publicar" in opciones_salida and datos.get("calidad"):
        logger.warning("Publicar: este video NO se publica por la revisión: " + "; ".join(datos["calidad"]))
    elif "publicar" in opciones_salida:
        datos["numero"] = numero
        datos["formato_video"] = "16:9" if horizontal else "9:16"
        datos["tipo_video"] = "horizontal" if horizontal else ("anuncio" if tema.get("formato") == "anuncio" else "vertical")
        publicado = bool(salidas.publicar(cfg, guardado, datos).get("success"))
    # En la ficha (el texto de información del video) queda anotado si se publicó, dónde, o por qué no.
    if "publicar" in opciones_salida and datos.get("calidad"):
        lineas_pub = ["❌ NO SE PUBLICÓ por la revisión automática: " + "; ".join(datos["calidad"])]
    elif "publicar" in opciones_salida:
        lineas_pub = datos.get("reporte_publicacion") or ["❌ No se publicó (sin detalle)"]
    elif tema.get("automatico") and "mejor" in os.environ.get("PUBLICAR", "").lower():
        lineas_pub = ["⏳ AÚN NO SE PUBLICA: es automático y compite por el «mejor del día».",
                      "   Si gana, aquí se anotará dónde salió."]
    else:
        lineas_pub = ["⏸ NO SE PUBLICA: tu variable PUBLICAR no incluye este tipo de video."]
    salidas.anotar_publicacion(cfg, carpeta_dia / f"{nombre}.txt", lineas_pub,
                               f"{ruta_relativa}/{nombre}.txt" if en_drive else None)

    entradas = _historial()
    entradas.append({"mezcla": tema.get("mezcla", ""), "numero": numero, "fecha": datetime.now().isoformat(timespec="minutes"), "tema": tema["tema"],
                     "categoria": tema["categoria"], "estilo": tema["estilo"], "titulo": datos["titulo"],
                     "archivo": str(guardado.relative_to(config.RAIZ)) if guardado.is_relative_to(config.RAIZ) else str(guardado),
                     "automatico": bool(tema.get("automatico")), "nota": datos.get("nota"),
                     "drive": f"{ruta_relativa}/{nombre}.mp4" if en_drive else "",
                     "hashtags": datos.get("hashtags", [])[:8], "publicado": publicado,
                     "credito_musica": datos.get("credito_musica", ""),
                     "descripcion": (datos.get("descripcion") or "")[:1500],
                     "musica": datos.get("musica_usada", ""), "edicion": datos.get("edicion", ""),
                     "calidad": datos.get("calidad", []),
                     "arranque": re.split(r"(?<=[.!?])\s", datos.get("guion", "").strip(), maxsplit=1)[0][:120]})
    _guardar_historial(entradas)
    return guardado


def variar_estilos(temas: list[dict], historial: list[dict], ultimos: int = 3) -> None:
    """Que los automáticos no salgan siempre con el mismo estilo: si el elegido ya se usó en
    los últimos videos, se cambia por otro que también le quede a la categoría."""
    import random
    usados = [e.get("estilo", "") for e in historial[-ultimos:]]
    for t in temas:
        if t.get("campana"):
            continue  # la campaña tiene su propio estilo
        if t.get("estilo") not in usados:
            usados.append(t.get("estilo", ""))
            continue
        categoria = (t.get("categoria") or "").lower()
        candidatos = [k for k, e in estilos.ESTILOS.items()
                      if k not in usados and k not in estilos.SOLO_MANUAL and estilos.disponible(e)
                      and any(categoria in ideal or ideal in categoria for ideal in e.temas_ideales)]
        candidatos = candidatos or [k for k, e in estilos.ESTILOS.items()
                                    if k not in usados and k not in estilos.SOLO_MANUAL
                                    and k != "videos_stock" and estilos.disponible(e)]
        if candidatos:
            nuevo = random.choice(candidatos)
            logger.info(f"Estilo: '{t['estilo']}' ya salió en los últimos videos; esta vez '{nuevo}'")
            t["estilo"] = nuevo
        usados.append(t.get("estilo", ""))


def video_anuncio(cfg: dict, args) -> int:
    """El anuncio del día de la mueblería: tu lista de promociones (o uno automático)."""
    from fabrica import anuncios
    opciones = {o.strip() for o in (args.salidas or "descargar").split(",") if o.strip()} | {"descargar"}
    ajustes = anuncios.preparar_cfg(cfg)
    trabajo = config.RAIZ / "storage" / "fabrica" / "anuncio"
    tema = anuncios.tema_del_dia(ajustes, _historial(), trabajo)
    try:
        hacer_video(ajustes, tema, opciones)
    except Exception as e:
        logger.exception(f"Falló el anuncio '{tema['tema']}': {e}")
        return 1
    anuncios.tachar(ajustes, tema, trabajo)
    _anuncio_voz_jorge(cfg, ajustes, tema, opciones)
    return 0


def _anuncio_voz_jorge(cfg: dict, ajustes: dict, tema: dict, opciones: set[str]) -> None:
    """2ª versión del anuncio: el mismo guion leído por Jorge (voz es-MX-JorgeNeural), para
    comparar con la voz de siempre. Por defecto solo va a tu Drive (no se publica, para no
    repetir el anuncio en tus redes). [anuncios] version_jorge = "drive" | "publicar" | "no"."""
    import copy
    modo = str(cfg.get("anuncios", {}).get("version_jorge", "drive")).lower().strip()
    if modo in ("no", "", "false", "0") or not tema.get("_guion_escrito"):
        return
    jorge = copy.deepcopy(ajustes)
    v = jorge.setdefault("voz", {})
    v.update(lector="edge", genero="hombre", voz_hombre="es-MX-JorgeNeural-Male", clonar=False, yo_pulir=False)
    tema2 = copy.deepcopy(tema)
    tema2["guion_listo"] = tema.pop("_guion_escrito")
    tema2.pop("_guion_escrito", None)
    tema2["tema"] = f"{tema['tema']} (voz Jorge)"
    salidas2 = set(opciones) if modo == "publicar" else {o for o in opciones if o != "publicar"}
    try:
        hacer_video(jorge, tema2, salidas2)
    except Exception as e:
        logger.warning(f"El anuncio con la voz de Jorge no se pudo hacer (el normal sí quedó): {e}")


def video_horizontal(cfg: dict, args) -> int:
    """El video largo horizontal del día: tu lista (o uno automático), con todo."""
    from fabrica import horizontal
    opciones = set((args.salidas or "descargar").split(",")) | {"descargar"}
    opciones = {o.strip() for o in opciones if o.strip()}
    largo = horizontal.preparar_cfg(cfg)
    trabajo = config.RAIZ / "storage" / "fabrica" / "horizontal"
    tema = horizontal.tema_del_dia(largo, _historial(), trabajo)
    if args.estilo and args.estilo != estilos.ESTILO_AUTOMATICO:
        tema["estilo"] = args.estilo
    if tema.get("voz"):  # "| voz: yo" en la línea del tema
        v = tema["voz"].lower()
        if v.startswith("yo"):
            largo.setdefault("voz", {})["lector"] = "yo"
        elif v in ("mujer", "hombre", "jorge"):
            largo.setdefault("voz", {})["lector"] = ""
            largo["voz"]["genero"] = "mujer" if v == "mujer" else "hombre"
    try:
        hacer_video(largo, tema, opciones)
    except Exception as e:
        logger.exception(f"Falló el video horizontal '{tema['tema']}': {e}")
        return 1
    horizontal.tachar(largo, tema, trabajo)
    return 0


def una_ronda(cfg: dict, args) -> int:
    f = cfg.get("fabrica", {})
    cantidad = args.cantidad or int(f.get("videos_por_ronda", 2))
    estilo = args.estilo or f.get("estilo", estilos.ESTILO_AUTOMATICO)
    opciones = set(args.salidas.split(",")) if args.salidas else set(f.get("salidas", ["descargar"]))
    opciones = {o.strip() for o in opciones if o.strip()} | {"descargar"}
    if opciones - SALIDAS_VALIDAS:
        raise SystemExit(f"Salidas no válidas: {opciones - SALIDAS_VALIDAS}. Usa: {SALIDAS_VALIDAS}")
    if estilo != estilos.ESTILO_AUTOMATICO:
        estilos.obtener(estilo)

    if args.tema:
        from fabrica import pedidos
        temas = [pedidos.preparar(cfg, args.tema, estilo, args.categoria or "")]
    else:
        temas = []
        from fabrica import campana
        de_campana = campana.cuantos_ahora(cfg, _historial())
        if de_campana:
            temas = campana.temas(cfg, campana.activa(cfg), de_campana, _historial())
        if temas:
            pass  # esta ronda es de la campaña (ej. GTA 6)
        elif cfg.get("mezcla", {}).get("activa", True):
            from fabrica import mezcla
            temas = mezcla.temas_de_la_ronda(cfg, cantidad, _historial(), estilo)
        else:
            candidatos = tendencias.recolectar(cfg)
            if not candidatos:
                logger.error("No se pudieron leer las tendencias (¿sin internet?)")
                return 1
            recientes = [e["tema"] for e in _historial()]
            temas = tendencias.elegir_temas(cfg, candidatos, cantidad, recientes, estilo)
        if not temas:
            logger.error("No se encontró ningún tema nuevo")
            return 1
        for t in temas:
            t["automatico"] = True
        if estilo == estilos.ESTILO_AUTOMATICO:
            variar_estilos(temas, _historial())

    if args.detalles:
        for t in temas:
            t["obligatorio"] = args.detalles
    for t in temas:
        logger.info(f"Tema elegido: {t['tema']} [{t['categoria']} / {t['estilo']}] — {t['por_que']}")
    if args.solo_tendencias:
        return 0

    fallos = 0
    for tema in temas:
        try:
            hacer_video(cfg, tema, opciones)
        except Exception as e:
            fallos += 1
            logger.exception(f"Falló el video '{tema['tema']}': {e}")
    logger.info(f"Ronda terminada: {len(temas) - fallos} videos listos, {fallos} fallidos")
    return 1 if fallos == len(temas) else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m fabrica", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cantidad", type=int, help="videos por ronda")
    p.add_argument("--estilo", help="auto o uno de: " + ", ".join(estilos.ESTILOS))
    p.add_argument("--tema", help="tema, pedido libre o link (YouTube, TikTok, noticia) en vez de tendencias")
    p.add_argument("--categoria", help="categoría del tema manual")
    p.add_argument("--detalles", help="datos que SÍ tienen que salir o decirse en el video")
    p.add_argument("--salidas", help="combinación de: descargar,drive,publicar")
    p.add_argument("--voz", choices=["hombre", "mujer", "yo", "yo-sin-modelo"],
                   help="voz de Edge (por defecto hombre) o 'yo': una IA lee imitando tus grabaciones")
    p.add_argument("--clonar-voz", choices=["si", "no"], help="convertir la voz a tu voz (StudioVoz)")
    p.add_argument("--texto-marca", help='texto que va como logo si no hay marca/logo.png (ej. "@MiCanal")')
    p.add_argument("--duracion", help="duración: 1, 1:30, 2, 2:30 o 3 (minutos)")
    p.add_argument("--logo-link", help="link a tu logo PNG (Google Drive compartido o directo)")
    p.add_argument("--posicion-logo", help="arriba_izquierda, arriba_centro, arriba_derecha, ...")
    p.add_argument("--modelo-voz-link", help="link a tu modelo de voz (.pth/.index o .zip) o su nombre en StudioVoz")
    p.add_argument("--avatar", help="no, intro y cierre, esquina, dividida o mixto")
    p.add_argument("--probar-logo", action="store_true", help="crear imagen de prueba del logo y salir")
    p.add_argument("--anuncio", action="store_true",
                   help="hacer el anuncio del día de la mueblería (carpeta 'muebleria anuncios')")
    p.add_argument("--horizontal", action="store_true",
                   help="hacer el video largo horizontal del día (tu lista 'videos horizontales info')")
    p.add_argument("--publicar-mejor", action="store_true",
                   help="al terminar, publicar el automático con mejor nota de las últimas 24 horas")
    p.add_argument("--solo-tendencias", action="store_true", help="solo mostrar temas elegidos")
    p.add_argument("--solo-cerebro", action="store_true",
                   help="solo atender las órdenes del cerebro HYAKIAERA (cuando él despierta a la fábrica)")
    p.add_argument("--repetir-cada", type=float, metavar="HORAS", help="modo PC: repetir cada N horas")
    p.add_argument("--estilos", action="store_true", help="listar estilos y salir")
    p.add_argument("--config", type=Path, help="archivo de perillas (por defecto fabrica.toml)")
    args = p.parse_args(argv)
    if not args.estilos:
        try:
            from fabrica import youtube_canal2
            youtube_canal2.revisar()
        except Exception:
            pass
        try:  # cerebro HYAKIAERA: avisa, muestra las conexiones y hace lo que el cerebro pida
            from fabrica import cerebro
            cerebro.iniciar()
        except Exception:
            pass
    if args.solo_cerebro:  # el cerebro despertó a la fábrica: sus órdenes ya se atendieron al iniciar
        logger.info("Corrida para el cerebro HYAKIAERA: órdenes atendidas")
        return 0

    if args.estilos:
        for clave, e in estilos.ESTILOS.items():
            print(f"{clave:16} {e.nombre} — {e.descripcion}")
        return 0

    def cargar_cfg():
        cfg = config.cargar(args.config)
        if args.clonar_voz:
            cfg.setdefault("voz", {})["clonar"] = args.clonar_voz == "si"
        if args.voz in ("yo", "yo-sin-modelo"):
            cfg.setdefault("voz", {})["lector"] = "yo"
            if args.voz == "yo-sin-modelo":
                cfg["voz"]["yo_pulir"] = False
        elif args.voz:
            cfg.setdefault("voz", {})["genero"] = args.voz
        if args.avatar:
            cfg.setdefault("avatar", {})["modo"] = args.avatar
        if args.texto_marca:
            cfg.setdefault("logo", {})["texto"] = args.texto_marca
        if args.logo_link:
            cfg.setdefault("logo", {})["link"] = args.logo_link
        if args.posicion_logo:
            cfg.setdefault("logo", {})["posicion"] = args.posicion_logo
        if args.modelo_voz_link:
            # Un link descarga el modelo; un nombre usa ese modelo de StudioVoz en tu Drive.
            clave = "link_modelo" if args.modelo_voz_link.startswith("http") else "modelo"
            cfg.setdefault("voz", {})[clave] = args.modelo_voz_link
            if args.clonar_voz != "no":
                cfg["voz"]["clonar"] = True
        if args.duracion:
            cfg.setdefault("guion", {})["duracion_segundos"] = segundos(args.duracion)
        return cfg

    cfg = cargar_cfg()
    logger.info("Claves encontradas → " + config.resumen_claves())
    video.preparar_logo(cfg)
    if args.probar_logo:
        from fabrica import vista_logo
        ruta = vista_logo.generar(cfg, config.RAIZ / "salida" / "prueba-logo.jpg")
        logger.success(f"Imagen de prueba lista: {ruta}")
        return 0
    if args.horizontal:
        return video_horizontal(cfg, args)
    if args.anuncio:
        return video_anuncio(cfg, args)
    while True:
        codigo = una_ronda(cfg, args)
        if args.publicar_mejor:
            from fabrica import mejor_del_dia
            try:
                mejor_del_dia.publicar(cfg, _historial(), _guardar_historial)
            except Exception as e:
                logger.exception(f"Mejor del día: falló la publicación: {e}")
        if not args.repetir_cada:
            return codigo
        logger.info(f"Esperando {args.repetir_cada} horas para la próxima ronda (Ctrl+C para parar)")
        time.sleep(args.repetir_cada * 3600)
        cfg = cargar_cfg()


if __name__ == "__main__":
    sys.exit(main())
