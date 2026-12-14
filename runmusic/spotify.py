"""Cliente mínimo de la Web API de Spotify (rutas post-febrero 2026) con OAuth PKCE."""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import secrets
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass

import requests

from . import config

API = "https://api.spotify.com/v1"
AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPES = " ".join([
    "user-library-read",
    "user-top-read",
    "playlist-read-private",
    "playlist-modify-private",
    "playlist-modify-public",
    "user-read-recently-played",
])


@dataclass
class Track:
    id: str
    uri: str
    name: str
    artists: list[str]
    duration_ms: int
    isrc: str | None
    explicit: bool = False
    popularity: int | None = None

    @property
    def label(self) -> str:
        return f"{', '.join(self.artists)} – {self.name}"

    @classmethod
    def from_api(cls, t: dict) -> "Track | None":
        if not t or t.get("type", "track") != "track" or not t.get("id"):
            return None  # episodios, pistas locales, etc.
        return cls(
            id=t["id"],
            uri=t["uri"],
            name=t["name"],
            artists=[a["name"] for a in t.get("artists", [])],
            duration_ms=t["duration_ms"],
            isrc=(t.get("external_ids") or {}).get("isrc"),
            explicit=bool(t.get("explicit")),
            popularity=t.get("popularity"),
        )


# ---------- OAuth (PKCE, sin client secret) ----------

def _require_client_id() -> str:
    if not config.SPOTIFY_CLIENT_ID:
        raise SystemExit("Falta SPOTIFY_CLIENT_ID (ponlo en .env; ver README).")
    return config.SPOTIFY_CLIENT_ID


def login() -> None:
    client_id = _require_client_id()
    verifier = secrets.token_urlsafe(64)[:128]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": config.SPOTIFY_REDIRECT_URI,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "scope": SCOPES,
        "state": state,
    }
    url = f"{AUTH_URL}?{urllib.parse.urlencode(params)}"

    redirect = urllib.parse.urlparse(config.SPOTIFY_REDIRECT_URI)
    result: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            result.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>Listo, ya puedes cerrar esta pestaña.</h2>".encode())

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer((redirect.hostname, redirect.port or 80), Handler)
    print(f"Abriendo el navegador para autorizar…\nSi no se abre, visita:\n{url}\n")
    webbrowser.open(url)
    while "code" not in result and "error" not in result:
        server.handle_request()
    server.server_close()

    if result.get("error"):
        raise SystemExit(f"Autorización rechazada: {result['error']}")
    if result.get("state") != state:
        raise SystemExit("El parámetro state no coincide; abortando.")

    resp = requests.post(TOKEN_URL, data={
        "grant_type": "authorization_code",
        "code": result["code"],
        "redirect_uri": config.SPOTIFY_REDIRECT_URI,
        "client_id": client_id,
        "code_verifier": verifier,
    }, timeout=30)
    resp.raise_for_status()
    _save_token(resp.json())
    print("Autenticado correctamente.")


def _save_token(tok: dict) -> None:
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    if config.TOKEN_PATH.exists() and "refresh_token" not in tok:
        tok["refresh_token"] = json.loads(config.TOKEN_PATH.read_text()).get("refresh_token")
    config.DATA_DIR.mkdir(exist_ok=True)
    config.TOKEN_PATH.write_text(json.dumps(tok))
    config.TOKEN_PATH.chmod(0o600)


def _access_token() -> str:
    if not config.TOKEN_PATH.exists():
        raise SystemExit("No hay sesión de Spotify. Ejecuta primero: python -m runmusic login")
    tok = json.loads(config.TOKEN_PATH.read_text())
    if time.time() >= tok["expires_at"]:
        resp = requests.post(TOKEN_URL, data={
            "grant_type": "refresh_token",
            "refresh_token": tok["refresh_token"],
            "client_id": _require_client_id(),
        }, timeout=30)
        resp.raise_for_status()
        _save_token(resp.json())
        tok = json.loads(config.TOKEN_PATH.read_text())
    return tok["access_token"]


# ---------- Llamadas a la API ----------

def _request(method: str, path_or_url: str, **kwargs) -> dict:
    url = path_or_url if path_or_url.startswith("http") else f"{API}{path_or_url}"
    for _ in range(5):
        resp = requests.request(method, url, headers={"Authorization": f"Bearer {_access_token()}"},
                                timeout=30, **kwargs)
        if resp.status_code == 429:
            time.sleep(int(resp.headers.get("Retry-After", "2")) + 1)
            continue
        if not resp.ok:
            raise SystemExit(f"Error de Spotify {resp.status_code} en {method} {url}: {resp.text[:300]}")
        return resp.json() if resp.content else {}
    raise SystemExit("Spotify sigue limitando peticiones (429); prueba más tarde.")


def _paginate(path: str, params: dict, key: str = "track") -> list[Track]:
    out: list[Track] = []
    page = _request("GET", path, params=params)
    while True:
        for entry in page.get("items", []):
            # /me/tracks usa "track"; /playlists/{id}/items usa "item" desde feb-2026.
            # /me/top/tracks devuelve el objeto de la pista directamente (sin "added_at").
            if "added_at" in entry:
                raw = entry.get("item") or entry.get("track")
                raw = raw if isinstance(raw, dict) else None
            else:
                raw = entry
            t = Track.from_api(raw)
            if t:
                out.append(t)
        if not page.get("next"):
            return out
        page = _request("GET", page["next"])


def saved_tracks(limit: int | None = None) -> list[Track]:
    tracks = _paginate("/me/tracks", {"limit": 50})
    return tracks[:limit] if limit else tracks


def top_tracks_by_range(ranges: tuple[str, ...] = ("short_term", "medium_term", "long_term")) -> dict[str, list[Track]]:
    return {rng: _paginate("/me/top/tracks", {"limit": 50, "time_range": rng}) for rng in ranges}


def top_tracks() -> list[Track]:
    seen: dict[str, Track] = {}
    for tracks in top_tracks_by_range().values():
        for t in tracks:
            seen.setdefault(t.id, t)
    return list(seen.values())


def recently_played(after_ms: int | None = None) -> list[tuple[str, Track]]:
    """(played_at ISO-8601 UTC, pista) de lo último que has escuchado. Spotify solo guarda 50."""
    params: dict = {"limit": 50}
    if after_ms is not None:
        params["after"] = after_ms
    page = _request("GET", "/me/player/recently-played", params=params)
    out = []
    for entry in page.get("items", []):
        t = Track.from_api(entry.get("track"))
        if t and entry.get("played_at"):
            out.append((entry["played_at"], t))
    return out


def playlist_tracks(playlist: str) -> list[Track]:
    pid = playlist.rsplit("/", 1)[-1].split("?")[0].replace("spotify:playlist:", "")
    return _paginate(f"/playlists/{pid}/items", {"limit": 50})


def create_playlist(name: str, description: str, uris: list[str], public: bool = False) -> str:
    pl = _request("POST", "/me/playlists", json={"name": name, "description": description, "public": public})
    for i in range(0, len(uris), 100):
        _request("POST", f"/playlists/{pl['id']}/items", json={"uris": uris[i:i + 100]})
    return pl.get("external_urls", {}).get("spotify", pl["id"])
