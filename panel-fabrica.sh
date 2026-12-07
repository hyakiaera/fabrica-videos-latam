#!/usr/bin/env bash
# Panel de la fábrica: puntos de conexión y ajustes del cerebro HYAKIAERA.
cd "$(dirname "$0")"
[ -d .venv ] || { echo "Primero abre iniciar-fabrica.sh una vez para instalar todo."; exit 1; }
.venv/bin/python -m streamlit run fabrica/panel.py --browser.gatherUsageStats false
