"""Raccordo limitato alla route dei fatti; conserva gli altri trasformatori41."""
from __future__ import annotations

import ast
from pathlib import Path


def aggiorna_api(source):
    tree = ast.parse(source)
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and n.name == "fascicolo_react_letture_fatto"]
    if len(nodes) != 1:
        raise RuntimeError("Route dei fatti assente o ambigua")
    node = nodes[0]
    lines = source.splitlines(keepends=True)
    body = "".join(lines[node.lineno - 1:node.end_lineno])
    if 'qualificazione=payload.get("qualificazione")' in body:
        return source
    old = 'fatto = decidi_fatto(fatto_id, esito=esito, valore=valore, fascicolo_id=str(id_fasc or "").strip())'
    new = ('fatto = decidi_fatto(fatto_id, esito=esito, valore=valore, '
           'fascicolo_id=str(id_fasc or "").strip(), qualificazione=payload.get("qualificazione"))')
    error = '        except ValueError as errore:\n'
    if body.count(old) != 1 or body.count(error) != 1:
        raise RuntimeError("Contratto della route dei fatti cambiato")
    body = body.replace(old, new).replace(
        error,
        '        except PermissionError as errore:\n'
        '            return _jsonify_public_payload({"ok": False, "errore": str(errore)}, 403)\n' + error,
    )
    result = "".join(lines[:node.lineno - 1]) + body + "".join(lines[node.end_lineno:])
    ast.parse(result)
    return result


def main():
    path = Path("web/blueprints/api_v1_react.py")
    source = path.read_text(encoding="utf-8")
    result = aggiorna_api(source)
    if result != source:
        path.write_text(result, encoding="utf-8")
    print("Route della qualificazione aggiornata; altri handler conservati.")


if __name__ == "__main__":
    main()
