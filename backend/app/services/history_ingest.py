"""Convierte históricos CSV acotados a lecturas de 15 minutos y resúmenes por sede."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from app.services.plan_extractor import normalize_code

_MAIN = {"tgtr2", "tgtr1", "tgetr1"}
_KNOWN_TOP = {"tgtr2tfaa": "tgtr2", "tfaa": "tgtr2",
              "llavegeneraltgtr1": "tgtr1", "llavegeneraltgetr1": "tgetr1"}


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
        rows.append((canonical, circuit["floor_number"], circuit["area_id"], _parent(canonical)))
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


def _bronze(con, path: Path, delimiter: str, headers: list[str], aliases: dict) -> None:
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

    con.execute("CREATE TEMP TABLE point_alias(alias VARCHAR, code VARCHAR)")
    con.executemany("INSERT INTO point_alias VALUES (?, ?)", list(aliases.items()))
    raw_point = _identifier(point)
    board = f"regexp_extract(trim({raw_point}), '(?i)^tablero\\s+([a-z]+\\s*[-–]\\s*[a-z0-9]+)', 1)"
    # Se conocen ya los nombres de las columnas. DuckDB no infiere tipos del archivo crudo.
    con.execute(f"""
        CREATE TEMP TABLE bronze AS
        WITH source_rows AS (
            SELECT {_timestamp(date_field, time_field)} AS ts,
                   regexp_replace(lower(strip_accents({raw_point})), '[^a-z0-9]', '', 'g') AS point_key,
                   regexp_replace(lower({board}), '[^a-z0-9]', '', 'g') AS board_key,
                   {_power(active, active_unit, active_default)} AS kw,
                   {_power(reactive, reactive_unit, reactive_default, reactive=True)} AS kvar
            FROM read_csv(?, delim=?, all_varchar=true, header=true, ignore_errors=true, null_padding=true)
        )
        SELECT ts, coalesce(a.code, b.code) AS circuit_code, kw, kvar
        FROM source_rows
        LEFT JOIN point_alias a ON a.alias = point_key
        LEFT JOIN point_alias b ON b.alias = board_key
    """, [str(path), delimiter])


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


def process_history_csv(content: bytes, circuits: list[dict]) -> tuple[dict, bytes]:
    text, delimiter, headers = _source(content)
    mappings, aliases = catalogue_measurements(circuits)
    if not mappings:
        raise ValueError("La sede aún no tiene equipos identificados en el plano para vincular las lecturas.")
    try:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "history.csv"
            target = source.with_name("readings_15m.parquet")
            source.write_text(text, encoding="utf-8", newline="")
            with duckdb.connect(config={"threads": "2", "memory_limit": "128MB", "temp_directory": directory}) as con:
                con.execute("CREATE TEMP TABLE catalogue(code VARCHAR, floor_number INTEGER, area_id VARCHAR, parent_code VARCHAR)")
                con.executemany("INSERT INTO catalogue VALUES (?, ?, ?, ?)", mappings)
                _bronze(con, source, delimiter, headers, aliases)
                con.execute("""
                    CREATE TEMP TABLE silver AS
                    WITH cleaned AS (
                        SELECT DISTINCT ts, circuit_code, kw,
                               if(isfinite(kvar) AND abs(kvar) < 10000000, kvar, NULL) AS kvar
                        FROM bronze WHERE ts IS NOT NULL AND year(ts) BETWEEN 2000 AND 2099
                           AND isfinite(kw) AND kw BETWEEN 0 AND 10000000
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
            return summary, target.read_bytes()
    except (duckdb.Error, csv.Error) as exc:
        raise ValueError("No pudimos leer el histórico. Revisa el formato de las fechas y las columnas del archivo.") from exc
