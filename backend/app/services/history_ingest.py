"""Convierte históricos CSV acotados a lecturas de 15 minutos y resúmenes por sede."""

from __future__ import annotations

import csv
import io
import re
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

import duckdb

from app.services.floorplan_generator import floor_plan_key, render_floor_svg
from app.services.plan_extractor import (
    EQUIPMENT_LABELS, MAX_FLOORS, _CODE, _HVAC_METERS, _METER_ALIASES, _equipment, _levels, electrical_meter_code,
    normalize_code,
)
from app.services.storage import storage

_MAIN = {"tgtr2", "tgtr1", "tgetr1"}
_KNOWN_TOP = {**_METER_ALIASES, "llavegeneraltgtr1": "tgtr1", "llavegeneraltgetr1": "tgetr1"}
_MAIN_LABELS = {"tgtr1": "TG-TR1", "tgtr2": "TG-TR2", "tgetr1": "TGE-TR1"}
_MAINS = {"ttatr1": "TTA-TR1", "ttatr1normal": "TTA-TR1 · Red normal",
          "ttatr1emergencia": "TTA-TR1 · Red de emergencia"}
_VOLTAGE_THD_SCREEN_PCT = 8.0
_CURRENT_THD_SCREEN_PCT = 100.0  # La corriente armónica supera la componente fundamental.
_IDENTIFIER = re.compile(r"(?=.*[0-9_-])[A-Z0-9]+(?:[-_][A-Z0-9]+)*", re.I)
_LABELED_CODE = re.compile(r"^(?:tablero|medidor|equipo)\s+([A-Z0-9_-]+)(?:\s|\(|$)", re.I)
_AREA_LABELS = {normalize_code(label): area for area, label in EQUIPMENT_LABELS.items()}


def _field(headers: list[str], *names: str) -> str | None:
    normalized = {normalize_code(header): header for header in headers}
    return next((normalized[name] for name in names if name in normalized), None)


def _identifier(name: str | None) -> str:
    return '"' + name.replace('"', '""') + '"' if name is not None else "NULL"


def _sql_code(value: str) -> str:
    return f"regexp_replace(lower(strip_accents({value})), '[^a-z0-9]', '', 'g')"


def _thd(headers: list[str], kind: str) -> str:
    phases = [_field(headers, f"distorsionarmonicatotalen{kind}delafase{phase}") for phase in "abc"]
    values = [f"try_cast(replace(trim({_identifier(field)}), ',', '.') AS DOUBLE)" for field in phases if field]
    return "greatest(" + ", ".join(f"if(isfinite({value}) AND {value} >= 0, {value}, NULL)" for value in values) + ")" if values else "NULL::DOUBLE"


def _timestamp(date_field: str, time_field: str | None) -> str:
    date_expr = f"trim({_identifier(date_field)})"
    expr = f"{date_expr} || ' ' || trim({_identifier(time_field)})" if time_field else date_expr
    return (f"coalesce(try_cast(({expr}) AS TIMESTAMP), "
            f"try_strptime(({expr}), ['%d/%m/%Y %H:%M', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y']))")


def _power(column: str | None, separate_unit: str | None, default: str, reactive: bool = False) -> str:
    value = f"trim({_identifier(column)})"
    units = "mvar|kvar|var" if reactive else "mw|kw|w"
    large, small = ("mvar", "var") if reactive else ("mw", "w")
    unit = (f"coalesce(nullif(lower(trim({_identifier(separate_unit)})), ''), "
            f"nullif(regexp_extract(lower({value}), '({units})$', 1), ''), {default})")
    number = f"try_cast(replace(regexp_replace(lower({value}), '\\s*({units})$', ''), ',', '.') AS DOUBLE)"
    base = "kvar" if reactive else "kw"
    return f"({number}) * (CASE {unit} WHEN '{large}' THEN 1000.0 WHEN '{small}' THEN 0.001 WHEN '{base}' THEN 1.0 END)"


def _parent(code: str) -> str | None:
    if code in _MAIN or code in _MAINS:
        return None
    if re.fullmatch(r"tda\d+", code):
        return "tgtr1"
    if code in {"tdfe", "tdffz"}:
        return "tgetr1"
    if code in _HVAC_METERS:
        return "tgtr2"
    return None


def catalogue_measurements(circuits: list[dict]) -> tuple[list[tuple], dict[str, str]]:
    aliases: dict[str, str] = {}
    rows = []
    codes = set()
    for circuit in circuits:
        code = normalize_code(circuit["normalized_code"])
        canonical = _KNOWN_TOP.get(code, code)
        codes.add(canonical)
        aliases[code] = canonical
        label = normalize_code(circuit["friendly_name"])
        if label and label not in aliases:
            aliases[label] = canonical
        rows.append((canonical, circuit["floor_number"], circuit["area_id"],
                     _parent(canonical) or electrical_meter_code(circuit.get("parent_code") or "") or None))
    for alias, code in _KNOWN_TOP.items():
        if code in codes:
            aliases[alias] = code
    # Cuando el catálogo tiene tanto el alias como el alimentador, se mide una sola vez.
    unique = {}
    for circuit, row in zip(circuits, rows):
        if row[0] not in unique or normalize_code(circuit["normalized_code"]) == row[0]:
            unique[row[0]] = row
    return list(unique.values()), aliases


