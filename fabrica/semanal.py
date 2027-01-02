"""Informe de cada semana: qué funcionó en cada canal y en cada red, para decidir qué hacer más.

Se hace solo, una vez por semana (en la primera corrida después de 7 días), y queda en:
  - estado/informe_semanal.txt (GitHub)
  - Drive: Fabrica de Videos/Informes/Informes semanales/informe AAAA-MM-DD.txt (uno por semana, para comparar)

YouTube (tus dos canales): con la clave YOUTUBE_API_KEY.
Facebook e Instagram: cuando tu API ViralFinder tenga GET /stats (docs/pedido_para_viralfinder.md);
mientras no lo tenga, el informe lo dice y sigue con YouTube.
"""
import json
from datetime import date, timedelta

from loguru import logger

from fabrica.config import RAIZ

ESTADO = RAIZ / "estado" / "semanal.json"
INFORME = RAIZ / "estado" / "informe_semanal.txt"


def toca(hoy: date | None = None) -> bool:
    hoy = hoy or date.today()
    try:
        ultimo = date.fromisoformat(json.loads(ESTADO.read_text())["fecha"])
    except Exception:
        return True
    return (hoy - ultimo).days >= 7


def _grupo(video: dict, historial: list[dict]) -> dict:
    from fabrica.mezcla import parecido
    mejor = max(historial, key=lambda e: parecido(video["titulo"], e.get("titulo", "")), default=None)
    if mejor and parecido(video["titulo"], mejor.get("titulo", "")) >= 0.6:
        return {"categoria": mejor.get("mezcla") or mejor.get("categoria") or "", "estilo": mejor.get("estilo") or "",
                "tipo": mejor.get("tipo_video") or ""}
    return {}


def _promedio(vistas: list[int]) -> float:
    return sum(vistas) / len(vistas) if vistas else 0


def seccion_youtube(nombre: str, videos: list[dict], historial: list[dict], hoy: date | None = None) -> list[str]:
    hoy = hoy or date.today()
    semana = [v for v in videos if date.fromisoformat(v["fecha"]) > hoy - timedelta(days=7)]
    anterior = [v for v in videos if hoy - timedelta(days=14) < date.fromisoformat(v["fecha"]) <= hoy - timedelta(days=7)]
    mes = [v for v in videos if date.fromisoformat(v["fecha"]) > hoy - timedelta(days=28)]
    p1, p0 = _promedio([v["vistas"] for v in semana]), _promedio([v["vistas"] for v in anterior])
    lineas = [f"▶ {nombre}",
              f"  Esta semana: {len(semana)} videos, promedio {p1:.0f} vistas"
              + (f" (semana anterior: {len(anterior)} videos, promedio {p0:.0f})" if anterior else "")]
    if p0 and semana:
        cambio = (p1 - p0) / p0 * 100
        lineas.append(f"  {'⬆ Mejoró' if cambio >= 0 else '⬇ Bajó'} {abs(cambio):.0f}% "
                      "(ojo: los videos nuevos todavía están juntando vistas)")
    for v in sorted(semana, key=lambda v: -v["vistas"])[:3]:
        lineas.append(f"  🏆 {v['vistas']} vistas · {v['titulo'][:70]}")
    if mes:
        grupos: dict[str, dict[str, list[int]]] = {"categoria": {}, "estilo": {}, "tipo": {}}
        for v in mes:
            for clave, valor in _grupo(v, historial).items():
                if valor:
                    grupos[clave].setdefault(valor, []).append(v["vistas"])
        for clave, titulo in (("categoria", "Temas"), ("estilo", "Estilos"), ("tipo", "Formato")):
            if grupos[clave]:
                orden = sorted(grupos[clave].items(), key=lambda kv: -_promedio(kv[1]))
                lineas.append(f"  {titulo} (últimas 4 semanas, promedio de vistas): "
                              + " · ".join(f"{k} {_promedio(x):.0f} ({len(x)})" for k, x in orden))
    return lineas


def seccion_redes(dias: int = 7) -> list[str]:
    """Facebook e Instagram desde tu API ViralFinder (si ya tiene /stats)."""
    from fabrica import viralfinder
    if not viralfinder.activa():
        return ["▶ Facebook e Instagram: falta la clave de tu API ViralFinder."]
    import requests
    try:
        viralfinder.despertar()
        r = requests.get(f"{viralfinder.BASE}/stats", params={"days": dias}, timeout=120,
                         headers=viralfinder._cabeceras())
        if r.status_code == 404:
            raise RuntimeError("tu API todavía no tiene /stats (pégale a Replit docs/pedido_para_viralfinder.md)")
        r.raise_for_status()
        clips = r.json().get("clips", [])
    except Exception as e:
        return [f"▶ Facebook e Instagram: aún sin datos — {e}"]
    lineas = []
    for red, nombre in (("facebook", "Facebook"), ("instagram", "Instagram"), ("youtube", "YouTube (por tu API)")):
        datos = [(c.get("title", ""), c[red]) for c in clips if isinstance(c.get(red), dict)]
        if not datos:
            continue
        vistas = [d.get("views") or 0 for _, d in datos]
        lineas.append(f"▶ {nombre}: {len(datos)} videos, promedio {_promedio(vistas):.0f} vistas")
        for titulo, d in sorted(datos, key=lambda x: -(x[1].get("views") or 0))[:3]:
            extra = d.get("avg_watch_time_s") or d.get("avg_view_duration_s")
            lineas.append(f"  🏆 {d.get('views') or 0} vistas"
                          + (f" · {extra:.0f} s vistos en promedio" if extra else "") + f" · {titulo[:70]}")
    return lineas or ["▶ Facebook e Instagram: tu API no devolvió videos de esta semana."]


def hacer(cfg: dict, historial: list[dict], canales: list[tuple[str, list[dict]]]) -> str | None:
    """canales = [(nombre, videos)] ya leídos de YouTube. Solo trabaja si pasó una semana."""
    if not toca():
        return None
    hoy = date.today()
    lineas = [f"INFORME DE LA SEMANA — {hoy.strftime('%d/%m/%Y')}", ""]
    for nombre, videos in canales:
        lineas += seccion_youtube(nombre, videos, historial, hoy) + [""]
    lineas += seccion_redes() + [""]
    lineas.append("Cómo usarlo: haz más de los temas, estilos y formatos de arriba en cada lista, "
                  "y compara con el informe de la semana pasada (en Drive, carpeta «Informes/Informes semanales»).")
    texto = "\n".join(lineas)
    INFORME.parent.mkdir(parents=True, exist_ok=True)
    INFORME.write_text(texto + "\n", encoding="utf-8")
    ESTADO.write_text(json.dumps({"fecha": hoy.isoformat()}))
    logger.info("Informe semanal:\n" + texto)
    import shutil
    import subprocess
    if shutil.which("rclone"):
        d = cfg.get("drive", {})
        subprocess.run(["rclone", "copyto", str(INFORME),
                        f"{d.get('remoto', 'drive')}:{d.get('carpeta', 'Fabrica de Videos')}/Informes/Informes semanales/"
                        f"informe {hoy.isoformat()}.txt"], capture_output=True, timeout=120)
    return texto
