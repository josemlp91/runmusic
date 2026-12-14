"""Feedback tras entrenar: qué sonaba (Spotify) frente a tu cadencia real (GPX/TCX exportado de Strava).

Puntuación de sincronía de una canción: fracción del tiempo que sonó en la que tu cadencia estuvo a
±tolerancia del beat (o de su doble/mitad), en la unidad del deporte.
"""
from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass

from .planner import effective_bpm
from .route import Point, parse_time
from .spotify import Track


@dataclass
class Played:
    track: Track
    start: dt.datetime
    end: dt.datetime


@dataclass
class SyncResult:
    played: Played
    seconds: float
    cadence: float            # media, en la unidad del deporte
    bpm: float | None         # BPM de la canción
    eff_bpm: float | None     # BPM efectivo (doble/mitad) frente a tu cadencia
    sync: float | None        # 0–1


def intervals_from_recent(items: list[tuple[str, Track]], played_at: str = "end") -> list[Played]:
    """Spotify da un `played_at` por reproducción; según el caso marca el fin (por defecto) o el inicio.
    Las reproducciones que se solapan (saltos) se recortan."""
    rows = sorted(((parse_time(ts), t) for ts, t in items), key=lambda x: x[0])
    out: list[Played] = []
    for k, (ts, t) in enumerate(rows):
        dur = dt.timedelta(milliseconds=t.duration_ms)
        if played_at == "end":
            start, end = ts - dur, ts
            if out and start < out[-1].end:
                start = out[-1].end
        else:
            start, end = ts, ts + dur
            if k + 1 < len(rows) and end > rows[k + 1][0]:
                end = rows[k + 1][0]
        if end > start:
            out.append(Played(t, start, end))
    return out


def intervals_in_order(tracks: list[Track], t0: dt.datetime) -> list[Played]:
    """Suponer que la playlist sonó entera y en orden desde el inicio de la actividad."""
    out, t = [], t0
    for tr in tracks:
        end = t + dt.timedelta(milliseconds=tr.duration_ms)
        out.append(Played(tr, t, end))
        t = end
    return out


def cadence_scale(points: list[Point], unit: str) -> float:
    """Strava guarda la cadencia de carrera por pierna (p. ej. 84 en vez de 168): detectarlo."""
    cads = [p.cad for p in points if p.cad]
    if unit != "spm" or not cads:
        return 1.0
    return 2.0 if statistics.median(cads) < 115 else 1.0


def analyze(points: list[Point], played: list[Played], bpms: dict[str, float], ratio: float,
            scale: float = 1.0, tolerance: float = 3, min_seconds: float = 30) -> list[SyncResult]:
    samples = [(p.time, p.cad * scale) for p in points if p.time and p.cad]
    samples.sort(key=lambda s: s[0])
    # Peso de cada muestra = segundos hasta la siguiente (máx. 10 s, por si hay huecos/pausas).
    weighted = []
    for k, (t, c) in enumerate(samples):
        nxt = samples[k + 1][0] if k + 1 < len(samples) else t + dt.timedelta(seconds=1)
        weighted.append((t, c, min((nxt - t).total_seconds(), 10.0)))

    out = []
    for pl in played:
        win = [(c, w) for t, c, w in weighted if pl.start <= t < pl.end]
        secs = sum(w for _, w in win)
        if secs < min_seconds:
            continue
        mean = sum(c * w for c, w in win) / secs
        bpm = bpms.get(pl.track.id)
        eff = sync = None
        if bpm:
            eff = effective_bpm(bpm, mean * ratio)
            beat = eff / ratio
            sync = sum(w for c, w in win if abs(c - beat) <= tolerance) / secs
        out.append(SyncResult(pl, secs, mean, bpm, eff, sync))
    return out


def sync_adjust(scores: dict[str, tuple[float, int]], weight: float = 4) -> dict[str, float]:
    """Ajuste para planner.fill: sincronía alta → preferir (negativo), baja → evitar."""
    return {tid: -(avg - 0.5) * weight for tid, (avg, _) in scores.items()}