def _source(content: bytes | BinaryIO, path: Path) -> tuple[str, list[str]]:
    binary = io.BytesIO(content) if isinstance(content, bytes) else content
    for encoding in ("utf-8-sig", "cp1252"):
        binary.seek(0)
        reader = io.TextIOWrapper(binary, encoding=encoding, errors="replace" if encoding == "cp1252" else "strict",
                                  newline="")
        try:
            with path.open("w", encoding="utf-8", newline="") as target:
                while chunk := reader.read(1024 * 1024):
                    if "\x00" in chunk:
                        raise ValueError("Selecciona un archivo de lecturas CSV válido.")
                    target.write(chunk)
            break
        except UnicodeDecodeError:
            continue
        finally:
            reader.detach()
    try:
        with path.open(encoding="utf-8", newline="") as source:
            while first := source.readline(65_537):
                if len(first) > 65_536:
                    raise csv.Error("CSV header exceeds supported length")
                if first.strip():
                    break
        delimiter = csv.Sniffer().sniff(first, delimiters=",;\t").delimiter
        fields = next(csv.reader(io.StringIO(first), delimiter=delimiter, strict=True))
    except (StopIteration, csv.Error) as exc:
        raise ValueError("Selecciona un archivo de lecturas CSV válido.") from exc
    if not 3 <= len(fields) <= 256 or len({normalize_code(item) for item in fields}) != len(fields):
        raise ValueError("Revisa los nombres de las columnas del archivo de lecturas.")
    return delimiter, fields


def _bronze(con, path: Path, delimiter: str, headers: list[str]) -> None:
    timestamp = _field(headers, "timestamp", "fechahora", "fechayhora", "datetime", "ts")
    date_field = timestamp or _field(headers, "fecha", "date")
    time_field = None if timestamp else _field(headers, "hora", "time")
    point = _field(headers, "puntodemedicion", "circuito", "circuit", "circuitcode", "medidor", "meter", "codigocircuito", "circuitid", "tablero")
    active = _field(headers, "potenciaactivatotal", "potenciaactiva", "potenciaactivakw", "potenciaactivamw",
                    "potenciaactivaw", "kw", "mw", "w", "activekwormw", "activepower", "activepowerkw", "activepowermw", "activepowerw")
    reactive = _field(headers, "potenciareactivatotal", "potenciareactiva", "potenciareactivakvar",
                      "potenciareactivavar", "potenciareactivamvar", "kvar", "var", "mvar", "reactivepower",
                      "reactivekvar", "reactivepowerkvar", "reactivepowervar", "reactivepowermvar")
    if not date_field or not point or not active:
        raise ValueError("El archivo debe incluir fecha, equipo o medidor y potencia activa.")
    device = _field(headers, "dispositivo", "device")
    energy = _field(headers, "consumodeenergiaactivahaciaadelante", "energiaactivaacumuladakwh", "cumulativeenergykwh")
    voltage = _field(headers, "voltajeentrers", "voltagev")
    current = _field(headers, "corrientedelafaser", "currenta")
    real_export = "potenciaactivatotal" == normalize_code(active) and device is not None
    high_capacity = f"contains(coalesce({_identifier(device)}, ''), '4000A')"
    active_default = (f"CASE WHEN {high_capacity} THEN 'mw' ELSE 'kw' END" if real_export else
                      "'mw'" if normalize_code(active).endswith("mw") else
                      "'w'" if normalize_code(active).endswith("w") and not normalize_code(active).endswith("kw") else "'kw'")
    reactive_name = normalize_code(reactive or "")
    reactive_default = (f"CASE WHEN {high_capacity} THEN 'kvar' ELSE 'var' END" if real_export else
                        "'mvar'" if reactive_name.endswith("mvar") else
                        "'var'" if reactive_name.endswith("var") and not reactive_name.endswith("kvar") else "'kvar'")
    active_unit = _field(headers, "unidadactiva", "unidadpotenciaactiva", "activeunit", "unidad", "unit")
    reactive_unit = _field(headers, "unidadreactiva", "unidadpotenciareactiva", "reactiveunit")
    floor = _field(headers, "piso", "planta", "nivel", "floor", "floornumber", "numerodepiso")
    area = _field(headers, "area", "areaid", "equipo", "equipmenttype")
    feeder = _field(headers, "alimentador", "alimentadorprincipal", "feeder", "parentcode")
    board = _field(headers, "tablero")
    if not feeder and board != point:
        feeder = board

    raw_point = _identifier(point)
    # Se conocen ya los nombres de las columnas. DuckDB no infiere tipos del archivo crudo.
    con.execute(f"""
        CREATE TEMP TABLE bronze AS
        WITH source_rows AS (
            SELECT {_timestamp(date_field, time_field)} AS ts, trim({raw_point}) AS point,
                   trim({_identifier(floor)}) AS floor_hint, trim({_identifier(area)}) AS area_hint,
                   trim({_identifier(feeder)}) AS feeder_hint, {_sql_code(_identifier(board))} AS board_key,
                   {_power(active, active_unit, active_default)} AS kw,
                   try_cast({_identifier(energy)} AS DOUBLE) AS counter_kwh,
                   try_cast({_identifier(voltage)} AS DOUBLE) AS voltage_v,
                   try_cast({_identifier(current)} AS DOUBLE) AS current_a,
                   {_power(reactive, reactive_unit, reactive_default, reactive=True)} AS kvar,
                   {_thd(headers, "voltaje")} AS voltage_thd,
                   {_thd(headers, "corriente")} AS current_thd
            FROM read_csv(?, delim=?, all_varchar=true, header=true, ignore_errors=true, null_padding=true)
        ), normalized AS (
            SELECT *, {_sql_code("point")} AS raw_key FROM source_rows
        )
        SELECT ts, point, floor_hint, area_hint, feeder_hint, kw, kvar, counter_kwh, voltage_v, current_a,
               CASE WHEN board_key = 'ttatr1' AND raw_key = 'rednormal' THEN 'ttatr1normal'
                    WHEN board_key = 'ttatr1' AND raw_key = 'reddeemergencia' THEN 'ttatr1emergencia'
                    ELSE raw_key END AS point_key,
               if(board_key = 'ttatr1' AND raw_key = 'rednormal', voltage_thd, NULL) AS voltage_thd,
               if(board_key = 'ttatr1' AND raw_key = 'rednormal', current_thd, NULL) AS current_thd
        FROM normalized WHERE ts IS NOT NULL AND year(ts) BETWEEN 2000 AND 2099 AND point <> ''
            AND ((isfinite(kw) AND kw BETWEEN 0 AND 10000000)
                 OR (board_key = 'ttatr1' AND raw_key = 'rednormal' AND (voltage_thd IS NOT NULL OR current_thd IS NOT NULL)))
    """, [str(path), delimiter])


