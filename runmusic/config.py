"""Configuración: variables de entorno, con un .env opcional en la raíz del proyecto."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / ".runmusic"


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")

SPOTIFY_CLIENT_ID = os.environ.get("SPOTIFY_CLIENT_ID", "")
# Spotify exige IP de loopback explícita (no "localhost") para redirect URIs http.
SPOTIFY_REDIRECT_URI = os.environ.get("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8888/callback")
GETSONGBPM_API_KEY = os.environ.get("GETSONGBPM_API_KEY", "")
GETSONGBPM_BASE_URL = os.environ.get("GETSONGBPM_BASE_URL", "https://api.getsong.co")

TOKEN_PATH = DATA_DIR / "token.json"
CACHE_PATH = DATA_DIR / "bpm_cache.sqlite"
OVERRIDES_PATH = ROOT / "bpm_overrides.csv"
