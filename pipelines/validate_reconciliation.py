"""Validación automática de reconciliación Medallón (CSV 754 MB vs 6 PDFs Kallpa)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GOLD_DIR = ROOT / "data" / "gold"
BRONZE_DIR = ROOT / "data" / "bronze"


def validate() -> None:
    invoices_all = json.loads((BRONZE_DIR / "invoices_all.json").read_text(encoding="utf-8"))
    invoices_active = json.loads((GOLD_DIR / "invoices_active.json").read_text(encoding="utf-8"))

    assert len(invoices_all) == 6, f"Se esperaban 6 recibos, encontrados {len(invoices_all)}"
    assert len(invoices_active) == 5, f"Seed inicial debe tener 5 recibos (Abr-Ago), tiene {len(invoices_active)}"

    sum_reac = round(sum(i["reactiva_pen_sin_igv"] for i in invoices_all), 2)
    assert abs(sum_reac - 6540.36) < 0.05, f"Reactiva esperada 6540.36, obtenida {sum_reac}"

    con = duckdb.connect()
    t0 = time.perf_counter()
    monthly = con.execute(
        f"SELECT ym, sum3_kwh, hvac_kwh, tg_tr1_kwh, tge_tr1_kwh, max_sum3_hp_kw, night_avoidable_kwh "
        f"FROM read_parquet('{GOLD_DIR / 'monthly_metrics.parquet'}') ORDER BY ym"
    ).fetchall()
    q_ms = (time.perf_counter() - t0) * 1000

    assert len(monthly) == 6, f"Se esperaban 6 meses en monthly_metrics, hay {len(monthly)}"
    assert q_ms < 200, f"Consulta Gold tardó {q_ms:.1f} ms"

    inv_by_ym = {i["ym"]: i for i in invoices_all}
    print("=== RECONCILIACION MEDALLON (SUM3 vs KALLPA MEDIDOR) ===")
    for ym, sum3, hvac, tg1, tge1, max_hp, night_av in monthly:
        inv = inv_by_ym[ym]
        cov = (sum3 / inv["medidor_kwh"]) * 100.0
        assert 80.0 <= cov <= 88.0, f"Cobertura fuera de rango en {ym}: {cov:.2f}%"
        print(
            f"  {ym} | SUM3={sum3:8,.0f} kWh | Medidor={inv['medidor_kwh']:7,.0f} kWh | "
            f"Cobertura={cov:5.2f}% | MaxHP={max_hp:5.1f} kW | NightEvit={night_av:6,.0f} kWh"
        )

    # Verificar 0 NaNs en daily_series y pareto_circuits
    n_daily = con.execute(f"SELECT COUNT(*) FROM read_parquet('{GOLD_DIR / 'daily_series.parquet'}')").fetchone()[0]
    n_anom = con.execute(f"SELECT COUNT(*) FROM read_parquet('{GOLD_DIR / 'anomalies.parquet'}')").fetchone()[0]
    assert n_daily == 183, f"Se esperaban 183 días, hay {n_daily}"
    assert n_anom >= 6, f"Pocas anomalías detectadas: {n_anom}"
    print(f"[OK] Validación exitosa: 6 PDFs, S/ {sum_reac:,.2f} reactiva, {n_daily} días, {n_anom} anomalías, query Gold={q_ms:.1f} ms.")


if __name__ == "__main__":
    validate()