def _point_code(point: str, key: str) -> tuple[str, str] | None:
    canonical = _KNOWN_TOP.get(key, key)
    if canonical in _MAINS:
        return _MAINS[canonical], canonical
    if canonical == "tfaa1":
        return "TF-AA1", canonical
    if canonical in _MAIN:
        return _MAIN_LABELS[canonical], canonical
    match = _CODE.search(point.replace("_", "-"))
    if match:
        raw = match[0]
    elif named := _LABELED_CODE.match(point):
        raw = named[1]
        if not _IDENTIFIER.fullmatch(raw) or len(raw) > 48:
            return None
    elif len(point) <= 48 and _IDENTIFIER.fullmatch(point):
        raw = point
    else:
        return None
    # Los códigos propios de una sede también pueden aparecer en una columna de identificación.
    code = normalize_code(raw)
    canonical = _KNOWN_TOP.get(code, code)
    return _MAIN_LABELS.get(canonical, raw), canonical


def _discover(con, floors: list[dict], aliases: dict[str, str]) -> tuple[list[dict], list[dict], dict[str, int]]:
    con.execute("CREATE TEMP TABLE existing_alias(alias VARCHAR PRIMARY KEY)")
    if aliases:
        con.executemany("INSERT INTO existing_alias VALUES (?)", [(alias,) for alias in aliases])
    points = con.execute("""
        SELECT DISTINCT point_key, point, floor_hint, area_hint, feeder_hint
        FROM bronze ANTI JOIN existing_alias ON alias = point_key
         AND NOT regexp_matches(point_key, '^(tda[1-4]|tgtr2|chill(er)?[12]|tf(aa1|bah[ps]|umas[12]|vm))$')
        ORDER BY NOT regexp_matches(point_key, '^(tablero)?tda[1-4]'), point_key,
                 floor_hint NULLS LAST, area_hint NULLS LAST, feeder_hint NULLS LAST, point
    """).fetchall()
    known_floors = {floor["floor_number"]: floor["label"] for floor in floors if floor.get("floor_number")}
    by_level = {level: number for number, label in known_floors.items() for level, _ in _levels(label)}
    new_floors, new_circuits, measured_floors = [], [], {}
    for point_key, point, floor_hint, area_hint, feeder_hint in points:
        identified = _point_code(point, point_key)
        if identified is None:
            continue
        raw, code = identified
        hint = floor_hint or ""
        level = _levels(f"Piso {hint}" if hint.isdecimal() else hint) or _levels(point)
        if board_floor := re.fullmatch(r"tda([1-4])", code):
            level = _levels(f"Piso {board_floor[1]}")
        elif code in _HVAC_METERS and not level and (
            normalize_code(feeder_hint or "").endswith("hvac") or 10000 in by_level
            or any(normalize_code(label) in {"cuartodeaacc", "cuartodeaireacondicionado", "cuartodeaa"}
                   for label in known_floors.values())
        ):
            aacc = next((label for label in known_floors.values() if normalize_code(label) in {
                "cuartodeaacc", "cuartodeaireacondicionado", "cuartodeaa"
            }), None)
            hint = aacc or "Azotea"
            level = [] if aacc else _levels(hint)
        elif point_key in aliases or code in aliases:
            aliases[point_key] = aliases.get(code, aliases.get(point_key, code))
            continue
        default = min(known_floors, default=1)
        number = next((n for n, label in known_floors.items() if hint and normalize_code(label) == normalize_code(hint)), default)
        if level:
            target, label = level[0]
            if target in by_level:
                number = by_level[target]
            elif known_floors.get(target) == "Nivel principal" and target == 1:
                number = 1
            elif len(known_floors) < MAX_FLOORS:
                slots = [n for n in range(1, MAX_FLOORS + 1) if n not in known_floors]
                number = target if target in slots else slots[-1] if target > 0 and target <= MAX_FLOORS else slots[0]
                by_level[target] = number
                known_floors[number] = label
                new_floors.append({"floor_number": number, "label": label})
        if number not in known_floors:
            known_floors[number] = "Nivel principal"
            new_floors.append({"floor_number": number, "label": known_floors[number]})
        if code in _HVAC_METERS or re.fullmatch(r"tda[1-4]", code):
            measured_floors[code] = number
        if code in aliases:
            aliases[point_key] = aliases[code]
            continue
        area_label = normalize_code(area_hint or "")
        equipment = _equipment(code, point) if code in _HVAC_METERS else (
            _AREA_LABELS.get(area_label) or _equipment(code, f"{area_hint or ''} {point}")
        )
        identified_feeder = _point_code(feeder_hint, normalize_code(feeder_hint)) if feeder_hint else None
        feeder = identified_feeder[1] if identified_feeder else None
        parent = _parent(code) or (feeder if feeder in _MAIN and code not in _MAIN and code not in _MAINS else None)
        new_circuits.append({"raw_code": raw, "normalized_code": code, "floor_number": number,
                             "friendly_name": f"{EQUIPMENT_LABELS[equipment]} · {raw}", "equipment_type": equipment,
                             "area_id": "servicios" if equipment in {"refrigeracion", "bombeo"} else equipment,
                             "parent_code": parent})
        aliases[code] = code
        aliases[point_key] = code
    return new_floors, new_circuits, measured_floors


