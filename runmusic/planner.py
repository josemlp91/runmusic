"""Planificación: fases de la sesión (minutos @ objetivo) y selección de canciones para cada una.

Formato de un plan: fases separadas por comas, cada una `MINUTOS@OBJETIVO`, donde OBJETIVO es:
  - una cadencia en la unidad del deporte (`10@158` spm, `5@90` rpm),
  - una zona u objetivo con nombre del deporte (`20@Z3`, `15@CLIMB`),
  - un ejercicio de spinning (`4@climb`, `3@sprint`): una canción completa por ejercicio,
  - una rampa entre dos de los anteriores (`10@150~166`, `30@Z2~Z4`),
  - un ejercicio con otra cadencia: `3@rep:172`, `3@rep:Z4`.
Y repeticiones: `5x(3@rep,2@jog)` se expande a cinco pares serie + recuperación.
"""
from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass, field

from .spin import Drill
from .spotify import Track
from .sports import SPORTS, Sport

PRESETS = SPORTS["run"].presets  # compatibilidad


@dataclass
class Phase:
    minutes: float
    bpm: float                      # BPM musical objetivo (inicio, si es rampa)
    ratio: float = 1                # BPM musical por unidad de cadencia
    label: str = ""
    bpm_end: float | None = None    # fin de la rampa
    one_track: bool = False
    drill: Drill | None = None
    tolerance: float | None = None  # sobrescribe la tolerancia general
    note: str = ""                  # p. ej. perfil del tramo de una ruta
    effort: float | None = None     # intensidad relativa; si falta, se usa el BPM
    tracks: list[tuple[Track, float]] = field(default_factory=list)  # (pista, BPM efectivo)

    @property
    def filled_ms(self) -> int:
        return sum(t.duration_ms for t, _ in self.tracks)

    @property
    def is_ramp(self) -> bool:
        return self.bpm_end is not None and self.bpm_end != self.bpm

    @property
    def peak_bpm(self) -> float:
        return max(self.bpm, self.bpm_end or self.bpm)

    @property
    def cadence(self) -> float:
        return self.bpm / self.ratio

    @property
    def cadence_end(self) -> float | None:
        return self.bpm_end / self.ratio if self.bpm_end is not None else None


def _resolve(token: str, sport: Sport) -> tuple[float, str, Drill | None, float | None]:
    """Devuelve (cadencia, etiqueta, drill, tolerancia propia)."""
    token = token.strip()
    if ":" in token:  # ejercicio con cadencia propia: rep:172, rep:Z4
        base, override = token.split(":", 1)
        if base.strip().lower() not in sport.drills:
            raise ValueError(token)
        d = sport.drills[base.strip().lower()]
        cad, _, _, tol = _resolve(override, sport)
        return cad, d.name, d, tol
    try:
        return float(token), "", None, None
    except ValueError:
        pass
    if token.upper() in sport.targets:
        key = token.upper()
        return sport.targets[key], key, None, sport.target_tolerance.get(key)
    if token.lower() in sport.drills:
        d = sport.drills[token.lower()]
        return d.cadence, d.name, d, None
    raise ValueError(token)


def _plan_error(chunk: str, sport: Sport) -> SystemExit:
    other = [s.key for s in SPORTS.values() if chunk in s.presets and s is not sport]
    if other:
        return SystemExit(f"{chunk!r} es un preset de --sport {other[0]}.")
    opts = [f"objetivos: {', '.join(sport.targets)}"]
    if sport.drills:
        opts.append(f"ejercicios: {', '.join(sport.drills)}")
    opts.append(f"presets: {', '.join(sport.presets)}")
    return SystemExit(f"Fase no válida: {chunk!r}. Formato: MINUTOS@OBJETIVO[,…], con OBJETIVO una cadencia en "
                      f"{sport.unit}, una rampa A~B o uno de estos ({sport.name}) → " + "; ".join(opts))


