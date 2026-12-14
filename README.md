# runmusic

Genera playlists de Spotify cuyas canciones van al ritmo de tu cadencia de carrera (pasos por minuto ≈ BPM).

## Puesta en marcha

1. Crea una app en <https://developer.spotify.com/dashboard> (tier *Personal*, requiere Premium).
   - **Redirect URI:** `http://127.0.0.1:8888/callback` (Spotify no acepta `localhost`).
   - API: *Web API*.
2. `cp .env.example .env` y pon tu `SPOTIFY_CLIENT_ID` (no hace falta el secret).
3. `pip install -r requirements.txt` (solo `requests`).
4. `python -m runmusic login`
5. Opcional, pero recomendable: activa [GetSongBPM](#getsongbpm-más-canciones-con-bpm) para que más canciones tengan BPM.

En el panel de Spotify, añade tu cuenta en **Settings → User Management**. Mientras la app esté en modo desarrollo, solo pueden usarla las cuentas de esa lista; si no, el login falla con 403.

## Uso

```bash
python -m runmusic presets                                   # deportes, zonas, presets y ejercicios
python -m runmusic coverage --missing                        # cuántas canciones tuyas tienen BPM
python -m runmusic build tempo --dry-run                     # ver la selección sin crear nada
python -m runmusic build tempo                               # crear la playlist (privada)
python -m runmusic build "10@Z2,30@156~168,5@Z1" --dry-run    # zonas y rampa
python -m runmusic build spin-30 --sport spin --sheet clase.md   # también spin-45, spin-60
python -m runmusic build --gpx ruta.gpx --sport trail --flat-pace 6:30
python -m runmusic feedback actividad.gpx                    # ¿qué canciones te sincronizaron?
```

Fuentes de canciones: tus guardadas y tus top (por defecto), más las playlists que añadas con `--playlist`.

### Formato del plan

Fases `MINUTOS@OBJETIVO` separadas por comas. El OBJETIVO puede ser:

- una **cadencia** en la unidad del deporte: `20@166` (spm) o `5@90` (rpm)
- una **zona** u objetivo con nombre: `20@Z3`, `15@CLIMB`
- un **ejercicio** de spinning o bici, que ocupa una canción completa: `4@climb`, `3@sprint`
- una **rampa** entre dos objetivos: `30@156~168`, `20@Z2~Z4`. El BPM sube canción a canción.
- un ejercicio de carrera: `3@rep` (serie, 170 spm) o `2@jog` (recuperación, 154 spm). Ocupa una canción, la de duración más parecida.
  - Para cambiar la cadencia de un ejercicio: `3@rep:172`, `4@rep:Z4`.
- **repeticiones** con `Nx(...)`: `5x(3@rep,2@jog)` son cinco series con su recuperación.

Además:

- Como mucho 2 canciones por artista (`--max-per-artist`) y, si se puede, nunca dos seguidas del mismo artista.
- Tus canciones más escuchadas de las últimas semanas (★) tienen preferencia en la fase más dura, y una de ellas la cierra.
- `--no-explicit` deja fuera las canciones explícitas.
- `--half-time-penalty 0` trata igual las canciones a doble tiempo que las de beat real.

## Deportes

| `--sport` | Unidad | BPM musical | Tolerancia | Notas |
|---|---|---|---|---|
| `run` | spm | = spm | ±4 | calibrado con tu Strava (abajo) |
| `trail` | spm | = spm | ±6 (±8 en subida fuerte) | por terreno: STEEP 130, CLIMB 140, FLAT 150, DOWN 166 |
| `spin` | rpm | **= 2 × rpm** | ±6 | cada pie un beat: 128 BPM → 64 rpm |
| `bike` | rpm | = 2 × rpm | ±6 | rodillo; en carretera, mejor por zonas |

### Asfalto (calibrado con tu Strava, ago–dic 2026)

| Ritmo en asfalto | Cadencia media |
|---|---|
| 6:40–7:00 /km (rodaje) | 154–158 spm |
| 5:50–6:10 /km | 158–166 spm |
| 5:10 /km | 166 spm |

Zonas: Z1 154 · Z2 158 · Z3 162 · Z4 166 · Z5 172.

| Preset | Fases (min@spm) |
|---|---|
| suave | 45@158 |
| largo | 10@154, 60@158, 5@154 |
| tempo | 10@156, 25@166, 10@154 |
| series | 12@156, 24@170, 10@154 |
| cadencia | 10@158, 30@165, 5@156 (para subir la cadencia ~4–5 %) |
| progresivo | 10@154, 30@156~168, 5@154 |
| series-5x3 | 10@156, 5x(3@rep, 2@jog), 8@154 |
| series-6x3 | 10@156, 6x(3@rep:172, 2@jog), 8@154 |
| series-4x4 | 10@156, 4x(4@rep:166, 3@jog), 8@154 |

En las **series por canciones** cada serie y cada recuperación es una canción completa: cuando cambia la canción, cambias de ritmo, sin mirar el reloj. Como la canción no dura exactamente lo pedido, una serie de 3 minutos puede salir de 2:40 o de 3:30. Con `--sheet series.md` tienes la lista de qué canción es serie y cuál recuperación.

### Trail

- En montaña la cadencia depende del terreno: tu trail de agosto salió a 134 spm de media.
- En las subidas fuertes no se busca sincronizar. Se pone música **asíncrona y motivante de 125–135 BPM**.
- Con `--gpx` la ruta se trocea por pendiente:
  - subida fuerte: más del 8 %
  - subida: del 3 al 8 %
  - llano
  - bajada
- El tiempo de cada tramo se estima con la función de Tobler, escalada a tu `--flat-pace`.
- Los tramos de menos de 4 minutos se unen con sus vecinos.

### Spinning y bici

- Ejercicios:

  | Ejercicio | rpm |
  |---|---|
  | `warmup` | 85 |
  | `flat` | 90 |
  | `climb` | 65 |
  | `standclimb` | 60 |
  | `sprint` | 105 |
  | `jumps` | 80 |
  | `recovery` | 80 |
  | `cooldown` | 75 |

- Cada ejercicio usa una sola canción, la de duración más parecida, salvo el calentamiento y la vuelta a la calma.
- `--sheet clase.md` genera la ficha de la clase. Para cada canción indica minuto de inicio, ejercicio, canción, BPM, rpm, posición, RPE y notas.

## Feedback: qué canciones te "arrastran"

1. Sal a entrenar con la playlist.
2. En Strava, abre la actividad y usa **⋯ → Exportar GPX**. El archivo trae hora y cadencia por punto.
3. Ejecuta `python -m runmusic feedback actividad.gpx` lo antes posible, porque Spotify solo guarda las 50 últimas reproducciones.

El resultado es una tabla por canción con su BPM, tu cadencia real y el % del tiempo que ibas a ±3 del beat (o de su doble o mitad). Las canciones que no sincronizan quedan marcadas. Detalles:

- **Guardado:** las puntuaciones se guardan, así que el siguiente `build` prefiere las canciones que te funcionan. Usa `--ignore-feedback` para no tenerlas en cuenta.
- **Escucha sin historial** (reloj o modo offline): si la playlist sonó entera y en orden, usa `--playlist <url> --in-order`.
- **Cadencia por pierna:** Strava la guarda así y se detecta sola (se multiplica ×2). Para forzarlo, usa `--cadence-scale`.
- **Desfase:** si ves los tiempos corridos una canción, prueba `--played-at start`.
- **Nuevo permiso:** el feedback necesita `user-read-recently-played`. Si te autenticaste antes de esta versión, repite `python -m runmusic login`.

## Qué música funciona mejor

Según la investigación de Karageorghis (escala BMRI-3), lo que más motiva es, por orden: **ritmo** (beat claro, percusión marcada, 4/4, tempo estable), musicalidad, impacto cultural (que la conozcas) y asociación (letras de esfuerzo). Conviene evitar baladas, intros largas sin batería, cambios de tempo y swing.

| BPM efectivo | Géneros naturales | Uso |
|---|---|---|
| 120–130 | house, disco, funk, pop | calentamiento; subidas de spinning (60–65 rpm) |
| 140–150 | trance, psytrance, pop-rock, hardstyle | trail en subida, rodaje muy suave |
| 150–160 | rock, indie, hip hop a 75–80 (doble) | rodaje |
| 160–170 | pop-punk, indie rock, hip hop o reggaetón a 82–85 (doble) | tempo |
| 170–180 | drum & bass (172–175), punk | series, cadencia, llano de spinning (85–90 rpm) |

## De dónde salen los BPM

Spotify ya no expone `audio-features` a apps nuevas, así que el BPM se busca en este orden:

1. `bpm_overrides.csv` (manual: `key,bpm`, donde key es el ID de Spotify o el ISRC)
2. Caché local (`.runmusic/bpm_cache.sqlite`)
3. Deezer, por ISRC (gratis, sin clave)
4. GetSongBPM, por título y artista, si pones `GETSONGBPM_API_KEY`

Las canciones a medio tempo cuentan como doble: una de 84 BPM sirve para 168.

Comprueba cuántas de tus canciones tienen BPM con `python -m runmusic coverage`. Solo con Deezer suele quedarse bajo (en torno al 20 %), porque Deezer devuelve `bpm: 0` en muchas canciones.

### GetSongBPM: más canciones con BPM

[GetSongBPM](https://getsongbpm.com) es una base de datos gratuita de tempos. runmusic la usa para las canciones que Deezer no tiene.

1. **Pide una clave** en <https://getsongbpm.com/api>.
   - Regístrate con tu email e indica la URL del proyecto. Sirve la de tu fork en GitHub.
   - La clave llega por email o aparece en pantalla.
2. **Ponla en `.env`:**

   ```
   GETSONGBPM_API_KEY=tu_clave
   ```

   `GETSONGBPM_BASE_URL` no hace falta tocarla: por defecto es `https://api.getsong.co`.
3. **Vuelve a buscar las canciones que no tenían BPM.** La caché recuerda las búsquedas fallidas y no las repite salvo que se lo pidas:

   ```bash
   python -m runmusic coverage --retry-missing
   ```

   - Va despacio, a unas 2 peticiones por segundo para respetar la API. Con miles de canciones puede tardar más de una hora.
   - Puedes cortarlo cuando quieras con Ctrl+C: lo encontrado queda en caché. Para seguir, lanza `python -m runmusic coverage` **sin** `--retry-missing`, porque con el flag se vuelve a empezar.
4. **Comprueba el resultado:** `python -m runmusic coverage --missing` muestra el nuevo porcentaje y las canciones que siguen sin BPM.

**Limitaciones**

- **Solo rellena huecos.** Si Deezer ya dio un BPM, aunque sea erróneo, GetSongBPM no se consulta.
- **Puede confundir versiones.** Busca por título y primer artista, no por ISRC, así que puede devolver el tempo de un remix o de una versión en directo.
- **Errores de doble o mitad.** Como Deezer, a veces da la mitad o el doble del tempo real.

### Corregir BPM a mano

Si al escuchar una canción notas que su BPM no cuadra, añádela a `bpm_overrides.csv`. Esa corrección manda sobre cualquier fuente:

```csv
key,bpm
<id_de_spotify>,172
<isrc>,128
```

- `key` es el ID de Spotify (lo que va tras `/track/` en el enlace de la canción) o su ISRC.
- `python -m runmusic coverage --missing` lista los IDs de las canciones sin BPM.

## Tests

```bash
python3 -m unittest discover -s tests
```

## Créditos

- Datos de tempo: [Deezer API](https://developers.deezer.com) y [GetSongBPM](https://getsongbpm.com). GetSongBPM exige este enlace como condición de uso de su API.
