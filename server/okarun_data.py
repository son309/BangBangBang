"""Read-only MVP templates layered onto static catalogs, never player records."""
from functools import lru_cache
import json
from pathlib import Path

TANK_ID = 10000901
EXTERNAL_ID = 9901

@lru_cache(maxsize=1)
def templates():
    return json.loads(Path(__file__).with_name('okarun_templates.json').read_text())

def merge_rows(filename, rows):
    additions = templates().get(filename, ())
    if not additions:
        return rows
    key = {'SkillTemplate_table.xml':'nId', 'BuffTemplate_table.xml':'nBuffId'}.get(filename, 'nTankId')
    reserved = {row[key] for row in additions}
    if any(str(row.get(key)) in reserved for row in rows):
        raise ValueError('MVP template ID conflicts with existing catalog: ' + filename)
    return [*rows, *(dict(row) for row in additions)]
