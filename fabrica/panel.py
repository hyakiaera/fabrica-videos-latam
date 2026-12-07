"""Panel de la fábrica en tu PC: puntos de color de cada conexión y casillas del cerebro HYAKIAERA.

Se abre con panel-fabrica.bat (Windows) o panel-fabrica.sh. Lo que escribes en las casillas se
guarda SOLO en el archivo .env de tu PC (nunca se sube a GitHub). En GitHub, las mismas casillas
son Secrets/Variables con los mismos nombres (FABRICA.md, sección 24).
"""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import streamlit as st  # noqa: E402

from fabrica import cerebro  # noqa: E402

ENV = RAIZ / ".env"
CASILLAS = [
    ("HYAKIAERA_URL", "Dirección del cerebro (principal)", "http://localhost:8790", False),
    ("HYAKIAERA_URL_RESPALDO", "Dirección de respaldo (si la principal no responde)", "https://...", False),
    ("HYAKIAERA_INVITACION", "Código de invitación", "inv_...", True),
    ("HYAKIAERA_INSTANCIA", "Nombre de esta PC (si la fábrica está en varias)", "PC-CASA", False),
]


def leer_env() -> dict:
    valores = {}
    if ENV.exists():
        for linea in ENV.read_text(encoding="utf-8").splitlines():
            if "=" in linea and not linea.strip().startswith("#"):
                k, v = linea.split("=", 1)
                valores[k.strip()] = v.strip().strip('"').strip("'")
    return valores


def guardar_env(nuevos: dict) -> None:
    """Cambia solo esas líneas del .env; lo demás queda igual."""
    lineas = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    pendientes = dict(nuevos)
    for i, linea in enumerate(lineas):
        clave = linea.split("=", 1)[0].strip()
        if "=" in linea and clave in pendientes:
            lineas[i] = f"{clave}={pendientes.pop(clave)}"
    lineas += [f"{k}={v}" for k, v in pendientes.items()]
    ENV.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def punto_cerebro(valores: dict) -> tuple[str, str]:
    url = valores.get("HYAKIAERA_URL") or valores.get("HYAKIAERA_URL_RESPALDO")
    if not url:
        return "gris", "Sin cerebro HYAKIAERA (la fábrica trabaja sola)"
    vivo = any(cerebro._responde(u) for u in (valores.get("HYAKIAERA_URL"), valores.get("HYAKIAERA_URL_RESPALDO")) if u)
    clave = (cerebro.ESTADO_DIR / "clave.txt")
    pendiente = (cerebro.ESTADO_DIR / "solicitud.json")
    if not vivo:
        return "rojo", "El cerebro no responde (la fábrica sigue trabajando)"
    if clave.exists() and clave.read_text(encoding="utf-8").strip():
        return "verde", "Conectada al cerebro HYAKIAERA"
    if pendiente.exists() and pendiente.read_text(encoding="utf-8").strip():
        return "amarillo", "Esperando que apruebes la conexión en el panel del cerebro"
    return "gris", "Conectando con el cerebro HYAKIAERA… (arranca la fábrica)"


st.set_page_config(page_title="Fábrica de Videos", page_icon="🎬", layout="centered")
st.title("🎬 Fábrica de Videos")


@st.fragment(run_every=30)
def puntos():
    valores = leer_env()
    color, texto = punto_cerebro(valores)
    st.markdown(f"### {cerebro.PUNTOS[color]} {texto}")
    if cerebro.CONEXIONES_JSON.exists():
        datos = json.loads(cerebro.CONEXIONES_JSON.read_text(encoding="utf-8"))
        st.caption(f"Conexiones en la última corrida ({datos.get('fecha', '')}):")
        for clave, v in datos.get("conexiones", {}).items():
            if clave != "cerebro":
                st.markdown(f"{cerebro.PUNTOS.get(v['color'], '⚪')} {v['texto']}")
    else:
        st.caption("Todavía no hay corridas en esta PC. Usa «Revisar conexiones ahora».")


puntos()

if st.button("Revisar conexiones ahora (no publica nada)"):
    with st.spinner("Revisando…"):
        cerebro.revisar_conexiones()
        cerebro.escribir_conexiones()
    st.rerun()

st.divider()
st.subheader("⚙️ Ajustes del cerebro HYAKIAERA")
st.caption("Se guardan solo en tu PC (archivo .env). Déjalas vacías y la fábrica trabaja sola, igual que siempre.")
actuales = leer_env()
with st.form("ajustes"):
    nuevos = {}
    for clave, etiqueta, ejemplo, secreta in CASILLAS:
        nuevos[clave] = st.text_input(etiqueta, value=actuales.get(clave, ""), placeholder=ejemplo,
                                      type="password" if secreta else "default").strip()
    if st.form_submit_button("Guardar"):
        guardar_env(nuevos)
        st.success("Guardado. La próxima vez que arranque la fábrica se conecta con estos datos.")