def _stats(kwh: float, night: float, kvarh: float, peak: float, intervals: int, night_intervals: int) -> dict:
    return {"energy_kwh": round(kwh, 4), "night_kwh": round(night, 4), "reactive_kvarh": round(kvarh, 4),
            "peak_kw": round(peak, 4), "night_share_pct": round(100 * night / kwh, 2) if kwh else 0,
            "covered_hours": intervals / 4, "night_hours": night_intervals / 4}


def daily_series(con) -> dict[str, list[dict]]:
    """Resumen por día de la sede: base de la proyección del mes en curso y del siguiente."""
    columns = {row[0] for row in con.execute("DESCRIBE silver").fetchall()}
    # La última diferencia del contador puede requerir una lectura del mes siguiente.
    # El pronóstico previo al mes se entrena con potencias leídas dentro de cada intervalo.
    sampled = "measured_minutes > 0" if "measured_minutes" in columns else "true"
    rows = con.execute(f"""
        WITH site AS (
            SELECT ts15, sum(avg_kw) AS kw, sum(kwh) AS kwh, sum(kvarh) AS kvarh,
                   sum(avg_kw) FILTER (WHERE {sampled}) * 0.25 AS sampled_kwh
            FROM silver WHERE included_in_total GROUP BY ts15
        )
        SELECT strftime(ts15, '%Y-%m'), strftime(ts15, '%Y-%m-%d'), CAST(date_part('isodow', ts15) AS INTEGER),
               sum(kwh),
               coalesce(sum(kwh) FILTER (WHERE date_part('hour', ts15) BETWEEN 18 AND 22), 0),
               coalesce(sum(kwh) FILTER (WHERE date_part('hour', ts15) >= 23 OR date_part('hour', ts15) < 7), 0),
               coalesce(sum(kvarh), 0), max(kw),
               coalesce(max(kw) FILTER (WHERE date_part('hour', ts15) BETWEEN 18 AND 22), 0),
               count(*), sum(sampled_kwh), count(sampled_kwh)
        FROM site GROUP BY 1, 2, 3 ORDER BY 2
    """).fetchall()
    days: dict[str, list[dict]] = {}
    for ym, day, dow, kwh, hp, night, kvarh, peak, peak_hp, intervals, sampled_kwh, sampled_intervals in rows:
        days.setdefault(ym, []).append({
            "date": day, "dow": dow, "energy_kwh": round(kwh, 4), "hp_kwh": round(hp, 4),
            "sampled_kwh": round(sampled_kwh or 0, 4), "sampled_intervals": sampled_intervals,
            "night_kwh": round(night, 4), "reactive_kvarh": round(kvarh, 4), "peak_kw": round(peak, 4),
            "peak_hp_kw": round(peak_hp, 4), "intervals": intervals,
        })
    return days


