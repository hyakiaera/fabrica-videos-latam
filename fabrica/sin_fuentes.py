"""Quita del guion todo lo que diga de dónde salió la noticia: «según ESPN», «informó el diario…»,
«(EFE)», «medios locales reportan…», direcciones web y «Fuente: …». El dueño no quiere que el
narrador mencione la fuente. (Misma idea que el limpiador de HYAKIAERA Deportes, del dueño.)"""
import html
import re

_URL = re.compile(r"(https?://|www\.)\S+?(?=[.,;:!?)\]]*(\s|$))", re.I)
_DOMINIO = re.compile(r"\b[\w-]+(\.[\w-]+)*\.(com|net|org|mx|es|ar|co|cl|pe|us|tv|info|io|news|deportes|uk|br|ve|ec|uy)(\.[a-z]{2})?\b(/\S*)?",
                      re.I)
_FUENTE = re.compile(r"\b(fuentes?|source|vía|via|con información de|información de)\s*:\s*[^.\n]*\.?", re.I)
_SEGUN_VACIO = re.compile(r",?\s*\b(según|de acuerdo con|vía)\s*(el diario|el portal|el medio|el sitio)?\s*(?=[.,;:]|$)", re.I | re.M)


# Medios conocidos (solo se quitan cuando van como «quién lo reportó», nunca palabras sueltas como «marca un gol»)
MEDIOS = ("Bloomberg", "CNBC", "Business Insider", "The New York Times", "New York Times", "The Washington Post", "Washington Post",
          "The Guardian", "Financial Times", "Wall Street Journal", "El Heraldo", "La Prensa Gráfica", "El Diario de Hoy",
          "Noticias Telemundo", "Univision Noticias", "Euronews", "DW", "France 24", "RT", "Sputnik", "TechCrunch", "The Verge",
          "Wired", "Engadget", "Xataka", "Hipertextual", "Genbeta", "El Mundo", "ABC", "La Vanguardia", "20 Minutos",
          "El Comercio", "El Tiempo", "Semana", "Página 12", "La Tercera", "Emol", "El Observador", "Prensa Libre", "La Razón",
          "NPR", "Fox News", "MSN", "Google News", "Google Noticias", "Bing News", "ESPN", "ESPN Deportes", "Fox Sports", "FOX Sports", "TUDN", "Televisa", "TV Azteca", "Azteca Deportes", "Récord",
          "Record", "Mediotiempo", "Medio Tiempo", "Diario Marca", "Marca", "Diario AS", "AS", "Olé", "Ole", "Goal", "The Athletic",
          "Reuters", "EFE", "AP", "AFP", "Europa Press", "Notimex", "Infobae", "Milenio", "El Universal", "Excélsior", "Excelsior",
          "Yahoo Sports", "Yahoo", "CNN", "BBC", "Sky Sports", "Bleacher Report", "Sports Illustrated", "Univision", "Univisión",
          "Telemundo", "Claro Sports", "DAZN", "Sporting News", "Mundo Deportivo", "Sport", "El País", "La Jornada", "Proceso",
          "La Nación", "Clarín", "TyC Sports", "Transfermarkt", "Fichajes", "Bolavip", "Sopitas", "Debate", "El Financiero",
          "Forbes", "CBS Sports", "NBC Sports", "The Athletic", "ESPN FC", "Al Día", "As México", "Publimetro", "Excelsior",
          "W Deportes", "Imagen TV", "Canal 5", "Fichajes.net", "Relevo", "Cadena SER", "COPE", "Onda Cero", "RAC1", "La Afición",
          "Futbol Total", "Soy Fútbol", "Diario Olé", "Liga MX oficial", "MLB.com", "NBA.com", "NFL.com", "Yahoo Deportes")
_N_MEDIO = "(?:" + "|".join(re.escape(m) for m in sorted(set(MEDIOS), key=len, reverse=True)) + r")\b"
_SUST = (r"(?:el |la |los |las |un |una )?(?:diario|peri[oó]dico|portal|medio|medios|cadena|sitio|agencia|reporte|informe|"
         r"periodista|reportero|reportera|cronista|columnista|televisora|revista|programa|canal|cuenta|prensa|rotativo|"
         r"publicaci[oó]n|nota|corresponsal|insider|analista|fuente|fuentes)(?:\s+(?:de|del|deportiv[oa]s?|local(?:es)?|"
         r"cercan[oa]s?|espa[nñ]ol[a]?|argentin[oa]|mexican[oa]|estadounidense|ingl[eé]s|italian[oa]|brit[aá]nic[oa]|"
         r"especializad[oa]s?|oficial|internacional(?:es)?))*")
_NOMBRE = r"(?:\s*[«\"]?[A-ZÁÉÍÓÚÑ][\w&'-]*(?:\.[\w&'-]+)*(?:\s+(?:de\s+|del\s+|la\s+)?[A-ZÁÉÍÓÚÑ0-9][\w&'-]*(?:\.[\w&'-]+)*){0,4}[»\"]?)?"
_VERBO = (r"(?:inform[oó]|report[oó]|public[oó]|revel[oó]|adelant[oó]|confirm[oó]|dio a conocer|detall[oó]|asegur[oó]|"
          r"señal[oó]|indic[oó]|apunt[oó]|explic[oó]|inform[aó]|report[aó]|public[aó]|revel[aó]|adelant[aó]|asegur[aó]|"
          r"señal[aó]|indic[aó]|consign[oó]|recog[ií]o|destac[oó]|difundi[oó])")
