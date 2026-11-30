"""Extrae dos ventanas contiguas del CSV privado para la demostración local."""

from __future__ import annotations

import argparse
import csv
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
FIELDS = (
    "Fecha", "Hora", "Tablero", "Punto de Medicion", "Dispositivo",
    "Potencia activa total", "Potencia reactiva total",
)
POINTS = {
    "tgtr2tfaa", "llavegeneraltgtr1", "llavegeneraltgetr1", "chiller1", "chiller2",
    "tfvm", "tablerotdfe", "tablerotda1alumbradoprimerpiso", "tablerotda2alumbradosegundopiso",
    "tablerotda3alumbradotercerpiso", "tablerotda4alumbradocuartopiso",
}
OUTPUTS = ("corte_a_historico.csv", "corte_b_iot_vivo.csv")


def default_source() -> Path:
    candidates = sorted((ROOT / "data_raw").glob("*.csv"))
    if len(candidates) != 1:
        raise SystemExit("Especifica un CSV privado con --source cuando no haya exactamente uno en data_raw/.")
    return candidates[0]


def ensure_private_output() -> Path:
    destination = ROOT / "output" / "demo_slices"
    if destination.resolve() != destination:
        raise SystemExit("La carpeta de salida privada no puede redirigir a otra ubicación.")
    paths = [str((destination / name).relative_to(ROOT)) for name in OUTPUTS]
    staged = subprocess.check_output(["git", "ls-files", "--", *paths], cwd=ROOT, text=True)
    if staged.strip() or any(subprocess.run(
        ["git", "check-ignore", "--quiet", "--", path], cwd=ROOT, check=False,
    ).returncode != 0 for path in paths):
        raise SystemExit("Las dos salidas deben estar ignoradas por Git y fuera de su índice.")
    destination.mkdir(parents=True, exist_ok=True)
    return destination


def extract(source: Path, start_live: datetime) -> None:
    destination = ensure_private_output()
    start_history, end_live = start_live - timedelta(days=2), start_live + timedelta(hours=6)
    first_day, last_day = start_history.date().isoformat(), end_live.date().isoformat()
    counts = [0, 0]
    observed: list[set[datetime]] = [set(), set()]

    with TemporaryDirectory(dir=destination) as temp:
        paths = [Path(temp) / name for name in OUTPUTS]
        with (source.open(encoding="cp1252", errors="replace", newline="") as input_file,
              paths[0].open("w", encoding="utf-8", newline="") as outfile_a,
              paths[1].open("w", encoding="utf-8", newline="") as outfile_b):
            reader = csv.reader(input_file)
            headers = [name.removeprefix("ï»¿") for name in next(reader)]
            indices = [headers.index(name) for name in FIELDS]
            last_index = max(indices)
            writers = [csv.writer(stream, lineterminator="\n") for stream in (outfile_a, outfile_b)]
            for writer in writers:
                writer.writerow(FIELDS)
            for row in reader:
                if len(row) <= last_index or not first_day <= row[indices[0]] <= last_day:
                    continue
                point = "".join(ch for ch in row[indices[3]].lower() if ch.isascii() and ch.isalnum())
                if point not in POINTS:
                    continue
                try:
                    ts = datetime.fromisoformat(f"{row[indices[0]]}T{row[indices[1]]}")
                except ValueError:
                    continue
                if not start_history <= ts < end_live:
                    continue
                cut = int(ts >= start_live)
                projected = [row[index] for index in indices]
                if cut == 0:
                    # El histórico necesita la clase del medidor para interpretar sus unidades.
                    projected[4] = "4000A" if "4000A" in projected[4] else "600A"
                writers[cut].writerow(projected)
                counts[cut] += 1
                observed[cut].add(ts.replace(minute=ts.minute // 15 * 15, second=0, microsecond=0))

        for window, start, expected in zip(observed, (start_history, start_live), (192, 24)):
            if window != {start + timedelta(minutes=15 * i) for i in range(expected)}:
                raise SystemExit("El CSV no cubre todos los intervalos esperados de las dos ventanas solicitadas.")
        for index, path in enumerate(paths):
            destination_path = destination / path.name
            path.replace(destination_path)
            window_start, window_end = (start_history, start_live) if index == 0 else (start_live, end_live)
            print(f"{path.name} | {window_start:%Y-%m-%d %H:%M} a {window_end:%Y-%m-%d %H:%M} (fin exclusivo, Lima) "
                  f"| {len(observed[index])} bloques | {counts[index]} lecturas | {destination_path.stat().st_size:,} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="CSV privado del reto")
    parser.add_argument("--start-live", type=datetime.fromisoformat, default=datetime(2026, 7, 25, 18),
                        help="Inicio del Corte B en hora de Lima, p. ej. 2026-07-25T18:00")
    args = parser.parse_args()
    if args.start_live.tzinfo or args.start_live.minute % 15 or args.start_live.second or args.start_live.microsecond:
        parser.error("--start-live debe ser hora local de Lima alineada a 15 minutos")
    extract((args.source or default_source()).resolve(strict=True), args.start_live)