def _gold(con, *, power_quality: bool = True) -> dict:
    rows = con.execute("""
        WITH levels AS (
            SELECT *, strftime(ts15, '%Y-%m') AS ym,
                   sum(if(included_in_total, avg_kw, 0)) OVER (PARTITION BY ts15) AS site_kw,
                   sum(if(included_in_floor, avg_kw, 0)) OVER (PARTITION BY ts15, floor_number) AS floor_kw
            FROM silver
        )
        SELECT ym, 'site', '', sum(kwh), sum(if(is_night, kwh, 0)), sum(kvarh), max(site_kw),
               count(DISTINCT ts15), count(DISTINCT ts15) FILTER (WHERE is_night)
          FROM levels WHERE included_in_total GROUP BY ym
        UNION ALL
        SELECT ym, 'floors', cast(floor_number AS VARCHAR), sum(kwh), sum(if(is_night, kwh, 0)), sum(kvarh), max(floor_kw),
               count(DISTINCT ts15), count(DISTINCT ts15) FILTER (WHERE is_night)
          FROM levels WHERE included_in_floor GROUP BY ym, floor_number
        UNION ALL
        SELECT ym, 'areas', area_id, sum(kwh), sum(if(is_night, kwh, 0)), sum(kvarh), max(avg_kw),
               count(DISTINCT ts15), count(DISTINCT ts15) FILTER (WHERE is_night)
          FROM levels WHERE included_in_total GROUP BY ym, area_id
        UNION ALL
        SELECT ym, 'circuits', circuit_code, sum(kwh), sum(if(is_night, kwh, 0)), sum(kvarh), max(avg_kw),
               count(*), count(*) FILTER (WHERE is_night)
          FROM levels GROUP BY ym, circuit_code
    """).fetchall()
    moments = con.execute("""
        SELECT strftime(ts15, '%Y-%m'), date_part('hour', ts15), avg(kw), sum(kw) * 0.25
          FROM (SELECT ts15, sum(avg_kw) AS kw FROM silver WHERE included_in_total GROUP BY ts15)
          GROUP BY 1, 2 ORDER BY 1, 2
    """).fetchall()
    months, floors = {}, {}
    for ym, group, code, kwh, night, kvarh, peak, intervals, night_intervals in rows:
        month = months.setdefault(ym, {"areas": {}, "circuits": {}, "hours": []})
        stats = _stats(kwh, night, kvarh, peak, intervals, night_intervals)
        if group == "site":
            month["site"] = stats
        elif group == "floors":
            floors.setdefault(code, {})[ym] = stats
        else:
            month[group][code] = stats
    for ym, hour, kw, kwh in moments:
        months[ym]["hours"].append({"hr": hour, "total_kw": round(kw, 4), "energy_kwh": round(kwh, 4)})
    for ym, rows_by_day in daily_series(con).items():
        if ym in months:
            months[ym]["days"] = rows_by_day
    peak_rows = con.execute("""
        WITH hp AS (
            SELECT strftime(ts15, '%Y-%m') AS ym, ts15,
                   sum(if(included_in_total, avg_kw, 0)) AS site_kw
            FROM silver
            WHERE date_part('hour', ts15) BETWEEN 18 AND 22
            GROUP BY 1, 2
        ),
        max_hp AS (
            SELECT ym, ts15 AS peak_ts, site_kw AS peak_kw
            FROM hp
            QUALIFY row_number() OVER (PARTITION BY ym ORDER BY site_kw DESC, ts15 ASC) = 1
        )
        SELECT m.ym, strftime(m.peak_ts, '%Y-%m-%d %H:%M'), round(m.peak_kw, 2),
               s.circuit_code, s.area_id, round(s.avg_kw, 2),
               NOT EXISTS (
                   SELECT 1 FROM silver c
                   WHERE c.ts15 = s.ts15 AND c.parent_code = s.circuit_code
               ) AS is_leaf
        FROM max_hp m
        JOIN silver s ON s.ts15 = m.peak_ts
        WHERE s.avg_kw > 0
          AND s.circuit_code NOT IN ('ttatr1', 'ttatr1normal', 'ttatr1emergencia')
        ORDER BY m.ym, s.avg_kw DESC
    """).fetchall()
    peak_by_ym: dict[str, dict] = {}
    for ym, peak_ts, peak_kw, code, area_id, kw, is_leaf in peak_rows:
        bucket = peak_by_ym.setdefault(ym, {"peak_kw": float(peak_kw), "peak_ts": peak_ts, "leaf": [], "all": []})
        item = (code, area_id, float(kw))
        bucket["all"].append(item)
        if is_leaf:
            bucket["leaf"].append(item)
    for ym, info in peak_by_ym.items():
        if ym not in months:
            continue
        chosen = info["leaf"] or info["all"]
        peak_kw = info["peak_kw"]
        months[ym]["peak_hp"] = {
            "peak_kw": round(peak_kw, 2),
            "peak_timestamp": info["peak_ts"],
            "window": "18:00 a 23:00",
            "devices": [
                {
                    "circuit_code": code,
                    "area_id": area_id,
                    "kw": round(kw, 2),
                    "share_pct": round(100 * kw / peak_kw, 1) if peak_kw > 0 else 0.0,
                }
                for code, area_id, kw in chosen
            ],
        }
    for ym, number, area, kwh in con.execute("""
        SELECT strftime(ts15, '%Y-%m'), floor_number, area_id, sum(kwh)
        FROM silver WHERE included_in_floor GROUP BY 1, 2, 3
    """).fetchall():
        floors[str(number)][ym].setdefault("category_energy_kwh", {})[area] = round(kwh, 4)
    if "measured_minutes" in {row[0] for row in con.execute("DESCRIBE silver").fetchall()}:
        for ym, circuit, minutes, intervals, recovered in con.execute("""
            SELECT strftime(ts15, '%Y-%m'), circuit_code, sum(measured_minutes), count(*), count_if(energy_source = 'counter')
            FROM silver GROUP BY 1, 2
        """).fetchall():
            months[ym]["circuits"][circuit].update(measured_minutes=minutes, interval_minutes=intervals * 15,
                                                  counter_intervals=recovered)
    for ym, voltage, current, voltage_count, current_count in (con.execute("""
        SELECT strftime(ts, '%Y-%m'), max(voltage_thd), max(current_thd),
               count(DISTINCT time_bucket(INTERVAL '15 minutes', ts)) FILTER (WHERE voltage_thd > ?),
               count(DISTINCT time_bucket(INTERVAL '15 minutes', ts)) FILTER (WHERE current_thd > ?)
        FROM bronze WHERE voltage_thd IS NOT NULL OR current_thd IS NOT NULL GROUP BY 1
    """, [_VOLTAGE_THD_SCREEN_PCT, _CURRENT_THD_SCREEN_PCT]).fetchall() if power_quality else []):
        if ym not in months:
            continue
        months[ym]["power_quality"] = {
            "meter_code": "ttatr1normal",
            "voltage_thd_max_pct": round(voltage, 2) if voltage is not None else None,
            "current_thd_max_pct": round(current, 2) if current is not None else None,
            "voltage_intervals_above_reference": voltage_count,
            "current_intervals_above_reference": current_count,
            "voltage_reference_pct": _VOLTAGE_THD_SCREEN_PCT,
            "current_reference_pct": _CURRENT_THD_SCREEN_PCT,
        }
    return {"months": months, "floors": floors}


