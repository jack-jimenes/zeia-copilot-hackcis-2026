"""Contrasta fuentes privadas y derivados sin escribir en el paquete activo."""
import hashlib
import json
import tempfile
from pathlib import Path

import duckdb

from pipelines import run_medallion as etl


def audit():
    con = duckdb.connect()
    topology = json.loads(etl.TOPOLOGY_PATH.read_text(encoding="utf-8"))
    nodes = topology["nodes"]
    points = {n["punto_csv"] for n in nodes}
    parents = {n["id"] for n in nodes}
    assert len(points) == len(nodes) == len(parents)
    assert all(not n["parent_id"] or n["parent_id"] in parents for n in nodes)
    for node in nodes:
        seen = set()
        item = node
        while item["parent_id"]:
            assert item["id"] not in seen, "Ciclo en la topología"
            seen.add(item["id"])
            item = next(n for n in nodes if n["id"] == item["parent_id"])
    raw = con.execute('SELECT "Punto de Medicion", count(*), min(Fecha), max(Fecha) FROM read_csv_auto(?, sample_size=100000) GROUP BY 1', [str(etl.CSV_PATH)]).fetchall()
    print("CSV", sum(row[1] for row in raw), "filas", len(raw), "puntos", min(row[2] for row in raw), max(row[3] for row in raw))
    print("Sin mapa:", len({r[0] for r in raw} - points), "sin CSV:", len(points - {r[0] for r in raw}))
    cadence = con.execute("""
        WITH minutes AS (
            SELECT "Punto de Medicion", Fecha, EXTRACT(HOUR FROM Hora), EXTRACT(MINUTE FROM Hora),
                   COUNT(*) AS samples, COUNT(DISTINCT Hora) AS times
            FROM read_csv_auto(?, sample_size=100000) GROUP BY 1,2,3,4
        )
        SELECT SUM(samples - times), COUNT(*) FILTER (WHERE samples > 1), MAX(samples)
        FROM minutes
    """, [str(etl.CSV_PATH)]).fetchone()
    print("Registros con marca repetida por punto / minutos con múltiples muestras / máximo por minuto:", cadence)
    drawing = next(etl.CSV_PATH.parent.glob("*.dwg")).read_bytes()
    print("DWG", drawing[:6].decode("ascii"), hashlib.sha256(drawing).hexdigest())
    original = (etl.BRONZE_DIR, etl.SILVER_DIR, etl.GOLD_DIR)
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder)
        try:
            etl.BRONZE_DIR, etl.SILVER_DIR, etl.GOLD_DIR = [scratch / p.name for p in original]
            etl.run_pipeline()
            fresh = json.loads((etl.BRONZE_DIR / "invoices_all.json").read_text(encoding="utf-8"))
            old = json.loads((original[0] / "invoices_all.json").read_text(encoding="utf-8"))
            bills = {r["ym"]: r for r in old}
            for inv in fresh:
                ym = inv["ym"]
                gold = con.execute("SELECT sum3_kwh FROM read_parquet(?) WHERE ym=?", [str(original[2] / "monthly_metrics.parquet"), ym]).fetchone()[0]
                print(ym, "campos distintos:", [k for k in inv if inv[k] != bills.get(ym, {}).get(k)], "diferencia subtotal+IGV USD:", round(inv["subtotal_usd"]+inv["igv_usd"]-inv["total_usd"],2), "cobertura:", round(100*gold/inv["medidor_kwh"],2))
            for directory, source in zip((etl.SILVER_DIR, etl.GOLD_DIR), original[1:]):
                for table in sorted(directory.glob("*.parquet")):
                    new, prev = str(table), str(source / table.name)
                    count = con.execute("SELECT count(*) FROM read_parquet(?)", [new]).fetchone()[0]
                    deltas = [con.execute("SELECT count(*) FROM (FROM read_parquet(?) EXCEPT ALL FROM read_parquet(?))", pair).fetchone()[0] for pair in ([new, prev], [prev, new])]
                    print(table.name, count, "filas; diferencias en ambos sentidos:", deltas)
                    keys = {
                        "readings_15m": "ts15, circuit_id", "daily_series": "fecha",
                        "pareto_circuits": "ym, circuit_id", "anomalies": "anomaly_id",
                    }.get(table.stem)
                    if any(deltas) and keys:
                        desc = con.execute("DESCRIBE SELECT * FROM read_parquet(?)", [new]).fetchall()
                        common = {r[0] for r in con.execute("DESCRIBE SELECT * FROM read_parquet(?)", [prev]).fetchall()}
                        names = [row[0] for row in desc if row[0] in common]
                        fields = ", ".join(f'count(*) FILTER (WHERE a."{col}" IS DISTINCT FROM b."{col}")' for col in names)
                        changes = con.execute(f"SELECT {fields} FROM read_parquet(?) a JOIN read_parquet(?) b USING ({keys})", [new, prev]).fetchone()
                        print("  Columnas diferentes:", {k:v for k,v in zip(names, changes) if v})
                        if table.stem == "daily_series":
                            numeric = [c for c in names if c.endswith("_kwh")]
                            maxima = ", ".join(f'max(abs(a."{c}" - b."{c}"))' for c in numeric)
                            differences = con.execute(f"SELECT {maxima} FROM read_parquet(?) a JOIN read_parquet(?) b USING ({keys})", [new, prev]).fetchone()
                            print("  Diferencia diaria absoluta máxima en kWh:", max(differences))
            intervals = con.execute("SELECT count(*), sum(samples_in_15m), count(*) FILTER (WHERE samples_in_15m<15), count(*) FILTER (WHERE samples_in_15m>15) FROM read_parquet(?)", [str(etl.SILVER_DIR / "readings_15m.parquet")]).fetchone()
            print("Intervalos / muestras / parciales / >15 muestras:", intervals)
            histogram = con.execute("""
                SELECT samples_in_15m, count(*) AS intervals
                FROM read_parquet(?) GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 8
            """, [str(etl.SILVER_DIR / "readings_15m.parquet")]).fetchall()
            print("Frecuencias más comunes de muestras por intervalo:", histogram)
        finally:
            etl.BRONZE_DIR, etl.SILVER_DIR, etl.GOLD_DIR = original
            con.close()


if __name__ == "__main__":
    audit()
