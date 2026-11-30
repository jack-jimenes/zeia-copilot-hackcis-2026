"""Convierte históricos CSV acotados a lecturas de 15 minutos y resúmenes por sede."""

from __future__ import annotations

import csv
import io
import re
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from app.services.floorplan_generator import floor_plan_key, render_floor_svg
from app.services.plan_extractor import EQUIPMENT_LABELS, MAX_FLOORS, _CODE, _equipment, _levels, normalize_code
from app.services.storage import storage

_MAIN = {"tgtr2", "tgtr1", "tgetr1"}
_KNOWN_TOP = {"tgtr2tfaa": "tgtr2", "tfaa": "tgtr2",
              "llavegeneraltgtr1": "tgtr1", "llavegeneraltgetr1": "tgetr1"}
_MAIN_LABELS = {"tgtr1": "TG-TR1", "tgtr2": "TG-TR2", "tgetr1": "TGE-TR1"}
_IDENTIFIER = re.compile(r"(?=.*[0-9_-])[A-Z0-9]+(?:[-_][A-Z0-9]+)*", re.I)
_LABELED_CODE = re.compile(r"^(?:tablero|medidor|equipo)\s+([A-Z0-9_-]+)(?:\s|\(|$)", re.I)
_AREA_LABELS = {normalize_code(label): area for area, label in EQUIPMENT_LABELS.items()}


def _field(headers: list[str], *names: str) -> str | None:
    normalized = {normalize_code(header): header for header in headers}
    return next((normalized[name] for name in names if name in normalized), None)


def _identifier(name: str | None) -> str:
    return '"' + name.replace('"', '""') + '"' if name is not None else "NULL"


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
    if code in _MAIN:
        return None
    if re.match(r"tda\d", code):
        return "tgtr1"
    if code in {"tdfe", "tdffz"}:
        return "tgetr1"
    if code.startswith(("chiller", "chill", "tfumas", "tfbah", "tfaa1", "tfvm", "subtd")):
        return "tgtr2"
    return None


def catalogue_measurements(circuits: list[dict]) -> tuple[list[tuple], dict[str, str]]:
    aliases: dict[str, str] = {}
    rows = []
    codes = set()
    for circuit in circuits:
        code = circuit["normalized_code"]
        canonical = _KNOWN_TOP.get(code, code)
        codes.add(canonical)
        aliases[code] = canonical
        label = normalize_code(circuit["friendly_name"])
        if label and label not in aliases:
            aliases[label] = canonical
        rows.append((canonical, circuit["floor_number"], circuit["area_id"],
                     circuit.get("parent_code") or _parent(canonical)))
    for alias, code in _KNOWN_TOP.items():
        if code in codes:
            aliases[alias] = code
    # Cuando el catálogo tiene tanto el alias como el alimentador, se mide una sola vez.
    return list({row[0]: row for row in rows}.values()), aliases


