"""Guardar y abrir diagramas en CSV (Python puro, sin Qt).

Un solo CSV, una fila por elemento (se abre bien en Excel / LibreOffice):

  record,id,kind,name,x,y,rotation,value,params,source,target,sign,waypoints
  format,DSSIM-diagram,1,...                      <- identifica el archivo y su versión
  settings,...,params = ajustes de simulación (JSON)
  block,<id>,<tipo>,<nombre>,<x>,<y>,<giro 0-3>,<valor entero>,<params JSON>
  arrow,...,<id origen>,<id destino>,<+1/-1>,<x:y;x:y;…>   <- articulaciones
"""
import csv
import json
from typing import Optional

from .signal_graph import MAX_VALUE, RULES, default_params

FORMAT = "DSSIM-diagram"
VERSION = 1
COLUMNS = ["record", "id", "kind", "name", "x", "y", "rotation", "value", "params",
           "source", "target", "sign", "waypoints"]


class ProjectFileError(Exception):
    """El archivo no es un diagrama válido (el mensaje se muestra al usuario)."""


def write_csv(path: str, blocks: list, arrows: list, settings: dict, variables: Optional[dict] = None) -> None:
    """blocks: dicts {id, kind, name, x, y, rotation, value, params}; arrows: {source, target, sign, waypoints}."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig: Excel respeta los acentos
        out = csv.writer(f)
        out.writerow(COLUMNS)
        out.writerow(["format", FORMAT, VERSION])
        out.writerow(["settings"] + [""] * 7 + [json.dumps(settings)])
        out.writerow(["variables"] + [""] * 7 + [json.dumps(variables or {})])
        for b in blocks:
            out.writerow(["block", b["id"], b["kind"], b["name"], repr(b["x"]), repr(b["y"]), b["rotation"],
                          "" if b["value"] is None else b["value"],
                          "" if b["params"] is None else json.dumps(b["params"])])
        for a in arrows:
            wps = ";".join(f"{x!r}:{y!r}" for x, y in a["waypoints"])
            out.writerow(["arrow"] + [""] * 8 + [a["source"], a["target"], a["sign"], wps])


def _clean_params(kind: str, raw: dict) -> Optional[dict]:
    """Parámetros del archivo + valores por defecto para lo que falte o sea inválido."""
    params = default_params(kind)
    if params is None:
        return None
    for f in RULES[kind].fields:
        if f.key not in raw:
            continue
        value = raw[f.key]
        if f.choices:
            if value in dict(f.choices):
                params[f.key] = value
        elif f.is_text:
            if str(value).strip():
                params[f.key] = str(value).strip()
        else:
            try:
                params[f.key] = min(max(float(value), f.lo), f.hi)
            except (TypeError, ValueError):
                pass
    return params


def read_csv(path: str) -> tuple[list, list, dict, dict]:
    """Devuelve (bloques, flechas, ajustes, parámetros). Lanza ProjectFileError si el archivo no es válido."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise ProjectFileError(f"No se pudo leer el archivo:\n{error}")
    if not rows or rows[0].get("record") != "format" or rows[0].get("id") != FORMAT:
        raise ProjectFileError("El archivo no es un diagrama de esta aplicación (falta la fila «format»).")
    try:
        version = int(rows[0].get("kind") or 0)
    except ValueError:
        version = 0
    if version != VERSION:
        raise ProjectFileError(f"Versión de archivo no compatible ({version}); se esperaba la {VERSION}.")

    blocks, arrows, settings, variables = [], [], {}, {}
    for number, row in enumerate(rows[1:], start=3):   # fila 1 = cabecera, 2 = formato
        kind_of_row = row.get("record")
        try:
            if kind_of_row == "settings":
                settings = json.loads(row["params"] or "{}")
            elif kind_of_row == "variables":
                variables = {str(k): float(v) for k, v in json.loads(row["params"] or "{}").items()}
            elif kind_of_row == "block":
                kind = row["kind"]
                if kind not in RULES:
                    raise ValueError(f"tipo de bloque desconocido «{kind}»")
                value = None
                if RULES[kind].default_value is not None:
                    value = min(max(int(float(row["value"])), 0), MAX_VALUE) if row["value"] else RULES[kind].default_value
                raw = json.loads(row["params"] or "{}")
                if kind == "gain" and "expr" not in raw and row["value"]:      # archivos antiguos: factor entero
                    raw["expr"] = str(int(float(row["value"])))
                if kind == "integrator_ct" and "k" not in raw and "f0" in raw:  # antiguo: frecuencia a 0 dB
                    raw["k"] = 6.283185307179586 * float(raw["f0"])
                blocks.append({
                    "id": int(row["id"]), "kind": kind, "name": row["name"],
                    "x": float(row["x"]), "y": float(row["y"]), "rotation": int(row["rotation"] or 0) % 4,
                    "value": value, "params": _clean_params(kind, raw),
                })
            elif kind_of_row == "arrow":
                wps = [tuple(float(v) for v in p.split(":")) for p in (row["waypoints"] or "").split(";") if p]
                if any(len(p) != 2 for p in wps):
                    raise ValueError("articulación mal formada")
                arrows.append({"source": int(row["source"]), "target": int(row["target"]),
                               "sign": -1 if int(row["sign"] or 1) < 0 else 1, "waypoints": wps})
            else:
                raise ValueError(f"tipo de fila desconocido «{kind_of_row}»")
        except (KeyError, ValueError, TypeError, json.JSONDecodeError) as error:
            raise ProjectFileError(f"Fila {number} del archivo no válida: {error}")
    return blocks, arrows, settings, variables