_ATRIB = [
    # «Según ESPN, …», «Según el diario Récord, …», «De acuerdo con información de TUDN, …», «Según medios locales, …»
    re.compile(r"\b(?:seg[uú]n|de acuerdo (?:con|a)|conforme a|citando a|cita(?:ndo)? de)\s+(?:(?:lo )?(?:que )?" + _VERBO + r"\s+)?"
               r"(?:la informaci[oó]n de\s+|informaci[oó]n de\s+|un reporte de\s+|el reporte de\s+|reportes de\s+|lo publicado por\s+)?"
               r"(?:" + _SUST + _NOMBRE + "|" + _N_MEDIO + r")\s*,?\s*", re.I),
    # «…, informó ESPN.», «…, reportó el diario Marca.», «…, según publicó TUDN.»
    re.compile(r",?\s*(?:seg[uú]n\s+)?(?:lo\s+)?" + _VERBO + r"\s+(?:en exclusiva\s+)?(?:" + _SUST + _NOMBRE + "|" + _N_MEDIO + r")(?=\s*[.;:!?]|\s*$)",
               re.I | re.M),
    # «…en entrevista con ESPN», «…en declaraciones a TUDN», «…a través de Fox Sports»
    re.compile(r"\s+(?:en (?:una )?(?:entrevista|declaraciones|charla|conversaci[oó]n) (?:con|a|para)|a trav[eé]s de|en exclusiva para|"
               r"de acuerdo con|para el diario|para la cadena|para el portal|reportado por|publicado por|informado por|citado por)\s+"
               r"(?:" + _N_MEDIO + "|" + _SUST + _NOMBRE + r")", re.I),
    # «(EFE)», «(AP) —», «ESPN.- », «Redacción ESPN», «Por: Juan Pérez»
    re.compile(r"\(\s*" + _N_MEDIO + r"\s*\)\s*[-–—.]*\s*"),
    re.compile(r"^\s*(?:" + _N_MEDIO + r")\s*[.,]?\s*[-–—]+\s*", re.M),
    re.compile(r"(?im)^\s*(?:por|redacci[oó]n|escrito por|autor|cr[eé]ditos?|foto|fotos|imagen)\s*:?[^\n.]{0,60}(?:\n|$)"),
    re.compile(r"\b(?:informa|reporta|publica|revela|adelanta)\s+(?:" + _N_MEDIO + r")\s+(?:que\s+)?", re.I),
    # «medios locales/españoles reportan que …» → «…»
    re.compile(r"\b(?:varios |algunos )?(?:medios|reportes|reportes de prensa|fuentes cercanas(?: al club| al jugador)?)\s+(?:locales\s+|españoles\s+|"
               r"argentinos\s+|mexicanos\s+|internacionales\s+)?(?:" + _VERBO + r"|reportan|informan|aseguran|señalan|apuntan|indican)\s+(?:que\s+)?", re.I),
]


def _mayuscula_tras_punto(t: str) -> str:
    return re.sub(r"(^|[.!?]\s+|\n)([a-záéíóúñ])", lambda m: m.group(1) + m.group(2).upper(), t)


def sin_atribucion(texto: str) -> str:
    """Quita «según ESPN», «informó el diario Récord», «en entrevista con TUDN»… (el narrador nunca dice de quién es el reporte)."""
    t = texto or ""
    for r in _ATRIB:
        t = r.sub(lambda m: " " if m.group(0)[:1].isspace() else "", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"\s+([.,;:!?])", r"\1", t)
    t = re.sub(r"([.,;:!?]){2,}", lambda m: m.group(0)[-1] if m.group(0)[-1] in ".!?" else m.group(0)[0], t)
    t = re.sub(r"(^|\n)\s*[,;:]\s*", r"\1", t)
    return _mayuscula_tras_punto(t)


def sin_fuentes(texto: str, fuentes: list | tuple = ()) -> str:
    if not texto:
        return ""
    t = html.unescape(texto)
    t = t.replace("\xa0", " ")
    t = _FUENTE.sub("", t)
    t = _URL.sub("", t)
    t = _DOMINIO.sub("", t)
    t = _SEGUN_VACIO.sub("", t)
    t = sin_atribucion(t)
    for f in fuentes:
        f = (f or "").strip()
        if len(f) > 2:
            t = re.sub(r"\s*[-–—|·]\s*" + re.escape(f) + r"\s*$", "", t, flags=re.M)  # «Titular - ESPN»
            t = re.sub(r"\s+" + re.escape(f) + r"\s*$", "", t, flags=re.M)  # «...ganó Yahoo Sports»
            t = re.sub(r"\s{2,}" + re.escape(f) + r"\b", " ", t)
    t = re.sub(r"\(\s*\)|\[\s*\]", "", t)
    t = re.sub(r"\s*[-–—|·:]+\s*(?=[.!?]?\s*$)", "", t, flags=re.M)  # guion suelto al final («Titular -»)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"\s+([.,;:!?])", r"\1", t)
    return "\n".join(l.strip() for l in t.split("\n")).strip()


def limpiar_datos(datos: dict, fuentes: list | tuple = ()) -> None:
    """Limpia guion, textos de escenas, título y descripción (en el mismo diccionario)."""
    medios = []
    for f in fuentes or ():
        if isinstance(f, (list, tuple)) and len(f) > 1 and isinstance(f[1], str):
            medios.append(f[1])
        elif isinstance(f, str):
            medios.append(f)
    for clave in ("guion", "titulo", "descripcion"):
        if isinstance(datos.get(clave), str) and datos[clave].strip():
            limpio = sin_fuentes(datos[clave], medios)
            if limpio:
                datos[clave] = limpio
    for e in datos.get("escenas", []) or []:
        if isinstance(e, dict) and isinstance(e.get("texto"), str) and e["texto"].strip():
            limpio = sin_fuentes(e["texto"], medios)
            if limpio:
                e["texto"] = limpio