_REPEAT = re.compile(r"(\d+)\s*[x×]\s*\(([^()]*)\)")


def expand_repeats(spec: str) -> str:
    """`5x(3@rep,2@jog)` → `3@rep,2@jog,3@rep,2@jog,…` (cinco veces)."""
    out = _REPEAT.sub(lambda m: ",".join([m.group(2).strip()] * int(m.group(1))), spec)
    if "(" in out or ")" in out:
        raise SystemExit(f"Repetición no válida en {spec!r}. Formato: Nx(MIN@OBJ,MIN@OBJ), sin anidar.")
    return out


def parse_plan(spec: str, sport: Sport | None = None) -> list[Phase]:
    sport = sport or SPORTS["run"]
    spec = expand_repeats(sport.presets.get(spec, spec))
    r = sport.music_per_cadence
    phases = []
    for chunk in spec.split(","):
        try:
            minutes_s, target = chunk.strip().split("@")
            minutes = float(minutes_s)
            if "~" in target:
                a, b = target.split("~")
                ca, la, _, ta = _resolve(a, sport)
                cb, lb, _, tb = _resolve(b, sport)
                phases.append(Phase(minutes, ca * r, r, f"Rampa {la}→{lb}" if la and lb else "Rampa",
                                    bpm_end=cb * r, tolerance=max(ta or 0, tb or 0) or None))
            else:
                cad, label, drill, tol = _resolve(target, sport)
                phases.append(Phase(minutes, cad * r, r, label, one_track=bool(drill and drill.one_track),
                                    drill=drill, tolerance=tol, effort=sport.target_effort.get(label)))
        except ValueError:
            raise _plan_error(chunk.strip(), sport) from None
    return phases


def effective_bpm(bpm: float, target: float) -> float:
    """Una canción a 85 BPM sirve para correr a 170 (doble tiempo), y una a 340… no existe, pero
    detectores que dan el doble (p. ej. 320 en vez de 160) también se corrigen."""
    return min((bpm, bpm * 2, bpm / 2), key=lambda b: abs(b - target))


def artist_key(track: Track) -> str:
    return (track.artists[0] if track.artists else track.id).casefold()


