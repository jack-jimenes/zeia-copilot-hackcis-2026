"""Comportamientos atípicos por circuito sobre la telemetría de 15 minutos, y consumo nocturno evitable.

Método (causal: cada intervalo se compara solo con lecturas anteriores, por eso funciona igual en vivo):

- Se analizan los circuitos hoja (sin submedidores propios) y, cuando pesa, el resto sin medidor de un tablero
  (tablero menos sus circuitos medidos). Así cada kWh se atribuye a un solo lugar.
- Lo habitual de un intervalo es la mediana del mismo circuito, el mismo día de la semana y la misma hora en las
  8 semanas previas (al menos 4). La dispersión es 1,4826 × MAD, con piso del 5 % de lo habitual o 0,5 kW.
- Un intervalo es atípico si supera lo habitual en 4 dispersiones o más y en al menos 2 kW y 30 %.
  Un evento son 2 o más intervalos atípicos seguidos (30 min) que suman 10 kWh o más de exceso.
  Una caída atípica exige 4 dispersiones, 5 kW y 50 % por debajo de lo habitual durante 1 hora o más.
- Los eventos del mismo circuito separados por menos de 30 horas se agrupan en un episodio.
- El impacto en soles usa los precios del recibo del mes (o del último recibo anterior): kWh en exceso × precio de la
  banda horaria. Si el evento cubre el intervalo de la demanda coincidente impresa en el recibo, se suma el cargo de
  potencia de ese exceso.
- Consumo nocturno evitable (23:00–07:00): lo consumido cada noche por encima de las noches más eficientes del propio
  circuito (percentil 10 de las noches completas del mes y las 4 semanas previas).
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from functools import lru_cache
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from typing import Any

import duckdb

from app.services.storage import storage

QUARTER = timedelta(minutes=15)
BASELINE_WEEKS = 8
MIN_WEEKS = 4
Z_HIGH = 4.0
MIN_EXCESS_KW = 2.0
MIN_EXCESS_SHARE = 0.30
MIN_INTERVALS = 2
MIN_EXCESS_KWH = 10.0
DROP_MIN_KW = 5.0
DROP_SHARE = 0.50
DROP_MIN_INTERVALS = 4
EPISODE_GAP = timedelta(hours=30)
NIGHT_POOL_DAYS = 28
NIGHT_MIN_POOL = 7
NIGHT_PERCENTILE = 0.10
SITE = "__sede"
RESIDUAL = "__resto"
METHOD = {
    "baseline": f"Mediana del mismo día de la semana y hora en las {BASELINE_WEEKS} semanas previas (mínimo {MIN_WEEKS}).",
    "threshold": (f"{Z_HIGH:g} desviaciones robustas y al menos {MIN_EXCESS_KW:g} kW y {MIN_EXCESS_SHARE:.0%} sobre lo habitual, "
                  f"durante {MIN_INTERVALS * 15} minutos o más."),
    "night": "Exceso sobre las noches más eficientes del propio circuito (percentil 10 del mes y las 4 semanas previas).",
}
_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre")
_lock = RLock()


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 19 * l) // 433
    month = (h + l - 7 * m + 90) // 25
    return date(year, month, (h + l - 7 * m + 33 * month + 19) % 32)


def holidays(year: int) -> dict[date, str]:
    """Feriados nacionales del Perú."""
    fixed = {(1, 1): "Año Nuevo", (5, 1): "Día del Trabajo", (6, 7): "Batalla de Arica y Día de la Bandera",
             (6, 29): "San Pedro y San Pablo", (7, 23): "Día de la Fuerza Aérea", (7, 28): "Fiestas Patrias",
             (7, 29): "Fiestas Patrias", (8, 6): "Batalla de Junín", (8, 30): "Santa Rosa de Lima",
             (10, 8): "Combate de Angamos", (11, 1): "Todos los Santos", (12, 8): "Inmaculada Concepción",
             (12, 9): "Batalla de Ayacucho", (12, 25): "Navidad"}
    days = {date(year, month, day): name for (month, day), name in fixed.items()}
    easter = _easter(year)
    days[easter - timedelta(days=3)] = "Jueves Santo"
    days[easter - timedelta(days=2)] = "Viernes Santo"
    return days


def band(ts: datetime) -> str:
    if ts.hour >= 23 or ts.hour < 7:
        return "nocturno"
    return "hora_punta" if 18 <= ts.hour <= 22 else "comercial"


def _load(content: bytes) -> dict[str, Any]:
    with TemporaryDirectory() as folder, duckdb.connect(config={"threads": "2"}) as con:
        path = Path(folder) / "silver.parquet"
        path.write_bytes(content)
        con.execute("CREATE TEMP TABLE silver AS SELECT * FROM read_parquet(?)", [str(path)])
        con.execute("""
            CREATE TEMP TABLE meta AS
            SELECT circuit_code, any_value(parent_code) AS parent_code, any_value(floor_number) AS floor_number,
                   any_value(area_id) AS area_id, bool_or(included_in_total) AS in_total,
                   bool_or(included_in_floor) AS in_floor
            FROM silver GROUP BY 1
        """)
        con.execute("""
            CREATE TEMP TABLE feeders AS
            SELECT DISTINCT parent_code AS code FROM meta WHERE parent_code IN (SELECT circuit_code FROM meta)
        """)
        con.execute("""
            CREATE TEMP TABLE kid_sum AS
            SELECT parent_code AS code, ts15, sum(avg_kw) AS kids_kw FROM silver
            WHERE parent_code IN (SELECT code FROM feeders) GROUP BY 1, 2
        """)
        # Balance tablero vs. circuitos: si los circuitos suman más que su tablero, sus medidores sobreestiman y se
        # ajustan a la medición del tablero; si suman menos, la diferencia es carga sin medidor propio.
        balance = con.execute("""
            SELECT f.code, sum(p.avg_kw) AS parent_kw, sum(k.kids_kw) AS kids_kw,
                   median(p.avg_kw - k.kids_kw) AS residual, median(p.avg_kw) AS parent_median
            FROM feeders f JOIN silver p ON p.circuit_code = f.code JOIN kid_sum k ON k.code = f.code AND k.ts15 = p.ts15
            GROUP BY 1
        """).fetchall()
        scales, residuals, quality = {}, [], []
        for code, parent_kw, kids_kw, residual, parent_median in balance:
            ratio = parent_kw / kids_kw if kids_kw and kids_kw > 0 else None
            if ratio is not None and ratio < 0.98:
                scales[code] = ratio
                quality.append({"board": code, "kind": "submedicion_ajustada", "ratio": round(ratio, 4),
                                "detail": f"Sus circuitos suman {100 / ratio - 100:.1f} % más que el tablero; se ajustan "
                                          "a la medición del tablero."})
            elif residual is not None and residual >= max(2.0, 0.10 * (parent_median or 0)):
                residuals.append(code)
                quality.append({"board": code, "kind": "carga_sin_medidor", "residual_kw": round(residual, 2),
                                "detail": f"{residual:.1f} kW típicos del tablero no tienen medidor propio."})
        con.execute("CREATE TEMP TABLE scales(code VARCHAR, scale DOUBLE)")
        if scales:
            con.executemany("INSERT INTO scales VALUES (?, ?)", list(scales.items()))
        con.execute("CREATE TEMP TABLE residual_boards(code VARCHAR)")
        if residuals:
            con.executemany("INSERT INTO residual_boards VALUES (?)", [(code,) for code in residuals])
        con.execute(f"""
            CREATE TEMP TABLE series AS
            SELECT s.circuit_code AS code, s.ts15, s.avg_kw * coalesce(sc.scale, 1) AS kw
            FROM silver s JOIN meta m USING (circuit_code) LEFT JOIN scales sc ON sc.code = s.parent_code
            WHERE s.circuit_code NOT IN (SELECT code FROM feeders) AND (m.parent_code IS NOT NULL OR m.in_total OR m.in_floor)
            UNION ALL
            SELECT p.circuit_code || '{RESIDUAL}', p.ts15, greatest(p.avg_kw - k.kids_kw, 0)
            FROM silver p JOIN kid_sum k ON k.code = p.circuit_code AND k.ts15 = p.ts15
            WHERE p.circuit_code IN (SELECT code FROM residual_boards)
            UNION ALL
            SELECT '{SITE}', ts15, sum(avg_kw) FROM silver WHERE included_in_total GROUP BY ts15
        """)
        con.execute(f"""
            CREATE TEMP TABLE scored AS
            WITH base AS (
                SELECT *, CAST(date_part('isodow', ts15) AS INTEGER) AS dow,
                       CAST(date_part('hour', ts15) * 4 + date_part('minute', ts15) / 15 AS INTEGER) AS slot
                FROM series
            ), windowed AS (
                SELECT *, median(kw) OVER w AS expected, mad(kw) OVER w AS mad, count(kw) OVER w AS n
                FROM base WINDOW w AS (PARTITION BY code, dow, slot ORDER BY ts15
                    RANGE BETWEEN INTERVAL {BASELINE_WEEKS * 7} DAYS PRECEDING AND INTERVAL 1 DAYS PRECEDING)
            )
            SELECT code, ts15, kw, expected, n,
                   (kw - expected) / greatest(1.4826 * mad, 0.05 * expected, 0.5) AS z
            FROM windowed
        """)
        flags = con.execute(f"""
            SELECT code, ts15, kw, expected, z FROM scored
            WHERE code <> '{SITE}' AND n >= {MIN_WEEKS} AND (
                (z >= {Z_HIGH} AND kw - expected >= greatest({MIN_EXCESS_KW}, {MIN_EXCESS_SHARE} * expected))
                OR (z <= -{Z_HIGH} AND expected - kw >= greatest({DROP_MIN_KW}, {DROP_SHARE} * expected)))
            ORDER BY code, ts15
        """).fetchall()
        # Hora punta: carga de la sede y de cada circuito, para leer el intervalo de la demanda coincidente del recibo.
        peak_rows = con.execute(f"""
            SELECT ts15, code, kw, if(n >= {MIN_WEEKS}, expected, NULL) FROM scored
            WHERE date_part('hour', ts15) BETWEEN 18 AND 22
        """).fetchall()
        nights = con.execute(f"""
            SELECT code, CAST(ts15 - INTERVAL 7 HOUR AS DATE) AS night, sum(kw) * 0.25 AS kwh, count(*) AS n
            FROM series WHERE code <> '{SITE}' AND (date_part('hour', ts15) >= 23 OR date_part('hour', ts15) < 7)
            GROUP BY 1, 2 HAVING count(*) = 32 ORDER BY 1, 2
        """).fetchall()
        meta = {row[0]: {"parent_code": row[1], "floor_number": row[2], "area_id": row[3]}
                for row in con.execute("SELECT circuit_code, parent_code, floor_number, area_id FROM meta").fetchall()}
        last = con.execute("SELECT max(ts15) FROM silver").fetchone()[0]
        codes = [row[0] for row in con.execute(f"SELECT DISTINCT code FROM series WHERE code <> '{SITE}' ORDER BY 1").fetchall()]
    peaks: dict[datetime, dict[str, tuple[float, float | None]]] = {}
    for ts, code, kw, expected in peak_rows:
        peaks.setdefault(ts, {})[code] = (kw, expected)
    for code in residuals:
        meta[code + RESIDUAL] = {**meta[code], "parent_code": code, "residual": True}
    return {"flags": flags, "peaks": peaks, "nights": nights, "meta": meta, "quality": quality, "last": last,
            "codes": codes}


@lru_cache(maxsize=4)
def _analysis(key: str, revision: str) -> dict[str, Any] | None:
    content = storage.get_asset(key)
    return _load(content) if content else None


def analysis(key: str | None, revision: str = "") -> dict[str, Any] | None:
    if not key:
        return None
    with _lock:
        try:
            return _analysis(key, revision)
        except duckdb.Error:
            return None


def _runs(flags: list[tuple], cutoff: datetime | None) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for code, ts, kw, expected, z in flags:
        if cutoff is not None and ts >= cutoff:
            continue
        kind = "exceso" if z > 0 else "caida"
        if current and current["code"] == code and current["kind"] == kind and ts - current["points"][-1][0] == QUARTER:
            current["points"].append((ts, kw, expected, z))
            continue
        current = {"code": code, "kind": kind, "points": [(ts, kw, expected, z)]}
        runs.append(current)
    kept = []
    for run in runs:
        points = run["points"]
        excess = sum(kw - expected for _, kw, expected, _ in points) * 0.25
        if run["kind"] == "exceso" and (len(points) < MIN_INTERVALS or excess < MIN_EXCESS_KWH):
            continue
        if run["kind"] == "caida" and len(points) < DROP_MIN_INTERVALS:
            continue
        # Detectar el evento completo, pero asignar cada intervalo al mes en que ocurrió.
        for _, part in groupby(points, key=lambda point: (point[0].year, point[0].month)):
            kept.append({**run, "points": list(part)})
    return kept


def _fmt_day(day: date) -> str:
    return f"{_WEEKDAYS[day.weekday()]} {day.day} de {_MONTHS[day.month - 1]}"


def _impact(points: list[tuple], rates: dict[str, dict] | None, coincident: dict[str, datetime]) -> dict[str, Any]:
    energy_pen, priced, demand_pen, hit_kw, risk_kw, sources = 0.0, True, 0.0, None, 0.0, set()
    for ts, kw, expected, _ in points:
        excess = max(kw - expected, 0.0)
        ym = ts.strftime("%Y-%m")
        rate = (rates or {}).get(ym)
        hp = 18 <= ts.hour <= 22
        if hp:
            risk_kw = max(risk_kw, excess)
        if not rate:
            priced = False
            continue
        sources.add(rate["source_ym"])
        energy_pen += excess * 0.25 * (rate["hp"] if hp else rate["hfp"])
        stamp = coincident.get(ym)
        # El registro de demanda de 15 minutos se rotula con la hora en que termina.
        if stamp is not None and ts + QUARTER == stamp and rate.get("kw_hp"):
            hit_kw = excess
            demand_pen = excess * rate["kw_hp"]
    return {
        "energy_pen": round(energy_pen, 2) if priced else None,
        "demand_pen": round(demand_pen, 2) if hit_kw is not None else 0.0,
        "impact_pen": round(energy_pen + demand_pen, 2) if priced else None,
        "coincident_hit_kw": round(hit_kw, 2) if hit_kw is not None else None,
        "peak_risk_kw": round(risk_kw, 2),
        "rate_source_ym": sorted(sources)[-1] if sources else None,
    }


def _describe(run: dict[str, Any], name: str) -> str:
    points = run["points"]
    start, end = points[0][0], points[-1][0] + QUARTER
    observed = sum(point[1] for point in points) / len(points)
    expected = sum(point[2] for point in points) / len(points)
    when = (f"el {_fmt_day(start.date())} entre {start:%H:%M} y {end:%H:%M}" if start.date() == (end - QUARTER).date()
            else f"desde el {_fmt_day(start.date())} {start:%H:%M} hasta el {_fmt_day(end.date())} {end:%H:%M}")
    verb = "consumió" if run["kind"] == "exceso" else "bajó a"
    return (f"{name} {verb} {observed:,.1f} kW en promedio {when}, cuando lo habitual un "
            f"{_WEEKDAYS[start.weekday()]} a esa hora es {expected:,.1f} kW.")


def _episodes(runs: list[dict[str, Any]], data: dict, names: dict[str, dict], rates: dict | None,
              coincident: dict[str, datetime], latest: datetime | None) -> list[dict[str, Any]]:
    grouped: list[list[dict[str, Any]]] = []
    for run in runs:
        # La franja es donde cae la mayor parte del desvío: unas luces encendidas de 22:45 a 09:45 son nocturnas.
        weight: dict[str, float] = {}
        for ts, kw, expected, _ in run["points"]:
            weight[band(ts)] = weight.get(band(ts), 0.0) + abs(kw - expected)
        run["band"] = max(weight, key=weight.get)
    for run in sorted(runs, key=lambda item: (item["code"], item["kind"], item["band"], item["points"][0][0])):
        last = grouped[-1][-1] if grouped else None
        if (last and last["code"] == run["code"] and last["kind"] == run["kind"] and last["band"] == run["band"]
                and last["points"][0][0].strftime("%Y-%m") == run["points"][0][0].strftime("%Y-%m")
                and run["points"][0][0] - (last["points"][-1][0] + QUARTER) <= EPISODE_GAP):
            grouped[-1].append(run)
        else:
            grouped.append([run])
    episodes = []
    for group in grouped:
        code, kind = group[0]["code"], group[0]["kind"]
        meta = data["meta"].get(code, {})
        base_code = code.removesuffix(RESIDUAL)
        info = names.get(base_code, {})
        parent = names.get(meta.get("parent_code") or "", {})
        name = (f"{info.get('raw_code', base_code)} · cargas sin medidor propio" if meta.get("residual")
                else info.get("friendly_name", base_code))
        points = [point for run in group for point in run["points"]]
        start, end = points[0][0], points[-1][0] + QUARTER
        holiday_names = sorted({holidays(day.year).get(day) for day in {point[0].date() for point in points}} - {None})
        impact = _impact(points, rates, coincident) if kind == "exceso" else {
            "energy_pen": 0.0, "demand_pen": 0.0, "impact_pen": 0.0, "coincident_hit_kw": None,
            "peak_risk_kw": 0.0, "rate_source_ym": None}
        observed = sum(point[1] for point in points) / len(points)
        expected = sum(point[2] for point in points) / len(points)
        # Se describe la ocurrencia de mayor desvío; el episodio informa cuántas veces se repitió.
        largest = max(group, key=lambda run: abs(sum(point[1] - point[2] for point in run["points"])))
        summary = _describe(largest, name)
        if len(group) > 1:
            summary += (f" Se repitió {len(group)} veces entre el {_fmt_day(start.date())} "
                        f"y el {_fmt_day((end - QUARTER).date())}.")
        if holiday_names:
            summary += f" Coincide con feriado ({', '.join(holiday_names)})."
        episodes.append({
            "event_id": f"{code}-{kind}-{start:%Y%m%d%H%M}",
            "kind": kind, "circuit_id": code, "circuit_code": info.get("raw_code", base_code),
            "name": name, "is_residual": bool(meta.get("residual")),
            "board_code": parent.get("raw_code") or meta.get("parent_code"),
            "floor_number": meta.get("floor_number"), "area_id": meta.get("area_id"),
            "start": start.isoformat(), "end": end.isoformat(), "ym": start.strftime("%Y-%m"),
            "band": group[0]["band"], "occurrences": len(group),
            "windows": [{"start": run["points"][0][0].isoformat(), "end": (run["points"][-1][0] + QUARTER).isoformat()}
                        for run in group[-12:]],
            "duration_min": len(points) * 15,
            "observed_kw": round(observed, 2), "expected_kw": round(expected, 2),
            "peak_kw": round(max(point[1] for point in points), 2),
            "excess_kwh": round(sum(max(point[1] - point[2], 0) for point in points) * 0.25, 1) if kind == "exceso" else 0.0,
            "deficit_kwh": round(sum(max(point[2] - point[1], 0) for point in points) * 0.25, 1) if kind == "caida" else 0.0,
            "z_max": round(max(abs(point[3]) for point in points), 1),
            **impact,
            "ongoing": latest is not None and points[-1][0] == latest,
            "holidays": holiday_names, "summary": summary,
        })
    episodes.sort(key=lambda row: (-(row["impact_pen"] or 0), -row["excess_kwh"], row["start"]))
    return episodes


def _percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * share
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def night_waste(data: dict, month: str, cutoff: datetime | None, names: dict[str, dict],
                rate: dict | None) -> dict[str, Any]:
    """Noches del mes por encima de las noches más eficientes de cada circuito."""
    by_code: dict[str, list[tuple[date, float]]] = {}
    for code, night, kwh, _ in data["nights"]:
        # Una noche cuenta cuando terminó (07:00 del día siguiente) antes del corte.
        if cutoff is not None and datetime.combine(night + timedelta(days=1), datetime.min.time()) + timedelta(hours=7) > cutoff:
            continue
        by_code.setdefault(code, []).append((night, kwh))
    first = date(int(month[:4]), int(month[5:7]), 1)
    pool_start = first - timedelta(days=NIGHT_POOL_DAYS)
    circuits = []
    for code, rows in by_code.items():
        current = [kwh for night, kwh in rows if night.strftime("%Y-%m") == month]
        pool = [kwh for night, kwh in rows if pool_start <= night and night.strftime("%Y-%m") <= month]
        if not current or len(pool) < NIGHT_MIN_POOL:
            continue
        best = _percentile(pool, NIGHT_PERCENTILE)
        avoidable = sum(max(kwh - best, 0.0) for kwh in current)
        meta = data["meta"].get(code, {})
        base_code = code.removesuffix(RESIDUAL)
        info = names.get(base_code, {})
        circuits.append({
            "circuit_id": code, "circuit_code": info.get("raw_code", base_code),
            "name": (f"{info.get('raw_code', base_code)} · cargas sin medidor propio" if meta.get("residual")
                     else info.get("friendly_name", base_code)),
            "area_id": meta.get("area_id"), "floor_number": meta.get("floor_number"),
            "nights": len(current), "night_kwh": round(sum(current), 1),
            "avg_night_kw": round(sum(current) / len(current) / 8, 2), "best_night_kw": round(best / 8, 2),
            "avoidable_kwh": round(avoidable, 1),
            "avoidable_pen": round(avoidable * rate["hfp"], 2) if rate else None,
        })
    circuits.sort(key=lambda row: -row["avoidable_kwh"])
    total = sum(row["avoidable_kwh"] for row in circuits)
    return {"month": month, "circuits": circuits, "avoidable_kwh": round(total, 1),
            "avoidable_pen": round(total * rate["hfp"], 2) if rate else None,
            "nights": max((row["nights"] for row in circuits), default=0), "method": METHOD["night"]}


def coincident_load(data: dict, stamp: datetime | None, names: dict[str, dict]) -> dict[str, Any] | None:
    """Carga medida en el intervalo de la demanda coincidente del recibo frente a lo habitual a esa hora."""
    if stamp is None:
        return None
    rows = data["peaks"].get(stamp - QUARTER)
    if not rows or SITE not in rows:
        return None
    site_kw, site_expected = rows[SITE]
    circuits = []
    for code, (kw, expected) in rows.items():
        if code == SITE:
            continue
        meta = data["meta"].get(code, {})
        base_code = code.removesuffix(RESIDUAL)
        info = names.get(base_code, {})
        circuits.append({
            "circuit_id": code, "circuit_code": info.get("raw_code", base_code),
            "name": (f"{info.get('raw_code', base_code)} · cargas sin medidor propio" if meta.get("residual")
                     else info.get("friendly_name", base_code)),
            "area_id": meta.get("area_id"), "kw": round(kw, 2),
            "expected_kw": round(expected, 2) if expected is not None else None,
            "excess_kw": round(max(kw - expected, 0), 2) if expected is not None else None,
        })
    circuits.sort(key=lambda row: -row["kw"])
    return {"at": stamp.isoformat(), "interval_start": (stamp - QUARTER).isoformat(), "site_kw": round(site_kw, 2),
            "expected_kw": round(site_expected, 2) if site_expected is not None else None,
            "excess_kw": round(max(site_kw - site_expected, 0), 2) if site_expected is not None else None,
            "circuits": circuits}


def report(data: dict | None, *, month: str, cutoff: datetime | None, names: dict[str, dict],
           rates: dict[str, dict] | None, coincident: dict[str, datetime], live: bool = False) -> dict[str, Any] | None:
    """Anomalías del mes (y las en curso al corte) con su impacto."""
    if data is None:
        return None
    latest = (cutoff - QUARTER) if cutoff is not None else None
    if latest is not None and data["last"] is not None and latest > data["last"]:
        latest = data["last"]
    episodes = _episodes(_runs(data["flags"], cutoff), data, names, rates, coincident, latest)
    months: dict[str, dict[str, Any]] = {}
    annual_highlights: dict[str, dict[str, Any]] = {}
    for row in episodes:
        bucket = months.setdefault(row["ym"], {"ym": row["ym"], "events": 0, "drops": 0, "excess_kwh": 0.0,
                                               "impact_pen": 0.0, "priced": True})
        if row["kind"] == "caida":
            bucket["drops"] += 1
            continue
        # Los episodios ya vienen ordenados por impacto en soles y, a igualdad, por kWh.
        annual_highlights.setdefault(row["ym"][:4], row)
        bucket["events"] += 1
        bucket["excess_kwh"] = round(bucket["excess_kwh"] + row["excess_kwh"], 1)
        if row["impact_pen"] is None:
            bucket["priced"] = False
        else:
            bucket["impact_pen"] = round(bucket["impact_pen"] + row["impact_pen"], 2)
    selected = [row for row in episodes if row["ym"] == month]
    ongoing = [row for row in episodes if row["ongoing"]]
    # Intervalo más reciente marcado como atípico aunque aún no complete un evento: vigilancia en vivo.
    watch = []
    if latest is not None:
        index = {code: i for i, code in enumerate(names)}
        for code, ts, kw, expected, z in data["flags"]:
            if ts == latest and z > 0 and not any(row["circuit_id"] == code for row in ongoing):
                base_code = code.removesuffix(RESIDUAL)
                info = names.get(base_code, {})
                watch.append({"circuit_id": code, "name": info.get("friendly_name", base_code), "kw": round(kw, 2),
                              "expected_kw": round(expected, 2), "at": ts.isoformat(), "order": index.get(code, 0)})
    return {
        "method": METHOD, "month": month, "as_of": (latest + QUARTER).isoformat() if latest else (
            (data["last"] + QUARTER).isoformat() if data["last"] else None),
        "live": live,
        "events": selected, "ongoing": ongoing, "watch": watch,
        "months": [months[key] for key in sorted(months)],
        "annual_highlights": annual_highlights,
        "data_quality": data["quality"],
        "circuits_analyzed": len(data["codes"]),
    }


def _timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    for pattern in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(value.strip(), pattern)
        except ValueError:
            continue
    return None


def coincident_stamps(invoices: list[dict]) -> dict[str, datetime]:
    """Hora de la demanda coincidente impresa en cada recibo, solo si cae en el mes facturado."""
    stamps = {}
    for invoice in invoices:
        stamp = _timestamp(invoice.get("demanda_coincidente_ts"))
        if stamp is not None and stamp.strftime("%Y-%m") == invoice.get("ym") and not invoice.get("estimated"):
            stamps[invoice["ym"]] = stamp
    return stamps


def latest_alerts(report_data: dict | None) -> list[dict[str, Any]]:
    """Alertas del último corte: eventos en curso y lecturas atípicas aún en observación."""
    if not report_data or not report_data.get("live"):
        return []
    alerts = []
    for row in report_data["ongoing"]:
        if row["kind"] != "exceso":
            continue
        impact = f" Impacto estimado hasta ahora: S/ {row['impact_pen']:,.2f}." if row["impact_pen"] else ""
        alerts.append({"kind": "anomaly", "event_id": row["event_id"], "title": f"Consumo atípico en {row['name']}",
                       "message": row["summary"] + impact, "observed_kw": row["observed_kw"],
                       "threshold_kw": row["expected_kw"], "band": row["band"]})
    for row in sorted(report_data["watch"], key=lambda item: item["order"]):
        alerts.append({"kind": "watch", "event_id": f"{row['circuit_id']}-{row['at']}",
                       "title": f"En observación: {row['name']}",
                       "message": f"El último corte marcó {row['kw']:,.1f} kW frente a {row['expected_kw']:,.1f} kW habituales.",
                       "observed_kw": row["kw"], "threshold_kw": row["expected_kw"], "band": band(datetime.fromisoformat(row["at"]))})
    return alerts