def _counter_intervals(con) -> None:
    con.execute("""
        CREATE TEMP TABLE counter_intervals AS
        WITH samples AS (
            SELECT ts, code, min(counter_kwh) AS energy, max(kw) AS kw
            FROM bronze JOIN point_alias ON alias = point_key
            WHERE isfinite(counter_kwh) AND counter_kwh >= 0 AND isfinite(kw)
            GROUP BY 1, 2 HAVING min(counter_kwh) = max(counter_kwh)
        ), differences AS (
            SELECT *, lag(ts) OVER w AS previous, energy - lag(energy) OVER w AS delta
            FROM samples WINDOW w AS (PARTITION BY code ORDER BY ts)
        ), screened AS (
            SELECT *, epoch(ts - previous) AS seconds, max(kw) OVER (PARTITION BY code) AS peak
            FROM differences
        ), validated AS (
            SELECT code FROM screened GROUP BY code
            HAVING count(*) >= 16 AND sum(delta) > 0
               AND bool_and(delta >= 0 AND delta <= greatest(peak, 1) * 2 * seconds / 3600 + 2)
               AND sum(delta) BETWEEN sum(kw) / 60 * 0.8 AND sum(kw) / 60 * 1.35
        ), pieces AS (
            SELECT code, bucket, delta / seconds AS rate,
                   epoch(least(ts, bucket + INTERVAL '15 minutes') - greatest(previous, bucket)) AS duration
            FROM (SELECT * FROM screened JOIN validated USING (code) WHERE seconds BETWEEN 1 AND 86400)
            CROSS JOIN LATERAL generate_series(time_bucket(INTERVAL '15 minutes', previous),
                time_bucket(INTERVAL '15 minutes', ts - INTERVAL '1 microsecond'), INTERVAL '15 minutes') AS span(bucket)
        )
        SELECT code, bucket, sum(rate * duration) AS kwh
        FROM pieces GROUP BY 1, 2 HAVING sum(duration) = 900
    """)


