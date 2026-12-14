"""Spinning: catálogo de ejercicios (drills) y ficha de clase.

Convención de la app: en bici se cuenta **cada pie un beat**, así que rpm = BPM / 2
(un tema de 128 BPM → subida a 64 rpm; uno de 180 BPM → llano a 90 rpm).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .planner import Phase


@dataclass(frozen=True)
class Drill:
    key: str
    name: str
    cadence: float          # en la unidad del deporte (rpm en bici, spm corriendo)
    position: str
    rpe: str
    notes: str
    one_track: bool = True  # un ejercicio = una canción completa


DRILLS: dict[str, Drill] = {d.key: d for d in [
    Drill("warmup", "Calentamiento", 85, "sentado", "3-4", "Resistencia baja, soltar piernas", one_track=False),
    Drill("flat", "Llano", 90, "sentado", "5-6", "Resistencia media, pedalada redonda"),
    Drill("climb", "Subida sentado", 65, "sentado", "7", "Resistencia alta, empujar cada beat con un pie"),
    Drill("standclimb", "Subida de pie", 60, "de pie (pos. 3)", "8", "Mucha resistencia, cadera atrás"),
    Drill("sprint", "Sprint", 105, "sentado", "9", "Resistencia moderada, máxima cadencia en el estribillo"),
    Drill("jumps", "Saltos", 80, "sentado ↔ de pie", "6-7", "Cambiar de posición cada 4 u 8 compases"),
    Drill("recovery", "Recuperación", 80, "sentado", "3", "Resistencia baja, beber"),
    Drill("cooldown", "Vuelta a la calma", 75, "sentado", "2-3", "Bajar resistencia y estirar al final",
          one_track=False),
]}


def _fmt_min(ms: float) -> str:
    s = int(ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


def class_sheet(phases: list["Phase"], title: str, unit: str = "rpm") -> str:
    """Ficha de la sesión en Markdown: una fila por canción."""
    bike = unit == "rpm"
    lines = [f"# {title}", ""]
    if bike:
        lines += ["Cada pie un beat: **rpm = BPM / 2**.", ""]
    head = ["Inicio", "Ejercicio", "Canción", "BPM", unit] + (["Posición"] if bike else []) + ["RPE", "Notas"]
    lines += ["| " + " | ".join(head) + " |",
              "|" + "|".join("---:" if h in ("BPM", unit) else "---" for h in head) + "|"]
    t = 0
    for ph in phases:
        d = ph.drill
        for track, eff in ph.tracks:
            row = [_fmt_min(t), d.name if d else (ph.label or "Continuo"), track.label,
                   f"{eff:.0f}", f"{eff / ph.ratio:.0f}"]
            row += ([d.position if d else ""] if bike else []) + [d.rpe if d else "", d.notes if d else ""]
            lines.append("| " + " | ".join(row) + " |")
            t += track.duration_ms
    lines += ["", f"Duración total: {_fmt_min(t)}"]
    return "\n".join(lines) + "\n"
