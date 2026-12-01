"""El texto que acompaña cada publicación, igual en todas tus redes:

    Título

    @DESVERGUEOFFICIAL
    Descripción

    #hashtags (los que acepta cada red)

Sin la ficha técnica del video y sin el crédito de la música (ese va escrito DENTRO del video,
en los últimos segundos, como permite la licencia CC BY).
Tu usuario se cambia con la variable de GitHub MARCA_USUARIO.
"""
import os

USUARIO = "@DESVERGUEOFFICIAL"

# Cuántos hashtags por red: Instagram máximo 5; YouTube ignora TODOS si pasan de 15 y muestra
# los 3 primeros arriba del título; en Facebook y Threads pocos funcionan mejor; X tiene 280 letras.
HASHTAGS = {"instagram": 5, "youtube": 8, "facebook": 8, "threads": 5, "x": 2}


def usuario() -> str:
    u = (os.environ.get("MARCA_USUARIO", "") or USUARIO).strip()
    return u if u.startswith("@") else f"@{u}"


def titulo_youtube(titulo: str) -> str:
    titulo = (titulo or "Video").strip()
    if len(titulo) > 100:
        titulo = titulo[:100].rsplit(" ", 1)[0].rstrip(" ,.:;-")
    return titulo


def hashtags(datos: dict, red: str = "youtube") -> list[str]:
    unicos, vistos = [], set()
    for h in datos.get("hashtags", []) or []:
        h = str(h).strip().replace(" ", "")
        if not h:
            continue
        h = h if h.startswith("#") else f"#{h}"
        if h.lower() not in vistos:
            vistos.add(h.lower())
            unicos.append(h)
    return unicos[:HASHTAGS.get(red, 8)]


def texto(datos: dict, red: str = "youtube") -> str:
    """Título + tu @ + descripción + hashtags de esa red."""
    titulo = (datos.get("titulo") or "").strip()
    descripcion = (datos.get("descripcion") or "").strip()
    partes = [titulo] if titulo else []
    cuerpo = usuario() + (f"\n{descripcion}" if descripcion else "")
    partes.append(cuerpo)
    etiquetas = hashtags(datos, red)
    if etiquetas:
        partes.append(" ".join(etiquetas))
    final = "\n\n".join(partes)
    if red == "x" and len(final) > 280:  # X: título, tu @ y 2 hashtags
        final = f"{titulo[:200]}\n\n{usuario()}\n{' '.join(etiquetas)}"[:280]
    return final[:4900]


def credito_en_pantalla(credito: str) -> str:
    """El crédito de la música, corto, para escribirlo dentro del video."""
    texto_credito = (credito or "").split(": http")[0].split(" https://")[0].strip().rstrip(",")
    texto_credito = texto_credito.replace(", licencia CC BY 4.0", " · CC BY 4.0")
    return texto_credito
