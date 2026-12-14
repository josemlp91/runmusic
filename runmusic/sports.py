"""Perfiles por deporte: unidad de cadencia, relación cadencia↔BPM musical, objetivos y presets.

Los números de las fases (`10@158`) son **cadencia** en la unidad del deporte (spm o rpm).
El BPM musical buscado es `cadencia × music_per_cadence`.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .spin import DRILLS, Drill

# Series "por canciones": cada repetición y cada recuperación es una canción completa, la de duración
# más parecida. Cambias de ritmo cuando cambia la canción, sin mirar el reloj.
RUN_DRILLS: dict[str, Drill] = {d.key: d for d in [
    Drill("rep", "Serie", 170, "", "8-9", "Fuerte pero sostenible (~4:50–5:00 /km)"),
    Drill("jog", "Recuperación", 154, "", "3", "Trote muy suave"),
]}


@dataclass(frozen=True)
class Sport:
    key: str
    name: str
    unit: str                    # "spm" o "rpm"
    music_per_cadence: float     # BPM musical = cadencia × esto
    default_tolerance: float     # ± BPM musicales aceptados
    targets: dict[str, float]    # Z1…Z5 y objetivos con nombre → cadencia
    presets: dict[str, str]
    drills: dict[str, Drill] = field(default_factory=dict)
    target_tolerance: dict[str, float] = field(default_factory=dict)  # tolerancia propia de un objetivo
    target_effort: dict[str, float] = field(default_factory=dict)     # esfuerzo si no lo marca el BPM


SPORTS: dict[str, Sport] = {
    # Calibrado con tu Strava (ago–dic 2026, asfalto): rodaje 6:40–7:00/km → 154–158 spm,
    # 5:50–6:10/km → 161–166 spm, 5:10/km → 166 spm.
    "run": Sport(
        key="run", name="Asfalto", unit="spm", music_per_cadence=1, default_tolerance=4,
        targets={"Z1": 154, "Z2": 158, "Z3": 162, "Z4": 166, "Z5": 172},
        presets={
            "suave":    "45@158",
            "largo":    "10@154,60@158,5@154",
            "tempo":    "10@156,25@166,10@154",
            "series":   "12@156,24@170,10@154",
            "cadencia": "10@158,30@165,5@156",  # subir cadencia ~4-5 % sobre tu habitual
            "progresivo": "10@154,30@156~168,5@154",
            "series-5x3": "10@156,5x(3@rep,2@jog),8@154",
            "series-6x3": "10@156,6x(3@rep:172,2@jog),8@154",
            "series-4x4": "10@156,4x(4@rep:166,3@jog),8@154",
        },
        drills=RUN_DRILLS,
    ),
    # En trail la cadencia depende del terreno (tu trail de agosto: 134 spm de media).
    # En subidas fuertes la música es asíncrona: 125–135 BPM motivantes, sin intentar sincronizar.
    "trail": Sport(
        key="trail", name="Trail", unit="spm", music_per_cadence=1, default_tolerance=6,
        targets={"Z1": 130, "Z2": 140, "Z3": 150, "Z4": 160, "Z5": 168,
                 "STEEP": 130, "CLIMB": 140, "FLAT": 150, "DOWN": 166},
        target_tolerance={"STEEP": 8, "Z1": 8},
        # En trail lo más duro es subir, aunque la música vaya más lenta.
        target_effort={"STEEP": 4, "CLIMB": 3, "DOWN": 2, "FLAT": 1},
        presets={
            "trail-60": "10@FLAT,15@CLIMB,10@STEEP,10@DOWN,10@FLAT,5@Z1",
            "trail-90": "10@FLAT,20@CLIMB,15@STEEP,15@DOWN,20@FLAT,10@Z1",
        },
    ),
    # Spinning: cada pie un beat → BPM = 2 × rpm.
    "spin": Sport(
        key="spin", name="Spinning", unit="rpm", music_per_cadence=2, default_tolerance=6,
        targets={"Z1": 80, "Z2": 85, "Z3": 90, "Z4": 95, "Z5": 105},
        drills=DRILLS,
        presets={
            "spin-30": "5@warmup,4@flat,4@climb,4@standclimb,2@recovery,3@sprint,3@jumps,5@cooldown",
            "spin-45": "8@warmup,4@flat,5@climb,4@standclimb,3@recovery,4@sprint,4@jumps,"
                       "5@climb,3@sprint,5@cooldown",
            "spin-60": "10@warmup,4@flat,5@climb,5@standclimb,3@recovery,4@sprint,4@jumps,"
                       "4@flat,5@standclimb,3@recovery,4@sprint,3@sprint,6@cooldown",
        },
    ),
    # Bici de carretera o rodillo: misma convención (cada pie un beat).
    "bike": Sport(
        key="bike", name="Ciclismo", unit="rpm", music_per_cadence=2, default_tolerance=6,
        targets={"Z1": 80, "Z2": 85, "Z3": 90, "Z4": 95, "Z5": 100},
        drills=DRILLS,
        presets={
            "rodillo-60": "10@Z1,40@Z2,10@Z1",
            "rodillo-sweetspot": "10@Z1,12@Z3,5@Z1,12@Z3,5@Z1,12@Z3,4@Z1",
            "rodillo-cadencia": "10@Z2,5@95,3@85,5@100,3@85,5@105,3@85,6@Z1",
        },
    ),
}


def get_sport(key: str) -> Sport:
    try:
        return SPORTS[key]
    except KeyError:
        raise SystemExit(f"Deporte desconocido: {key!r}. Opciones: {', '.join(SPORTS)}")
