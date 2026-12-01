"""Junta los archivos de estado/ de esta corrida con los que otra corrida ya guardó en GitHub
(cuando dos corridas terminan casi juntas). Así nunca se pierde el historial por un choque.

Uso (en GitHub Actions):  python -m fabrica.fusionar_estado origin/main archivo1.json archivo2.json ...
"""
import json
import subprocess
import sys


def _clave(x):
    if isinstance(x, dict):
        return json.dumps({k: x.get(k) for k in ("numero", "fecha", "tema", "clave", "id")}, sort_keys=True, ensure_ascii=False)
    return json.dumps(x, sort_keys=True, ensure_ascii=False)


def fusionar(remoto, local):
    """Lo de las dos versiones. En lo que se repite, manda lo de esta corrida (local)."""
    if isinstance(remoto, dict) and isinstance(local, dict):
        junto = dict(remoto)
        for k, v in local.items():
            junto[k] = fusionar(remoto[k], v) if k in remoto else v
        return junto
    if isinstance(remoto, list) and isinstance(local, list):
        locales = {_clave(x): x for x in local}
        junto, vistas = [], set()
        for x in remoto:
            c = _clave(x)
            nuevo = locales.get(c, x)
            if isinstance(x, dict) and isinstance(nuevo, dict) and nuevo is not x:
                nuevo = {**x, **nuevo}
                if x.get("publicado") or x.get("publicado_mejor"):  # lo publicado nunca se "despublica"
                    nuevo["publicado"] = True
                    nuevo["publicado_mejor"] = nuevo.get("publicado_mejor") or x.get("publicado_mejor")
            junto.append(nuevo)
            vistas.add(c)
        junto += [x for x in local if _clave(x) not in vistas]
        if junto and all(isinstance(x, dict) and "fecha" in x for x in junto):
            junto.sort(key=lambda x: str(x.get("fecha", "")))
        return junto
    return local


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    rama, archivos = argv[0], argv[1:]
    for ruta in archivos:
        if not ruta.endswith(".json"):
            continue
        try:
            remoto = json.loads(subprocess.run(["git", "show", f"{rama}:{ruta}"], capture_output=True,
                                               text=True, check=True).stdout)
        except Exception:
            continue  # no existe allá todavía: queda el de esta corrida
        try:
            with open(ruta, encoding="utf-8") as f:
                local = json.load(f)
        except Exception:
            local = remoto
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(fusionar(remoto, local), f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
