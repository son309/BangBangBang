"""Load private local configuration once; existing environment always wins."""
from functools import lru_cache
import os
from pathlib import Path

KEYS={'BB_MYSQL_URL','MYSQL_URL','BB_DASHBOARD_USERNAME','BB_DASHBOARD_PASSWORD_SALT','BB_DASHBOARD_PASSWORD_HASH','BB_PUBLIC_ORIGIN'}

@lru_cache(maxsize=1)
def load():
    if os.environ.get('RAILWAY_ENVIRONMENT_ID'):return
    path=Path(__file__).resolve().parents[1]/'.env'
    if not path.is_file():return
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        key,sep,value=line.strip().partition('=')
        if sep and key in KEYS:
            os.environ.setdefault(key,value.strip().strip('"').strip("'"))
