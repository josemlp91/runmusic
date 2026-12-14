"""Obtención de BPM: overrides manuales → caché → Deezer (por ISRC) → GetSongBPM (opcional)."""
from __future__ import annotations

import csv
import json
import sqlite3
import time
import unicodedata

import requests

from . import config
from .spotify import Track

_last_call: dict[str, float] = {}


def _throttle(source: str, min_interval: float) -> None:
    wait = _last_call.get(source, 0) + min_interval - time.time()
    if wait > 0:
        time.sleep(wait)
    _last_call[source] = time.time()


class BpmStore:
    def __init__(self) -> None:
        config.DATA_DIR.mkdir(exist_ok=True)
        self.db = sqlite3.connect(config.CACHE_PATH)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS bpm (track_id TEXT PRIMARY KEY, bpm REAL, source TEXT, fetched_at REAL)"
        )
        # Sincronía medida (runmusic feedback): una fila por canción y actividad.
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS sync (track_id TEXT, activity TEXT, sport TEXT, bpm REAL, eff_bpm REAL,"
            " cadence REAL, sync REAL, seconds REAL, PRIMARY KEY (track_id, activity))"
        )
        # Playlists generadas (runmusic build), para comparar lo planeado con lo real.
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS sessions (playlist TEXT PRIMARY KEY, created_at REAL, sport TEXT,"
            " plan TEXT, phases TEXT)"
        )
        self.overrides = self._load_overrides()

    @staticmethod
    def _load_overrides() -> dict[str, float]:
        """bpm_overrides.csv: columnas `key,bpm`, donde key es el ID de Spotify o el ISRC."""
        if not config.OVERRIDES_PATH.exists():
            return {}
        with config.OVERRIDES_PATH.open() as f:
            return {row["key"].strip(): float(row["bpm"]) for row in csv.DictReader(f) if row.get("bpm")}

    def get(self, track: Track, fetch: bool = True) -> float | None:
        for key in (track.id, track.isrc):
            if key and key in self.overrides:
                return self.overrides[key]
        row = self.db.execute("SELECT bpm FROM bpm WHERE track_id = ?", (track.id,)).fetchone()
        if row:
            return row[0]  # puede ser None: "ya buscado, sin dato"
        if not fetch:
            return None
        bpm, source = _lookup(track)
        self.db.execute("INSERT OR REPLACE INTO bpm VALUES (?, ?, ?, ?)", (track.id, bpm, source, time.time()))
        self.db.commit()
        return bpm

    def save_session(self, playlist: str, sport: str, plan: str, phases: list[dict]) -> None:
        self.db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?, ?, ?, ?)",
                        (playlist, time.time(), sport, plan, json.dumps(phases, ensure_ascii=False)))
        self.db.commit()

    def save_sync(self, rows: list[tuple]) -> None:
        """rows: (track_id, activity, sport, bpm, eff_bpm, cadence, sync, seconds)."""
        self.db.executemany("INSERT OR REPLACE INTO sync VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
        self.db.commit()

    def sync_scores(self, sport: str | None = None) -> dict[str, tuple[float, int]]:
        """Sincronía media (0–1, ponderada por segundos) y nº de actividades por pista."""
        q = "SELECT track_id, SUM(sync * seconds) / SUM(seconds), COUNT(*) FROM sync WHERE sync IS NOT NULL"
        args: tuple = ()
        if sport:
            q += " AND sport = ?"
            args = (sport,)
        return {tid: (avg, n) for tid, avg, n in self.db.execute(q + " GROUP BY track_id", args)}

    def forget_missing(self) -> int:
        cur = self.db.execute("DELETE FROM bpm WHERE bpm IS NULL")
        self.db.commit()
        return cur.rowcount


def _lookup(track: Track) -> tuple[float | None, str | None]:
    bpm = _deezer(track)
    if bpm:
        return bpm, "deezer"
    if config.GETSONGBPM_API_KEY:
        bpm = _getsongbpm(track)
        if bpm:
            return bpm, "getsongbpm"
    return None, None


def _deezer(track: Track) -> float | None:
    if not track.isrc:
        return None
    _throttle("deezer", 0.12)  # límite público: 50 peticiones / 5 s
    try:
        data = requests.get(f"https://api.deezer.com/track/isrc:{track.isrc}", timeout=15).json()
    except (requests.RequestException, ValueError):
        return None
    bpm = data.get("bpm") if isinstance(data, dict) else None
    return float(bpm) if bpm and bpm > 0 else None


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum() or c == " ").strip()


def _getsongbpm(track: Track) -> float | None:
    _throttle("getsongbpm", 0.5)
    title = track.name.split(" - ")[0].split(" (")[0]
    lookup = f"song:{title} artist:{track.artists[0] if track.artists else ''}"
    try:
        data = requests.get(f"{config.GETSONGBPM_BASE_URL}/search/", params={
            "api_key": config.GETSONGBPM_API_KEY, "type": "both", "lookup": lookup,
        }, timeout=15).json()
    except (requests.RequestException, ValueError):
        return None
    results = data.get("search") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return None
    want_artist = _norm(track.artists[0]) if track.artists else ""
    for r in results:
        artist = _norm((r.get("artist") or {}).get("name", ""))
        if want_artist and want_artist not in artist and artist not in want_artist:
            continue
        try:
            tempo = float(r.get("tempo") or 0)
        except ValueError:
            continue
        if tempo > 0:
            return tempo
    return None