def _source(content: bytes) -> tuple[str, str, list[str]]:
    if b"\x00" in content:
        raise ValueError("Selecciona un archivo de lecturas CSV válido.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    try:
        first = next(line for line in text.splitlines() if line.strip())
        delimiter = csv.Sniffer().sniff(first, delimiters=",;\t").delimiter
        fields = next(csv.reader(io.StringIO(first), delimiter=delimiter, strict=True))
    except (StopIteration, csv.Error) as exc:
        raise ValueError("Selecciona un archivo de lecturas CSV válido.") from exc
    if not 3 <= len(fields) <= 256 or len({normalize_code(item) for item in fields}) != len(fields):
        raise ValueError("Revisa los nombres de las columnas del archivo de lecturas.")
    return text, delimiter, fields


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
                   trim({_identifier(feeder)}) AS feeder_hint,
                   {_power(active, active_unit, active_default)} AS kw,
                   {_power(reactive, reactive_unit, reactive_default, reactive=True)} AS kvar
            FROM read_csv(?, delim=?, all_varchar=true, header=true, ignore_errors=true, null_padding=true)
        )
        SELECT *, regexp_replace(lower(strip_accents(point)), '[^a-z0-9]', '', 'g') AS point_key
        FROM source_rows WHERE ts IS NOT NULL AND year(ts) BETWEEN 2000 AND 2099
            AND isfinite(kw) AND kw BETWEEN 0 AND 10000000 AND point <> ''
    """, [str(path), delimiter])


def _point_code(point: str, key: str) -> tuple[str, str] | None:
    canonical = _KNOWN_TOP.get(key, key)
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


def _discover(con, floors: list[dict], aliases: dict[str, str]) -> tuple[list[dict], list[dict]]:
    con.execute("CREATE TEMP TABLE existing_alias(alias VARCHAR PRIMARY KEY)")
    if aliases:
        con.executemany("INSERT INTO existing_alias VALUES (?)", [(alias,) for alias in aliases])
    points = con.execute("""
        SELECT DISTINCT point_key, point, floor_hint, area_hint, feeder_hint
        FROM bronze ANTI JOIN existing_alias ON alias = point_key
        ORDER BY point_key, floor_hint NULLS LAST, area_hint NULLS LAST, feeder_hint NULLS LAST, point
    """).fetchall()
    known_floors = {floor["floor_number"]: floor["label"] for floor in floors if floor.get("floor_number")}
    by_level = {level: number for number, label in known_floors.items() for level, _ in _levels(label)}
    new_floors, new_circuits = [], []
    for point_key, point, floor_hint, area_hint, feeder_hint in points:
        if point_key in aliases:
            continue
        identified = _point_code(point, point_key)
        if identified is None:
            continue
        raw, code = identified
        if code in aliases:
            aliases[point_key] = aliases[code]
            continue
        hint = floor_hint or ""
        level = _levels(f"Piso {hint}" if hint.isdecimal() else hint) or _levels(point)
        if not level and (board_floor := re.fullmatch(r"tda([1-9][0-9]{0,2})", code)):
            level = _levels(f"Piso {board_floor[1]}")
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
                number = target if target in slots else slots[0]
                by_level[target] = number
                known_floors[number] = label
                new_floors.append({"floor_number": number, "label": label})
        if number not in known_floors:
            known_floors[number] = "Nivel principal"
            new_floors.append({"floor_number": number, "label": known_floors[number]})
        area_label = normalize_code(area_hint or "")
        equipment = _AREA_LABELS.get(area_label) or _equipment(code, f"{area_hint or ''} {point}")
        identified_feeder = _point_code(feeder_hint, normalize_code(feeder_hint)) if feeder_hint else None
        feeder = identified_feeder[1] if identified_feeder else None
        parent = _parent(code) or (feeder if feeder in _MAIN and code not in _MAIN else None)
        new_circuits.append({"raw_code": raw, "normalized_code": code, "floor_number": number,
                             "friendly_name": f"{EQUIPMENT_LABELS[equipment]} · {raw}", "equipment_type": equipment,
                             "area_id": "servicios" if equipment in {"refrigeracion", "bombeo"} else equipment,
                             "parent_code": parent})
        aliases[code] = code
        aliases[point_key] = code
    return new_floors, new_circuits


def _stats(kwh: float, night: float, kvarh: float, peak: float) -> dict:
    return {"energy_kwh": round(kwh, 4), "night_kwh": round(night, 4), "reactive_kvarh": round(kvarh, 4),
            "peak_kw": round(peak, 4), "night_share_pct": round(100 * night / kwh, 2) if kwh else 0}


def _gold(con) -> dict:
    rows = con.execute("""
        WITH levels AS (
            SELECT *, strftime(ts15, '%Y-%m') AS ym,
                   sum(if(included_in_total, avg_kw, 0)) OVER (PARTITION BY ts15) AS site_kw,
                   sum(if(included_in_floor, avg_kw, 0)) OVER (PARTITION BY ts15, floor_number) AS floor_kw
            FROM silver
        )
        SELECT ym, 'site', '', sum(kwh), sum(if(is_night, kwh, 0)), sum(kvarh), max(site_kw)
          FROM levels WHERE included_in_total GROUP BY ym
        UNION ALL
        SELECT ym, 'floors', cast(floor_number AS VARCHAR), sum(kwh), sum(if(is_night, kwh, 0)), sum(kvarh), max(floor_kw)
          FROM levels WHERE included_in_floor GROUP BY ym, floor_number
        UNION ALL
        SELECT ym, 'areas', area_id, sum(kwh), sum(if(is_night, kwh, 0)), sum(kvarh), max(avg_kw)
          FROM levels WHERE included_in_total GROUP BY ym, area_id
        UNION ALL
        SELECT ym, 'circuits', circuit_code, sum(kwh), sum(if(is_night, kwh, 0)), sum(kvarh), max(avg_kw)
          FROM levels GROUP BY ym, circuit_code
    """).fetchall()
    moments = con.execute("""
        SELECT strftime(ts15, '%Y-%m'), date_part('hour', ts15), avg(kw), sum(kw) * 0.25
          FROM (SELECT ts15, sum(avg_kw) AS kw FROM silver WHERE included_in_total GROUP BY ts15)
          GROUP BY 1, 2 ORDER BY 1, 2
    """).fetchall()
    months, floors = {}, {}
    for ym, group, code, kwh, night, kvarh, peak in rows:
        month = months.setdefault(ym, {"areas": {}, "circuits": {}, "hours": []})
        stats = _stats(kwh, night, kvarh, peak)
        if group == "site":
            month["site"] = stats
        elif group == "floors":
            floors.setdefault(code, {})[ym] = stats
        else:
            month[group][code] = stats
    for ym, hour, kw, kwh in moments:
        months[ym]["hours"].append({"hr": hour, "total_kw": round(kw, 4), "energy_kwh": round(kwh, 4)})
    return {"months": months, "floors": floors}


def process_history_csv(content: bytes, circuits: list[dict], floors: list[dict]) -> tuple[dict, bytes, list[dict], list[dict]]:
    text, delimiter, headers = _source(content)
    _, aliases = catalogue_measurements(circuits)
    try:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "history.csv"
            target = source.with_name("readings_15m.parquet")
            source.write_text(text, encoding="utf-8", newline="")
            with duckdb.connect(config={"threads": "2", "memory_limit": "128MB", "temp_directory": directory}) as con:
                _bronze(con, source, delimiter, headers)
                new_floors, new_circuits = _discover(con, floors, aliases)
                mappings, _ = catalogue_measurements(circuits + new_circuits)
                if not mappings:
                    raise ValueError("No encontramos códigos de equipos con lecturas válidas en el histórico.")
                con.execute("CREATE TEMP TABLE catalogue(code VARCHAR, floor_number INTEGER, area_id VARCHAR, parent_code VARCHAR)")
                con.executemany("INSERT INTO catalogue VALUES (?, ?, ?, ?)", mappings)
                con.execute("CREATE TEMP TABLE point_alias(alias VARCHAR PRIMARY KEY, code VARCHAR)")
                con.executemany("INSERT INTO point_alias VALUES (?, ?)", list(aliases.items()))
                con.execute("""
                    CREATE TEMP TABLE silver AS
                    WITH cleaned AS (
                        SELECT DISTINCT ts, code AS circuit_code, kw,
                               if(isfinite(kvar) AND abs(kvar) < 10000000, kvar, NULL) AS kvar
                        FROM bronze JOIN point_alias ON alias = point_key
                    ), per_sample AS (
                        SELECT ts, circuit_code, avg(kw) AS kw, avg(kvar) AS kvar
                          FROM cleaned GROUP BY ts, circuit_code
                    ), intervals AS (
                        SELECT time_bucket(INTERVAL '15 minutes', ts) AS ts15, circuit_code, floor_number, area_id,
                               parent_code, avg(kw) AS avg_kw, coalesce(avg(kvar), 0) AS avg_kvar
                        FROM per_sample JOIN catalogue ON code = circuit_code GROUP BY 1, 2, 3, 4, 5
                    )
                    SELECT i.*, avg_kw * 0.25 AS kwh, avg_kvar * 0.25 AS kvarh, date_part('hour', ts15) < 7 AS is_night,
                           NOT EXISTS (SELECT 1 FROM intervals p WHERE p.ts15=i.ts15 AND p.circuit_code=i.parent_code)
                               AS included_in_total,
                           NOT EXISTS (SELECT 1 FROM intervals child WHERE child.ts15=i.ts15 AND child.parent_code=i.circuit_code)
                               AS included_in_floor
                    FROM intervals i
                """)
                if not con.execute("SELECT EXISTS(SELECT 1 FROM silver)").fetchone()[0]:
                    raise ValueError("No encontramos lecturas válidas que correspondan a los equipos de la sede.")
                summary = _gold(con)
                con.execute("COPY (SELECT * FROM silver ORDER BY ts15, circuit_code) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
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


def ingest_history_csv(owner: str, site_id: str, content: bytes) -> dict:
    summary, parquet, new_floors, new_circuits = process_history_csv(
        content, storage.circuits(owner, site_id), storage.floors(owner, site_id),
    )
    render_floors = partial(_render_affected_floors, owner, site_id, new_floors, new_circuits) if new_floors or new_circuits else None
    storage.save_history(owner, site_id, summary, parquet, new_circuits, render_floors)
    return summary