def _shutdown_events(con) -> list[dict]:
    # Umbrales verificados con los chillers medidos de Salaverry. Un hueco corta la racha.
    rows = con.execute("""
        WITH samples AS (
            SELECT date_trunc('minute', ts) AS minute, code, avg(kw) AS kw,
                   CASE WHEN count(*) = 1 AND min(voltage_v) BETWEEN 400 AND 500 THEN
                        CASE WHEN min(kw) >= 30 AND min(current_a) >= 10 THEN 'running'
                             WHEN max(kw) <= 2 AND max(current_a) BETWEEN 0 AND 3 THEN 'idle' END END AS state
            FROM bronze JOIN point_alias ON alias = point_key
            WHERE code IN ('chiller1', 'chiller2') GROUP BY 1, 2
        ), runs AS (
            SELECT *, epoch(minute) / 60 - row_number() OVER (PARTITION BY code,state ORDER BY minute) AS segment
            FROM samples WHERE state IS NOT NULL
        ), grouped AS (
            SELECT code, state, min(minute) AS started, max(minute) AS ended, count(*) AS minutes,
                   avg(kw) AS mean_kw
            FROM runs GROUP BY code,state,segment HAVING count(*) >= 10
        )
        SELECT a.code, b.started, b.started + INTERVAL '9 minutes', a.mean_kw
        FROM grouped a JOIN grouped b ON a.code=b.code AND a.ended + INTERVAL '1 minute'=b.started
        WHERE a.state='running' AND b.state='idle' ORDER BY b.started, a.code
    """).fetchall()
    return [{"code": code, "at": start.isoformat(), "confirmed_at": confirmed.isoformat(),
             "before_kw": round(before, 2)} for code, start, confirmed, before in rows]


