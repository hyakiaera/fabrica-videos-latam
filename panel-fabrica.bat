@echo off
REM Panel de la fabrica: puntos de conexion y ajustes del cerebro HYAKIAERA.
REM Doble clic: se abre en tu navegador. Cierra esta ventana para apagarlo.
cd /d "%~dp0"
if not exist .venv (
  echo Primero abre iniciar-fabrica.bat una vez para instalar todo.
  pause
  exit /b 1
)
.venv\Scripts\python -m streamlit run fabrica\panel.py --server.headless false --browser.gatherUsageStats false
pause
