"""Rutas y actividades: lectura de GPX/TCX (sin dependencias) y plan de trail a partir del desnivel."""
from __future__ import annotations

import datetime as dt
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .planner import Phase
from .sports import Sport


@dataclass
class Point:
    lat: float
    lon: float
    ele: float | None = None
    time: dt.datetime | None = None
    cad: float | None = None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_time(s: str) -> dt.datetime:
    """ISO-8601 tolerante (Z, fracciones de cualquier longitud) → datetime con zona (UTC si no trae)."""
    s = s.strip().replace("Z", "+00:00")
    s = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], s)
    t = dt.datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _child_text(el: ET.Element, name: str) -> str | None:
    for c in el.iter():
        if c is not el and _local(c.tag) == name and c.text:
            return c.text
    return None


def _num(s: str | None) -> float | None:
    try:
        return float(s) if s is not None else None
    except ValueError:
        return None


def read_track(path: str | Path) -> list[Point]:
    """Puntos de un GPX (trkpt o rtept) o TCX (Trackpoint), con elevación, hora y cadencia si las hay."""
    root = ET.parse(path).getroot()
    pts: list[Point] = []
    for el in root.iter():
        name = _local(el.tag)
        if name in ("trkpt", "rtept"):
            lat, lon = _num(el.get("lat")), _num(el.get("lon"))
            cad = _num(_child_text(el, "cad"))
        elif name == "Trackpoint":
            lat, lon = _num(_child_text(el, "LatitudeDegrees")), _num(_child_text(el, "LongitudeDegrees"))
            cad = _num(_child_text(el, "RunCadence") or _child_text(el, "Cadence"))
        else:
            continue
        ele = _num(_child_text(el, "ele") or _child_text(el, "AltitudeMeters"))
        t = _child_text(el, "time") or _child_text(el, "Time")
        pts.append(Point(lat if lat is not None else math.nan, lon if lon is not None else math.nan,
                         ele, parse_time(t) if t else None, cad))
    if not pts:
        raise SystemExit(f"{path}: no hay puntos de track (trkpt/rtept/Trackpoint).")
    return pts


def haversine(a: Point, b: Point) -> float:
    if math.isnan(a.lat) or math.isnan(b.lat):
        return 0.0
    r = 6_371_000
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ---------- Plan de trail ----------

CLASSES = ["STEEP", "CLIMB", "FLAT", "DOWN"]  # en este orden: "parecido" = vecino en la lista
LABELS = {"STEEP": "Subida fuerte", "CLIMB": "Subida", "FLAT": "Llano", "DOWN": "Bajada"}


def tobler(grade: float) -> float:
    """Velocidad relativa de Tobler (km/h para senderismo); solo usamos el cociente con el llano."""
    return 6 * math.exp(-3.5 * abs(grade + 0.05))


def classify(grade: float) -> str:
    if grade > 0.08:
        return "STEEP"
    if grade > 0.03:
        return "CLIMB"
    if grade < -0.03:
        return "DOWN"
    return "FLAT"


@dataclass
class Block:
    cls: str
    secs: float
    dist: float
    gain: float
    loss: float
    start_m: float

    @property
    def grade(self) -> float:
        return (self.gain - self.loss) / self.dist if self.dist else 0.0


def _windows(points: list[Point], window_m: float) -> list[tuple[float, float, float]]:
    """(distancia, Δelevación, inicio) por ventanas de ~window_m: suaviza el ruido del GPS."""
    out, acc, start, ele0, pos = [], 0.0, 0.0, None, 0.0
    prev = None
    for p in points:
        if p.ele is None:
            continue
        if prev is None:
            prev, ele0 = p, p.ele
            continue
        acc += haversine(prev, p)
        prev = p
        if acc >= window_m:
            out.append((acc, p.ele - ele0, start))
            pos += acc
            start, acc, ele0 = pos, 0.0, p.ele
    if acc > 0 and prev is not None and ele0 is not None:
        out.append((acc, prev.ele - ele0, start))
    return out


def _merge(a: Block, b: Block) -> Block:
    cls = a.cls if a.secs >= b.secs else b.cls
    return Block(cls, a.secs + b.secs, a.dist + b.dist, a.gain + b.gain, a.loss + b.loss, min(a.start_m, b.start_m))


def _collapse(blocks: list[Block]) -> list[Block]:
    out: list[Block] = []
    for b in blocks:
        if out and out[-1].cls == b.cls:
            out[-1] = _merge(out[-1], b)
        else:
            out.append(b)
    return out


def route_blocks(points: list[Point], flat_speed_ms: float, min_minutes: float = 4,
                 window_m: float = 200) -> list[Block]:
    blocks = []
    for dist, dele, start in _windows(points, window_m):
        g = dele / dist if dist else 0.0
        speed = flat_speed_ms * tobler(g) / tobler(0)
        blocks.append(Block(classify(g), dist / speed, dist, max(dele, 0), max(-dele, 0), start))
    if not blocks:
        raise SystemExit("La ruta no tiene elevación: no se puede calcular el perfil.")
    blocks = _collapse(blocks)
    min_secs = min_minutes * 60
    while len(blocks) > 1:
        i = min(range(len(blocks)), key=lambda k: blocks[k].secs)
        if blocks[i].secs >= min_secs:
            break
        neigh = [j for j in (i - 1, i + 1) if 0 <= j < len(blocks)]
        ci = CLASSES.index(blocks[i].cls)
        j = min(neigh, key=lambda j: (abs(CLASSES.index(blocks[j].cls) - ci), -blocks[j].secs))
        a, b = sorted((i, j))
        blocks[a:b + 1] = [_merge(blocks[a], blocks[b])]
        blocks = _collapse(blocks)
    return blocks


def parse_pace(pace: str) -> float:
    """'6:30' (min/km) → m/s."""
    try:
        m, s = pace.split(":")
        return 1000 / (int(m) * 60 + int(s))
    except ValueError:
        raise SystemExit(f"Ritmo no válido: {pace!r} (formato min:seg por km, p. ej. 6:30)") from None


def trail_plan(path: str | Path, sport: Sport, flat_pace: str = "6:30", min_minutes: float = 4) -> list[Phase]:
    blocks = route_blocks(read_track(path), parse_pace(flat_pace), min_minutes)
    r = sport.music_per_cadence
    phases = []
    for b in blocks:
        phases.append(Phase(
            minutes=round(b.secs / 60, 1),
            bpm=sport.targets[b.cls] * r,
            ratio=r,
            label=LABELS[b.cls],
            tolerance=sport.target_tolerance.get(b.cls),
            effort=sport.target_effort.get(b.cls),
            note=f"km {b.start_m / 1000:.1f}–{(b.start_m + b.dist) / 1000:.1f} · "
                 f"+{b.gain:.0f}/−{b.loss:.0f} m · {b.grade:+.0%}",
        ))
    return phases
