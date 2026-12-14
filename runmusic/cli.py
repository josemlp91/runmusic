"""CLI: python -m runmusic {login,build,presets,coverage,feedback}"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from . import spotify
from .bpm import BpmStore
from .feedback import analyze, cadence_scale, intervals_from_recent, intervals_in_order, sync_adjust
from .planner import Phase, fill, parse_plan
from .route import read_track, trail_plan
from .spin import class_sheet
from .sports import SPORTS, get_sport


def _fmt(ms: float) -> str:
    s = int(ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


def _collect(sources: list[str], playlists: list[str]) -> tuple[list[spotify.Track], set[str]]:
    """Canciones de las fuentes elegidas y los IDs de tus "power songs" (top de las últimas semanas)."""
    tracks: dict[str, spotify.Track] = {}
    if "saved" in sources:
        print("Leyendo canciones guardadas…", file=sys.stderr)
        for t in spotify.saved_tracks():
            tracks.setdefault(t.id, t)
    print("Leyendo tus canciones más escuchadas…", file=sys.stderr)
    by_range = spotify.top_tracks_by_range() if "top" in sources else spotify.top_tracks_by_range(("short_term",))
    power = {t.id for t in by_range.get("short_term", [])}
    if "top" in sources:
        for lst in by_range.values():
            for t in lst:
                tracks.setdefault(t.id, t)
    for pl in playlists:
        print(f"Leyendo playlist {pl}…", file=sys.stderr)
        for t in spotify.playlist_tracks(pl):
            tracks.setdefault(t.id, t)
    return list(tracks.values()), power


def _with_bpm(tracks: list[spotify.Track], store: BpmStore, fetch: bool) -> list[tuple[spotify.Track, float]]:
    pool = []
    for i, t in enumerate(tracks, 1):
        if fetch and i % 25 == 0:
            print(f"  BPM {i}/{len(tracks)}…", file=sys.stderr)
        bpm = store.get(t, fetch=fetch)
        if bpm:
            pool.append((t, bpm))
    return pool


def _target(ph: Phase, unit: str) -> str:
    if ph.is_ramp:
        cad = f"{ph.cadence:g}→{ph.cadence_end:g} {unit}"
        bpm = f"{ph.bpm:g}→{ph.bpm_end:g} BPM"
    else:
        cad, bpm = f"{ph.cadence:g} {unit}", f"{ph.bpm:g} BPM"
    return cad if ph.ratio == 1 else f"{cad} ({bpm})"


def cmd_build(args: argparse.Namespace) -> None:
    sport = get_sport(args.sport)
    if args.gpx:
        phases = trail_plan(args.gpx, sport, flat_pace=args.flat_pace)
        plan_name = Path(args.gpx).stem
    elif args.plan:
        phases = parse_plan(args.plan, sport)
        plan_name = args.plan
    else:
        raise SystemExit("Indica un plan (preset o fases MIN@OBJETIVO) o una ruta con --gpx.")

    tracks, power = _collect(args.source, args.playlist)
    if args.no_explicit:
        tracks = [t for t in tracks if not t.explicit]
    if not tracks:
        raise SystemExit("No se encontraron canciones en las fuentes indicadas.")
    store = BpmStore()
    print(f"{len(tracks)} canciones; buscando BPM (se guarda en caché)…", file=sys.stderr)
    pool = _with_bpm(tracks, store, fetch=not args.offline)
    print(f"{len(pool)} con BPM conocido.\n", file=sys.stderr)

    adjust = {} if args.ignore_feedback else sync_adjust(store.sync_scores(sport.key))
    fill(phases, pool, tolerance=args.tolerance if args.tolerance is not None else sport.default_tolerance,
         seed=args.seed, max_per_artist=args.max_per_artist, half_time_penalty=args.half_time_penalty,
         power=power, adjust=adjust)

    uris, short = [], False
    for n, ph in enumerate(phases, 1):
        label = f"{ph.label} · " if ph.label else ""
        print(f"Fase {n}: {label}{ph.minutes:g} min @ {_target(ph, sport.unit)}  →  "
              f"{_fmt(ph.filled_ms)} ({len(ph.tracks)} canciones)")
        if ph.note:
            print(f"   {ph.note}")
        for t, eff in ph.tracks:
            cad = "" if ph.ratio == 1 else f"{eff / ph.ratio:4.0f} {sport.unit}  "
            star = " ★" if t.id in power else ""
            print(f"   {eff:5.0f}  {cad}{_fmt(t.duration_ms):>5}  {t.label}{star}")
            uris.append(t.uri)
        if not ph.tracks or (not ph.one_track and ph.filled_ms < ph.minutes * 60_000 * 0.9):
            short = True
    if short:
        print("\n⚠ Alguna fase quedó corta o vacía: añade fuentes (--playlist), sube --tolerance "
              "o completa bpm_overrides.csv.", file=sys.stderr)
    if not uris:
        raise SystemExit("Ninguna canción encaja en los BPM pedidos.")

    name = args.name or f"{sport.name} · {plan_name} · {dt.date.today():%d/%m}"
    if args.sheet:
        Path(args.sheet).write_text(class_sheet(phases, name, sport.unit))
        print(f"\nFicha guardada en {args.sheet}")
    if args.dry_run:
        print("\n(--dry-run: no se ha creado la playlist)")
        return

    desc = " | ".join(f"{p.minutes:g}' {p.label or _target(p, sport.unit)}" for p in phases)
    desc = (desc[:260] + "…" if len(desc) > 260 else desc) + " — generada con runmusic"
    url = spotify.create_playlist(name, desc, uris, public=args.public)
    store.save_session(url, sport.key, plan_name, [
        {"label": p.label, "minutes": p.minutes, "bpm": p.bpm, "bpm_end": p.bpm_end,
         "tracks": [[t.id, eff] for t, eff in p.tracks]} for p in phases])
    print(f"\nPlaylist creada: {url}")


def cmd_feedback(args: argparse.Namespace) -> None:
    sport = get_sport(args.sport)
    points = read_track(args.activity)
    timed = [p.time for p in points if p.time]
    if not timed:
        raise SystemExit("El archivo no tiene horas por punto: exporta la actividad original (GPX/TCX) de Strava.")
    if not any(p.cad for p in points):
        raise SystemExit("El archivo no tiene cadencia (gpxtpx:cad / RunCadence).")
    t0, t1 = min(timed), max(timed)
    scale = args.cadence_scale or cadence_scale(points, sport.unit)

    if args.in_order:
        if not args.playlist:
            raise SystemExit("--in-order necesita --playlist.")
        played = intervals_in_order(spotify.playlist_tracks(args.playlist), t0)
    else:
        after = int((t0 - dt.timedelta(minutes=30)).timestamp() * 1000)
        played = intervals_from_recent(spotify.recently_played(after_ms=after), args.played_at)
        if args.playlist:
            ids = {t.id for t in spotify.playlist_tracks(args.playlist)}
            played = [p for p in played if p.track.id in ids]
    played = [p for p in played if p.end > t0 and p.start < t1]
    if not played:
        raise SystemExit("No hay canciones de Spotify durante la actividad (solo guarda las 50 últimas). "
                         "Si escuchaste la playlist entera y en orden: --playlist <url> --in-order.")

    store = BpmStore()
    bpms = {p.track.id: b for p in played if (b := store.get(p.track))}
    results = analyze(points, played, bpms, sport.music_per_cadence, scale, args.tolerance)
    if not results:
        raise SystemExit("Ninguna canción solapa lo bastante con la actividad.")

    local = t0.astimezone()
    print(f"Actividad {local:%d/%m %H:%M} · {(t1 - t0).total_seconds() / 60:.0f} min · "
          f"cadencia ×{scale:g}\n")
    print(f"{'hora':>5}  {'BPM':>4}  {sport.unit:>4}  {'tú':>4}  {'sinc.':>5}  canción")
    for r in results:
        beat = f"{r.eff_bpm / sport.music_per_cadence:4.0f}" if r.eff_bpm else "   ?"
        sync = f"{r.sync:5.0%}" if r.sync is not None else "    ?"
        flag = "  ← no te arrastra" if r.sync is not None and r.sync < 0.25 else ""
        print(f"{r.played.start.astimezone():%H:%M}  {r.bpm or 0:4.0f}  {beat}  {r.cadence:4.0f}  {sync}  "
              f"{r.played.track.label}{flag}")
    scored = [r for r in results if r.sync is not None]
    if scored:
        total = sum(r.seconds for r in scored)
        print(f"\nSincronía global: {sum(r.sync * r.seconds for r in scored) / total:.0%} "
              f"(±{args.tolerance:g} {sport.unit})")
    if not args.no_save:
        key = f"{Path(args.activity).name}@{t0.isoformat()}"
        store.save_sync([(r.played.track.id, key, sport.key, r.bpm, r.eff_bpm, r.cadence, r.sync, r.seconds)
                         for r in results])
        print("Guardado: los próximos `build` preferirán las canciones que mejor te sincronizan.")


def cmd_coverage(args: argparse.Namespace) -> None:
    tracks, _ = _collect(args.source, args.playlist)
    store = BpmStore()
    if args.retry_missing:
        print(f"Reintentando {store.forget_missing()} pistas sin BPM.", file=sys.stderr)
    pool = _with_bpm(tracks, store, fetch=True)
    print(f"{len(pool)}/{len(tracks)} canciones con BPM ({100 * len(pool) / max(len(tracks), 1):.0f} %)")
    buckets: dict[int, int] = {}
    for _, bpm in pool:
        eff = bpm * 2 if bpm < 110 else bpm  # vista "para correr"
        buckets[int(eff // 5 * 5)] = buckets.get(int(eff // 5 * 5), 0) + 1
    for b in sorted(buckets):
        print(f"  {b}-{b + 4}: {'█' * buckets[b]} {buckets[b]}")
    if args.missing:
        known = {t.id for t, _ in pool}
        print("\nSin BPM (añádelas a bpm_overrides.csv como key,bpm):")
        for t in tracks:
            if t.id not in known:
                print(f"  {t.id}  {t.label}")


def cmd_presets() -> None:
    for s in SPORTS.values():
        targets = ", ".join(f"{k}={v:g}" for k, v in s.targets.items())
        print(f"{s.name} (--sport {s.key}, {s.unit}; BPM = {s.unit} × {s.music_per_cadence:g})")
        print(f"  objetivos: {targets}")
        for k, v in s.presets.items():
            print(f"  {k:18} {v}")
        print()
    for s in (SPORTS["run"], SPORTS["spin"]):
        print(f"Ejercicios de {s.name.lower()}{' y bici' if s.key == 'spin' else ''} "
              f"(una canción cada uno salvo warmup/cooldown; cadencia propia con ejercicio:N):")
        for d in s.drills.values():
            print(f"  {d.key:11} {d.cadence:>4g} {s.unit}  {d.name} — {d.notes}")
        print()
    print("Repeticiones: Nx(...), p. ej. 5x(3@rep,2@jog)")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="runmusic", description="Playlists de Spotify al ritmo de tu cadencia.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("login", help="Autorizar la app en tu cuenta de Spotify")
    sub.add_parser("presets", help="Ver deportes, objetivos, presets y ejercicios")

    def sources(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--source", nargs="*", default=["saved", "top"], choices=["saved", "top"],
                        help="Fuentes de canciones (por defecto: saved top)")
        sp.add_argument("--playlist", action="append", default=[],
                        help="URL/ID de una playlist como fuente adicional (repetible)")

    def sport_arg(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--sport", default="run", choices=list(SPORTS), help="Deporte (por defecto run)")

    b = sub.add_parser("build", help="Generar la playlist")
    b.add_argument("plan", nargs="?", help="Preset o fases 'MIN@OBJETIVO,…' (cadencia, Z1–Z5, ejercicio, rampa A~B)")
    sport_arg(b)
    sources(b)
    b.add_argument("--gpx", help="Ruta GPX: el plan sale del desnivel (pensado para --sport trail)")
    b.add_argument("--flat-pace", default="6:30", help="Tu ritmo en llano para estimar tiempos de la ruta (min:seg/km)")
    b.add_argument("--tolerance", type=float, help="± BPM musicales aceptados (por defecto, el del deporte)")
    b.add_argument("--max-per-artist", type=int, default=2, help="Máximo de canciones por artista (por defecto 2)")
    b.add_argument("--half-time-penalty", type=float, default=0.5,
                   help="Castigo a canciones que solo encajan a doble/medio tiempo (0 = ninguno)")
    b.add_argument("--no-explicit", action="store_true", help="Excluir canciones explícitas")
    b.add_argument("--ignore-feedback", action="store_true", help="No usar la sincronía medida con `feedback`")
    b.add_argument("--sheet", help="Guardar la ficha de la sesión en Markdown (ideal para spinning)")
    b.add_argument("--name", help="Nombre de la playlist")
    b.add_argument("--public", action="store_true", help="Crear como pública")
    b.add_argument("--seed", type=int, help="Semilla para resultados reproducibles")
    b.add_argument("--dry-run", action="store_true", help="Mostrar la selección sin crear la playlist")
    b.add_argument("--offline", action="store_true", help="Usar solo BPM ya en caché/overrides")

    f = sub.add_parser("feedback", help="Comparar lo que sonó con tu cadencia real (GPX/TCX de Strava)")
    f.add_argument("activity", help="GPX o TCX de la actividad, con hora y cadencia por punto")
    sport_arg(f)
    f.add_argument("--playlist", help="Limitar a esta playlist (o usarla con --in-order)")
    f.add_argument("--in-order", action="store_true",
                   help="Suponer que la playlist sonó entera y en orden desde el inicio (sin historial de Spotify)")
    f.add_argument("--played-at", choices=["end", "start"], default="end",
                   help="Si el played_at de Spotify marca el fin (por defecto) o el inicio de cada canción")
    f.add_argument("--tolerance", type=float, default=3, help="± cadencia para contar como sincronizado")
    f.add_argument("--cadence-scale", type=float, help="Multiplicar la cadencia del archivo (auto: ×2 si viene por pierna)")
    f.add_argument("--no-save", action="store_true", help="No guardar la sincronía")

    c = sub.add_parser("coverage", help="Cuántas de tus canciones tienen BPM y su distribución")
    sources(c)
    c.add_argument("--missing", action="store_true", help="Listar las que no tienen BPM")
    c.add_argument("--retry-missing", action="store_true", help="Volver a buscar las que no se encontraron")

    args = p.parse_args(argv)
    if args.cmd == "login":
        spotify.login()
    elif args.cmd == "presets":
        cmd_presets()
    elif args.cmd == "build":
        cmd_build(args)
    elif args.cmd == "feedback":
        cmd_feedback(args)
    elif args.cmd == "coverage":
        cmd_coverage(args)