def fill(phases: list[Phase], pool: list[tuple[Track, float]], tolerance: float = 4,
         max_ms: int = 7 * 60_000, seed: int | None = None, *,
         max_per_artist: int = 2, half_time_penalty: float = 0.5,
         power: set[str] | frozenset[str] = frozenset(), adjust: dict[str, float] | None = None) -> None:
    """Rellena cada fase con canciones del pool.

    - Más cerca del BPM objetivo = mejor, con algo de ruido para variar entre ejecuciones.
    - `half_time_penalty`: castigo a canciones que solo encajan a doble/medio tiempo.
    - `max_per_artist` en toda la sesión, y nunca dos canciones seguidas del mismo artista.
    - `power`: IDs de "power songs" (tus más escuchadas); se prefieren en la fase más intensa
      y una de ellas la cierra.
    - `adjust`: ajuste de puntuación por ID de pista (negativo = preferir), p. ej. por sincronía medida.
    """
    rng = random.Random(seed)
    adjust = adjust or {}
    noise = {t.id: rng.random() for t, _ in pool}
    used: set[str] = set()
    per_artist: Counter[str] = Counter()
    intense = max(range(len(phases)), key=lambda i: (phases[i].effort or 0, phases[i].peak_bpm)) \
        if len(phases) > 1 else None
    last_artist: str | None = None

    for i, ph in enumerate(phases):
        tol = ph.tolerance if ph.tolerance is not None else tolerance
        target_ms = ph.minutes * 60_000

        def ranked(target_bpm: float) -> list[tuple[float, Track, float, str]]:
            out = []
            for track, bpm in pool:
                if track.id in used or track.duration_ms > max_ms:
                    continue
                artist = artist_key(track)
                if per_artist[artist] >= max_per_artist:
                    continue
                eff = effective_bpm(bpm, target_bpm)
                diff = abs(eff - target_bpm)
                if diff > tol:
                    continue
                score = (diff + noise[track.id] * tol * 0.8 + (half_time_penalty if eff != bpm else 0)
                         + adjust.get(track.id, 0))
                if i == intense and track.id in power:
                    score -= tol * 0.4
                out.append((score, track, eff, artist))
            out.sort(key=lambda c: c[0])
            return out

        def take(c: tuple[float, Track, float, str]) -> None:
            nonlocal last_artist
            _, track, eff, artist = c
            ph.tracks.append((track, eff))
            used.add(track.id)
            per_artist[artist] += 1
            last_artist = artist

        if ph.one_track:
            # Un ejercicio = una canción: la de duración más parecida a la del ejercicio.
            cands = ranked(ph.bpm)
            if cands:
                take(min(cands, key=lambda c: c[0] + abs(c[1].duration_ms - target_ms) / 30_000
                         + (tol if c[3] == last_artist else 0)))
            continue

        while ph.filled_ms < target_ms:
            frac = ph.filled_ms / target_ms
            target_bpm = ph.bpm + ((ph.bpm_end or ph.bpm) - ph.bpm) * frac
            remaining = target_ms - ph.filled_ms
            choice = fallback = None
            for c in ranked(target_bpm):
                # No pasarse más de media canción del objetivo.
                if ph.tracks and c[1].duration_ms / 2 > remaining:
                    continue
                if c[3] == last_artist:  # mismo artista seguido: solo si no queda otra
                    fallback = fallback or c
                    continue
                choice = c
                break
            choice = choice or fallback
            if not choice:
                break
            take(choice)

        if ph.is_ramp:
            ph.tracks.sort(key=lambda x: x[1], reverse=(ph.bpm_end or 0) < ph.bpm)
        else:
            ph.tracks.sort(key=lambda x: x[1])  # dentro de cada fase, BPM ascendente

    _spread_artists(phases)
    if intense is not None:
        _power_last(phases[intense], power, phases)


def _spread_artists(phases: list[Phase]) -> None:
    """Al ordenar por BPM pueden quedar juntos dos temas del mismo artista: separarlos con un
    intercambio dentro de la misma fase (en rampas, solo con temas de BPM casi igual)."""
    flat = [(pi, j) for pi, ph in enumerate(phases) for j in range(len(ph.tracks))]

    def art(k: int) -> str:
        pi, j = flat[k]
        return artist_key(phases[pi].tracks[j][0])

    for k in range(1, len(flat)):
        if art(k) != art(k - 1):
            continue
        pi, j = flat[k]
        ph = phases[pi]
        for j2 in range(j + 1, len(ph.tracks)):
            cand_track, cand_eff = ph.tracks[j2]
            if artist_key(cand_track) == art(k - 1):
                continue
            if ph.is_ramp and abs(cand_eff - ph.tracks[j][1]) > 2:
                continue
            ph.tracks[j], ph.tracks[j2] = ph.tracks[j2], ph.tracks[j]
            break


def _power_last(ph: Phase, power: set[str] | frozenset[str], phases: list[Phase]) -> None:
    """Cerrar la fase más intensa con una power song, si hay alguna y no repite artista."""
    if ph.is_ramp or len(ph.tracks) < 2:
        return
    idx = [j for j, (t, _) in enumerate(ph.tracks) if t.id in power]
    if not idx or idx[-1] == len(ph.tracks) - 1:
        return
    j = idx[-1]
    rest = ph.tracks[:j] + ph.tracks[j + 1:]
    new_prev = artist_key(rest[-1][0])
    pos = phases.index(ph)
    nxt = phases[pos + 1].tracks[0][0] if pos + 1 < len(phases) and phases[pos + 1].tracks else None
    a = artist_key(ph.tracks[j][0])
    if a == new_prev or (nxt and artist_key(nxt) == a):
        return
    ph.tracks[:] = rest + [ph.tracks[j]]