def process_history_csv(content: bytes | BinaryIO, circuits: list[dict], floors: list[dict]) -> tuple[dict, bytes, list[dict], list[dict]]:
    _, aliases = catalogue_measurements(circuits)
    try:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "history.csv"
            target = source.with_name("readings_15m.parquet")
            delimiter, headers = _source(content, source)
            with duckdb.connect(config={"threads": "2", "memory_limit": "128MB", "temp_directory": directory,
                                        "preserve_insertion_order": "false"}) as con:
                _bronze(con, source, delimiter, headers)
                new_floors, new_circuits, measured_floors = _discover(con, floors, aliases)
                mappings, _ = catalogue_measurements(circuits + new_circuits)
                if not mappings:
                    raise ValueError("No encontramos códigos de equipos con lecturas válidas en el histórico.")
                con.execute("CREATE TEMP TABLE catalogue(code VARCHAR, floor_number INTEGER, area_id VARCHAR, parent_code VARCHAR)")
                con.executemany("INSERT INTO catalogue VALUES (?, ?, ?, ?)", [
                    (code, measured_floors.get(code, floor), "climatizacion" if code in _HVAC_METERS else area, parent)
                    for code, floor, area, parent in mappings
                ])
                con.execute("CREATE TEMP TABLE point_alias(alias VARCHAR PRIMARY KEY, code VARCHAR)")
                con.executemany("INSERT INTO point_alias VALUES (?, ?)", list(aliases.items()))
                if con.execute("SELECT EXISTS(SELECT 1 FROM bronze WHERE counter_kwh IS NOT NULL)").fetchone()[0]:
                    _counter_intervals(con)
                else:
                    con.execute("CREATE TEMP TABLE counter_intervals(code VARCHAR, bucket TIMESTAMP, kwh DOUBLE)")
                con.execute("""
                    CREATE TEMP TABLE intervals AS
                    WITH cleaned AS (
                        SELECT DISTINCT ts, code AS circuit_code, kw,
                               if(isfinite(kvar) AND abs(kvar) < 10000000, kvar, NULL) AS kvar
                        FROM bronze JOIN point_alias ON alias = point_key
                        WHERE isfinite(kw) AND kw BETWEEN 0 AND 10000000
                    ), per_sample AS (
                        SELECT ts, circuit_code, avg(kw) AS kw, avg(kvar) AS kvar
                          FROM cleaned GROUP BY ts, circuit_code
                    ), per_minute AS (
                        SELECT date_trunc('minute', ts) AS minute, circuit_code, avg(kw) AS kw, avg(kvar) AS kvar
                        FROM per_sample GROUP BY 1, 2
                    )
                        SELECT time_bucket(INTERVAL '15 minutes', minute) AS ts15, circuit_code, floor_number, area_id,
                               parent_code, avg(kw) AS avg_kw, coalesce(avg(kvar), 0) AS avg_kvar,
                               count(*) AS measured_minutes
                        FROM per_minute JOIN catalogue ON code = circuit_code GROUP BY 1, 2, 3, 4, 5
                """)
                con.execute("""
                    CREATE TEMP TABLE silver AS
                    WITH merged AS (
                        SELECT coalesce(i.ts15, c.bucket) AS ts15, coalesce(i.circuit_code, c.code) AS circuit_code,
                               cat.floor_number, cat.area_id, cat.parent_code, coalesce(i.avg_kw, c.kwh * 4) AS avg_kw,
                               coalesce(i.avg_kvar, 0) AS avg_kvar, coalesce(i.measured_minutes, 0) AS measured_minutes,
                               coalesce(c.kwh, i.avg_kw * 0.25) AS kwh,
                               CASE WHEN c.kwh IS NULL THEN 'power' ELSE 'counter' END AS energy_source
                        FROM intervals i FULL JOIN counter_intervals c ON i.circuit_code = c.code AND i.ts15 = c.bucket
                        JOIN catalogue cat ON cat.code = coalesce(i.circuit_code, c.code)
                    ), coverage AS (
                        SELECT *, count(*) FILTER (WHERE circuit_code IN ('tgtr1', 'tgtr2', 'tgetr1')
                            OR parent_code IN ('tgtr1', 'tgtr2', 'tgetr1')) OVER (PARTITION BY ts15) AS feeders,
                            count(*) FILTER (WHERE circuit_code IN ('ttatr1normal', 'ttatr1emergencia'))
                                OVER (PARTITION BY ts15) AS split_mains
                        FROM merged
                    )
                    SELECT i.*, avg_kvar * 0.25 AS kvarh,
                           (date_part('hour', ts15) >= 23 OR date_part('hour', ts15) < 7) AS is_night,
                           CASE WHEN i.circuit_code IN ('ttatr1', 'ttatr1normal', 'ttatr1emergencia')
                                THEN feeders = 0 AND (i.circuit_code <> 'ttatr1' OR split_mains = 0)
                                ELSE NOT EXISTS (SELECT 1 FROM merged p
                                                 WHERE p.ts15=i.ts15 AND p.circuit_code=i.parent_code)
                           END AS included_in_total,
                           CASE WHEN i.circuit_code IN ('ttatr1', 'ttatr1normal', 'ttatr1emergencia') THEN false
                                WHEN i.parent_code = 'tgtr2' AND i.area_id = 'climatizacion' THEN NOT EXISTS (
                                    SELECT 1 FROM merged p WHERE p.ts15=i.ts15 AND p.circuit_code=i.parent_code
                                    AND p.floor_number=i.floor_number)
                                ELSE NOT EXISTS (SELECT 1 FROM merged child
                                                 WHERE child.ts15=i.ts15 AND child.parent_code=i.circuit_code
                                                 AND NOT (i.circuit_code = 'tgtr2' AND child.area_id = 'climatizacion'
                                                          AND child.floor_number = i.floor_number))
                           END AS included_in_floor
                    FROM coverage i
                """)
                if not con.execute("SELECT EXISTS(SELECT 1 FROM silver)").fetchone()[0]:
                    raise ValueError("No encontramos lecturas válidas que correspondan a los equipos de la sede.")
                summary = _gold(con)
                if _field(headers, "voltajeentrers", "voltagev") and _field(headers, "corrientedelafaser", "currenta"):
                    summary["events"] = _shutdown_events(con)
                con.execute("COPY (SELECT * EXCLUDE (feeders, split_mains) FROM silver ORDER BY ts15, circuit_code) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
                            [str(target)])
            return summary, target.read_bytes(), new_floors, new_circuits
    except (duckdb.Error, csv.Error) as exc:
        raise ValueError("No pudimos leer el histórico. Revisa el formato de las fechas y las columnas del archivo.") from exc


def _render_affected_floors(owner: str, site_id: str, new_floors: list[dict], new_circuits: list[dict],
                            existing_floors: list[dict], existing_circuits: list[dict]) -> tuple[list[dict], dict[str, bytes]]:
    floors = {row["floor_number"]: row for row in existing_floors if row.get("floor_number")}
    previous_count = len(floors)
    floors.update({row["floor_number"]: row for row in new_floors})
    affected = {row["floor_number"] for row in new_floors + new_circuits}
    multifloor = len(floors) > 1
    if multifloor and previous_count <= 1:
        affected.update(floors)
    catalogue = {row["normalized_code"]: row for row in new_circuits + existing_circuits}
    updates, images = [], {}
    for number in sorted(affected):
        floor = floors[number]
        equipment = [row for row in catalogue.values() if row["floor_number"] == number]
        key = floor_plan_key(owner, site_id, number)
        images[key] = render_floor_svg(floor, equipment, multifloor=multifloor)
        updates.append({"floor_number": number, "label": floor["label"], "image_storage_path": key})
    return updates, images


def ingest_history_csv(owner: str, site_id: str, content: bytes | BinaryIO) -> dict:
    summary, parquet, new_floors, new_circuits = process_history_csv(
        content, storage.circuits(owner, site_id), storage.floors(owner, site_id),
    )
    render_floors = partial(_render_affected_floors, owner, site_id, new_floors, new_circuits) if new_floors or new_circuits else None
    storage.save_history(owner, site_id, summary, parquet, new_circuits, render_floors)
    return summary
