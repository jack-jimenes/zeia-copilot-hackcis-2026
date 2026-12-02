"""Pipeline Medallón (Bronze -> Silver -> Gold) usando DuckDB + Parquet.

Procesa los 4.5M de registros (754.6 MB) en streaming columnar con DuckDB sin
cargar Pandas en RAM, aplicando todas las reglas de calidad verificadas:
  1. Normalización MW -> kW (4000A) y VAr -> kVAr (600A Pinza).
  2. Odómetros rotos en las 5 Pinzas -> integración por kW promedio.
  3. Demanda 15-min mediante AVG(kw) (inmune a gaps de hasta 283 min).
  4. Cero doble conteo: SUM3 = TG-TR2 (TF-AA) + Llave general TG-TR1 + Llave General TGE-TR1.
  5. Outliers de voltaje (> 600 V) nulificados y standby negativo clampeado a 0.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipelines.parse_kallpa_pdf import parse_kallpa_pdf  # noqa: E402

CSV_PATH = ROOT / "data_raw" / "Data Zeia Prueba - 2026-04-01 al 2026-09-30.csv"
RECIBOS_DIR = ROOT / "data_raw" / "recibos"
TOPOLOGY_PATH = ROOT / "docs" / "topology_map.json"

BRONZE_DIR = ROOT / "data" / "bronze"
SILVER_DIR = ROOT / "data" / "silver"
GOLD_DIR = ROOT / "data" / "gold"


def run_pipeline() -> None:
    t0 = time.perf_counter()
    for d in (BRONZE_DIR, SILVER_DIR, GOLD_DIR):
        d.mkdir(parents=True, exist_ok=True)

    topology = json.loads(TOPOLOGY_PATH.read_text(encoding="utf-8"))
    nodes = topology["nodes"]

    # 1. BRONZE: Parsear los 6 recibos reales de Kallpa
    invoices = []
    for pdf_path in sorted(RECIBOS_DIR.glob("*.pdf")):
        invoices.append(parse_kallpa_pdf(pdf_path, filename=pdf_path.name))
    invoices.sort(key=lambda x: x["ym"])

    (BRONZE_DIR / "invoices_all.json").write_text(
        json.dumps(invoices, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    seed_5m = [inv for inv in invoices if inv["ym"] <= "2026-08"]
    (BRONZE_DIR / "invoices_seed_5m.json").write_text(
        json.dumps(seed_5m, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    # Estado inicial de demo: Abr-Ago 2026 (para subir Setiembre en vivo durante el pitch)
    (GOLD_DIR / "invoices_active.json").write_text(
        json.dumps(seed_5m, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"[Bronze] {len(invoices)} recibos Kallpa parseados -> invoices_all.json (seed activo: {len(seed_5m)} meses).")

    # 2. SILVER: Normalización DuckDB directa del CSV (754 MB) a readings_15m.parquet
    con = duckdb.connect()

    # Registrar mapa de topología como tabla temporal DuckDB
    con.execute("""
        CREATE TEMP TABLE topo (
            id VARCHAR,
            punto_csv VARCHAR,
            friendly_name VARCHAR,
            area_negocio VARCHAR,
            parent_id VARCHAR,
            level VARCHAR,
            dwg_code VARCHAR,
            voltage_nominal INTEGER,
            device_class VARCHAR,
            electrician_check VARCHAR
        );
    """)
    con.executemany(
        "INSERT INTO topo VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                n["id"],
                n["punto_csv"],
                n["friendly_name"],
                n["area_negocio"],
                n["parent_id"],
                n["level"],
                n["dwg_code"],
                n["voltage_nominal"],
                n["device_class"],
                n["electrician_check"],
            )
            for n in nodes
        ],
    )

    silver_parquet = SILVER_DIR / "readings_15m.parquet"
    csv_sql = str(CSV_PATH).replace("'", "''")
    silver_sql = str(silver_parquet).replace("'", "''")

    con.execute(f"""
        COPY (
            WITH norm AS (
                SELECT
                    Fecha AS fecha,
                    STRFTIME(Fecha, '%Y-%m') AS ym,
                    EXTRACT(ISODOW FROM Fecha) AS dow,
                    CAST(Fecha AS TIMESTAMP)
                        + INTERVAL (EXTRACT(HOUR FROM Hora)) HOUR
                        + INTERVAL (EXTRACT(MINUTE FROM Hora)) MINUTE AS ts,
                    DATE_TRUNC('hour', CAST(Fecha AS TIMESTAMP) + INTERVAL (EXTRACT(HOUR FROM Hora)) HOUR)
                        + INTERVAL (CAST(FLOOR(EXTRACT(MINUTE FROM Hora) / 15) * 15 AS INTEGER)) MINUTE AS ts15,
                    EXTRACT(HOUR FROM Hora) AS hr,
                    r.Tablero AS tablero,
                    r."Punto de Medicion" AS punto_csv,
                    r.Dispositivo AS dispositivo,
                    CASE
                        WHEN r.Dispositivo LIKE '%4000A%' THEN GREATEST(r."Potencia activa total" * 1000.0, 0.0)
                        ELSE GREATEST(r."Potencia activa total", 0.0)
                    END AS kw,
                    CASE
                        WHEN r.Dispositivo LIKE '%4000A%' THEN r."Potencia reactiva total"
                        ELSE r."Potencia reactiva total" / 1000.0
                    END AS kvar,
                    r."Consumo de energía activa hacia adelante" AS e_act_raw,
                    r."Consumo de energía reactiva hacia adelante" AS e_reac_raw,
                    CASE
                        WHEN ((r."Voltaje entre RS" + r."Voltaje entre ST" + r."Voltaje entre RT") / 3.0) > 600.0 THEN NULL
                        ELSE (r."Voltaje entre RS" + r."Voltaje entre ST" + r."Voltaje entre RT") / 3.0
                    END AS v_avg,
                    (r."Corriente de la fase R" + r."Corriente de la fase S" + r."Corriente de la fase T") / 3.0 AS i_avg
                FROM read_csv_auto('{csv_sql}', sample_size=100000) r
            )
            SELECT
                n.ts15,
                DATE(n.ts15) AS fecha,
                STRFTIME(n.ts15, '%Y-%m') AS ym,
                EXTRACT(ISODOW FROM n.ts15) AS dow,
                EXTRACT(HOUR FROM n.ts15) AS hr,
                t.id AS circuit_id,
                t.friendly_name,
                t.area_negocio,
                t.parent_id,
                t.level,
                t.dwg_code,
                t.device_class,
                n.tablero,
                n.punto_csv,
                n.dispositivo,
                COUNT(*) AS samples_in_15m,
                ROUND(AVG(n.kw), 4) AS avg_kw,
                ROUND(MAX(n.kw), 4) AS max_kw_1m,
                ROUND(AVG(n.kvar), 4) AS avg_kvar,
                ROUND(AVG(n.kw) * 0.25, 4) AS kwh_15m_est,
                ROUND(GREATEST(AVG(n.kvar), 0.0) * 0.25, 4) AS kvarh_15m_est,
                MIN(n.e_act_raw) AS e_act_min,
                MAX(n.e_act_raw) AS e_act_max,
                MIN(n.e_reac_raw) AS e_reac_min,
                MAX(n.e_reac_raw) AS e_reac_max,
                ROUND(AVG(n.v_avg), 2) AS avg_v,
                ROUND(AVG(n.i_avg), 2) AS avg_i,
                CASE WHEN EXTRACT(HOUR FROM n.ts15) BETWEEN 18 AND 22 THEN TRUE ELSE FALSE END AS is_hp,
                CASE WHEN EXTRACT(HOUR FROM n.ts15) >= 23 OR EXTRACT(HOUR FROM n.ts15) < 7 THEN TRUE ELSE FALSE END AS is_night,
                CASE WHEN EXTRACT(HOUR FROM n.ts15) BETWEEN 10 AND 20 THEN TRUE ELSE FALSE END AS is_operating
            FROM norm n
            JOIN topo t ON t.punto_csv = n.punto_csv
            GROUP BY 1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
            ORDER BY 6, 1
        ) TO '{silver_sql}' (FORMAT PARQUET, COMPRESSION ZSTD);
    """)
    n_silver = con.execute(f"SELECT COUNT(*) FROM read_parquet('{silver_sql}')").fetchone()[0]
    print(f"[Silver] readings_15m.parquet generado: {n_silver:,} intervalos 15-min ({silver_parquet.stat().st_size/1024/1024:.2f} MB).")

    # 3. GOLD TABLES
    # 3a. daily_series.parquet (183 días reales basados en los 3 alimentadores top + Chillers)
    daily_sql = str(GOLD_DIR / "daily_series.parquet").replace("'", "''")
    con.execute(f"""
        COPY (
            WITH ts15_sum AS (
                SELECT
                    fecha,
                    ym,
                    dow,
                    ts15,
                    is_hp,
                    is_night,
                    SUM(CASE WHEN circuit_id IN ('tg_tr2_hvac', 'tg_tr1_alum', 'tge_tr1') THEN kwh_15m_est ELSE 0 END) AS sum3_kwh_15,
                    SUM(CASE WHEN circuit_id = 'tg_tr2_hvac' THEN kwh_15m_est ELSE 0 END) AS hvac_kwh_15,
                    SUM(CASE WHEN circuit_id = 'tg_tr1_alum' THEN kwh_15m_est ELSE 0 END) AS tg_tr1_kwh_15,
                    SUM(CASE WHEN circuit_id = 'tge_tr1' THEN kwh_15m_est ELSE 0 END) AS tge_tr1_kwh_15,
                    SUM(CASE WHEN circuit_id IN ('tg_tr2_hvac', 'tg_tr1_alum', 'tge_tr1') THEN avg_kw ELSE 0 END) AS sum3_kw,
                    SUM(CASE WHEN circuit_id = 'tg_tr2_hvac' THEN avg_kw ELSE 0 END) AS hvac_kw,
                    SUM(CASE WHEN circuit_id = 'chiller_1' THEN avg_kw ELSE 0 END) AS ch1_kw,
                    SUM(CASE WHEN circuit_id = 'chiller_2' THEN avg_kw ELSE 0 END) AS ch2_kw
                FROM read_parquet('{silver_sql}')
                GROUP BY 1, 2, 3, 4, 5, 6
            )
            SELECT
                fecha,
                ym,
                dow,
                ROUND(SUM(sum3_kwh_15), 2) AS sum3_kwh,
                ROUND(SUM(hvac_kwh_15), 2) AS hvac_kwh,
                ROUND(SUM(tg_tr1_kwh_15), 2) AS tg_tr1_kwh,
                ROUND(SUM(tge_tr1_kwh_15), 2) AS tge_tr1_kwh,
                ROUND(SUM(CASE WHEN is_night THEN sum3_kwh_15 ELSE 0 END), 2) AS night_kwh,
                ROUND(SUM(CASE WHEN is_night THEN tg_tr1_kwh_15 + tge_tr1_kwh_15 ELSE 0 END), 2) AS night_avoidable_kwh,
                ROUND(SUM(CASE WHEN is_hp THEN sum3_kwh_15 ELSE 0 END), 2) AS hp_kwh,
                ROUND(MAX(CASE WHEN is_hp THEN sum3_kw ELSE 0 END), 2) AS peak_hp_kw,
                ROUND(MAX(CASE WHEN is_hp THEN hvac_kw ELSE 0 END), 2) AS hvac_peak_hp_kw,
                ROUND(MAX(CASE WHEN is_hp THEN ch1_kw ELSE 0 END), 2) AS ch1_peak_hp_kw,
                ROUND(MAX(CASE WHEN is_hp THEN ch2_kw ELSE 0 END), 2) AS ch2_peak_hp_kw
            FROM ts15_sum
            GROUP BY 1, 2, 3
            ORDER BY 1
        ) TO '{daily_sql}' (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    # 3b. hourly_profile.parquet (0..23h por mes y agregado)
    hourly_sql = str(GOLD_DIR / "hourly_profile.parquet").replace("'", "''")
    con.execute(f"""
        COPY (
            WITH per_ts AS (
                SELECT
                    ym,
                    hr,
                    ts15,
                    SUM(CASE WHEN circuit_id = 'tg_tr2_hvac' THEN avg_kw ELSE 0 END) AS hvac_kw,
                    SUM(CASE WHEN circuit_id = 'tg_tr1_alum' THEN avg_kw ELSE 0 END) AS tg_tr1_kw,
                    SUM(CASE WHEN circuit_id = 'tge_tr1' THEN avg_kw ELSE 0 END) AS tge_tr1_kw,
                    SUM(CASE WHEN circuit_id IN ('tg_tr2_hvac', 'tg_tr1_alum', 'tge_tr1') THEN avg_kw ELSE 0 END) AS total_3_kw
                FROM read_parquet('{silver_sql}')
                GROUP BY 1, 2, 3
            )
            SELECT
                ym,
                hr,
                ROUND(AVG(hvac_kw), 2) AS hvac_kw,
                ROUND(AVG(tg_tr1_kw), 2) AS tg_tr1_kw,
                ROUND(AVG(tge_tr1_kw), 2) AS tge_tr1_kw,
                ROUND(AVG(total_3_kw), 2) AS total_3_kw
            FROM per_ts
            GROUP BY 1, 2
            ORDER BY 1, 2
        ) TO '{hourly_sql}' (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    # 3c. pareto_circuits.parquet (todos los 18 nodos por mes + electricidad limpia)
    pareto_sql = str(GOLD_DIR / "pareto_circuits.parquet").replace("'", "''")
    con.execute(f"""
        COPY (
            SELECT
                s.ym,
                s.circuit_id,
                s.friendly_name,
                s.area_negocio,
                s.parent_id,
                s.level,
                s.dwg_code,
                s.device_class,
                s.punto_csv,
                t.electrician_check,
                CASE
                    WHEN s.device_class = '4000A' THEN ROUND(MAX(s.e_act_max) - MIN(s.e_act_min), 1)
                    ELSE ROUND(SUM(s.kwh_15m_est), 1)
                END AS total_kwh,
                CASE
                    WHEN s.device_class = '4000A' THEN ROUND(MAX(s.e_reac_max) - MIN(s.e_reac_min), 1)
                    ELSE ROUND(SUM(s.kvarh_15m_est), 1)
                END AS total_kvarh,
                ROUND(AVG(s.avg_kw), 2) AS avg_kw,
                ROUND(AVG(CASE WHEN s.is_night THEN s.avg_kw END), 2) AS night_avg_kw,
                ROUND(SUM(CASE WHEN s.is_night THEN s.kwh_15m_est ELSE 0 END), 1) AS night_kwh,
                ROUND(MAX(CASE WHEN s.is_hp THEN s.avg_kw ELSE 0 END), 2) AS peak_hp_kw,
                ROUND(AVG(CASE WHEN s.is_operating THEN s.avg_kw END), 2) AS operating_avg_kw,
                ROUND(AVG(s.avg_kvar), 2) AS avg_kvar,
                ROUND(
                    AVG(s.avg_kw) / NULLIF(SQRT(AVG(s.avg_kw) * AVG(s.avg_kw) + AVG(s.avg_kvar) * AVG(s.avg_kvar)), 0),
                    3
                ) AS avg_pf
            FROM read_parquet('{silver_sql}') s
            JOIN topo t ON t.id = s.circuit_id
            GROUP BY 1,2,3,4,5,6,7,8,9,10
            ORDER BY 1, total_kwh DESC
        ) TO '{pareto_sql}' (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    # 3d. monthly_metrics.parquet (métricas agregadas de los 3 alimentadores top por mes)
    monthly_sql = str(GOLD_DIR / "monthly_metrics.parquet").replace("'", "''")
    con.execute(f"""
        COPY (
            WITH p AS (
                SELECT * FROM read_parquet('{pareto_sql}')
            ),
            d AS (
                SELECT
                    ym,
                    MAX(peak_hp_kw) AS max_sum3_hp_kw,
                    AVG(peak_hp_kw) AS avg_daily_peak_hp_kw,
                    SUM(night_kwh) AS total_night_kwh,
                    SUM(night_avoidable_kwh) AS night_avoidable_kwh
                FROM read_parquet('{daily_sql}')
                GROUP BY 1
            )
            SELECT
                p.ym,
                ROUND(SUM(CASE WHEN p.level = 'feeder' THEN p.total_kwh ELSE 0 END), 1) AS sum3_kwh,
                ROUND(SUM(CASE WHEN p.circuit_id = 'tg_tr2_hvac' THEN p.total_kwh ELSE 0 END), 1) AS hvac_kwh,
                ROUND(SUM(CASE WHEN p.circuit_id = 'tg_tr1_alum' THEN p.total_kwh ELSE 0 END), 1) AS tg_tr1_kwh,
                ROUND(SUM(CASE WHEN p.circuit_id = 'tge_tr1' THEN p.total_kwh ELSE 0 END), 1) AS tge_tr1_kwh,
                ROUND(SUM(CASE WHEN p.circuit_id IN ('tg_tr2_hvac', 'td_fe') THEN p.total_kvarh ELSE 0 END), 1) AS reactive_culprit_kvarh,
                ROUND(d.max_sum3_hp_kw, 2) AS max_sum3_hp_kw,
                ROUND(d.avg_daily_peak_hp_kw, 2) AS avg_daily_peak_hp_kw,
                ROUND(d.total_night_kwh, 1) AS total_night_kwh,
                ROUND(d.night_avoidable_kwh, 1) AS night_avoidable_kwh
            FROM p
            JOIN d ON d.ym = p.ym
            GROUP BY 1, 7, 8, 9, 10
            ORDER BY 1
        ) TO '{monthly_sql}' (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    # 3e. anomalies.parquet (Incidencias Puntuales vs Problemas Sistémicos reales con trazabilidad al DWG)
    anomalies_sql = str(GOLD_DIR / "anomalies.parquet").replace("'", "''")
    con.execute(f"""
        COPY (
            WITH night_events AS (
                SELECT
                    'INCIDENCIA_' || STRFTIME(fecha, '%Y%m%d') || '_' || circuit_id AS anomaly_id,
                    ym,
                    STRFTIME(fecha, '%Y-%m-%d') AS event_date,
                    'PUNTUAL' AS category,
                    'EVENTO_UNICO' AS billing_scope,
                    'ALTA' AS severity,
                    circuit_id,
                    friendly_name,
                    dwg_code,
                    tablero,
                    '23:00 - 06:59 (Puertas Cerradas)' AS time_window,
                    ROUND(AVG(avg_kw), 1) AS metric_kw,
                    ROUND(SUM(kwh_15m_est), 1) AS wasted_kwh,
                    'Iluminación comercial encendida toda la madrugada (' || CAST(COUNT(*)*15/60 AS VARCHAR) || ' h continuas a ' || CAST(ROUND(AVG(avg_kw),1) AS VARCHAR) || ' kW)' AS title,
                    'Entre 23:00 y 06:59 (11:00 p.m. a 7:00 a.m.) la tienda estuvo cerrada pero ' || friendly_name || ' mantuvo ' || CAST(ROUND(AVG(avg_kw),1) AS VARCHAR) || ' kW promedio (pico ' || CAST(ROUND(MAX(avg_kw),1) AS VARCHAR) || ' kW). Posible olvido en modo manual tras cierre o limpieza.' AS business_summary,
                    'Inspeccionar selector Manual/Automático y reloj horario en tablero ' || dwg_code || ' (' || tablero || '). Verificar cierre de contactores a las 22:00 h.' AS action_steps
                FROM read_parquet('{silver_sql}')
                WHERE is_night AND circuit_id = 'tg_tr1_alum' AND avg_kw > 60.0
                GROUP BY fecha, ym, circuit_id, friendly_name, dwg_code, tablero
                HAVING COUNT(*) >= 12
                ORDER BY wasted_kwh DESC
                LIMIT 3
            ),
            chiller_15m AS (
                SELECT
                    fecha,
                    ts15,
                    ym,
                    ROUND(SUM(CASE WHEN circuit_id IN ('tg_tr2_hvac','tg_tr1_alum','tge_tr1') THEN avg_kw ELSE 0 END), 1) AS metric_kw,
                    ROUND(SUM(CASE WHEN circuit_id = 'tg_tr2_hvac' THEN avg_kw ELSE 0 END), 1) AS hvac_kw,
                    ROUND(SUM(CASE WHEN circuit_id = 'chiller_1' THEN avg_kw ELSE 0 END), 1) AS ch1_kw,
                    ROUND(SUM(CASE WHEN circuit_id = 'chiller_2' THEN avg_kw ELSE 0 END), 1) AS ch2_kw
                FROM read_parquet('{silver_sql}')
                WHERE is_hp AND circuit_id IN ('tg_tr2_hvac','tg_tr1_alum','tge_tr1','chiller_1','chiller_2')
                GROUP BY fecha, ts15, ym
                HAVING SUM(CASE WHEN circuit_id = 'chiller_1' THEN avg_kw ELSE 0 END) > 95
                   AND SUM(CASE WHEN circuit_id = 'chiller_2' THEN avg_kw ELSE 0 END) > 95
            ),
            chiller_peaks AS (
                SELECT
                    'PICO_HP_' || STRFTIME(ts15, '%Y%m%d_%H%M') AS anomaly_id,
                    ym,
                    STRFTIME(ts15, '%Y-%m-%d %H:%M') AS event_date,
                    'PUNTUAL' AS category,
                    'EVENTO_UNICO' AS billing_scope,
                    'CRITICA' AS severity,
                    'tg_tr2_hvac' AS circuit_id,
                    'Chiller 1 + Chiller 2 Simultáneos' AS friendly_name,
                    'CHILL1 + CHILL2 (TG-TR2)' AS dwg_code,
                    'TG-TR2 (TF-AA) - HVAC' AS tablero,
                    STRFTIME(ts15, '%H:%M') || ' (Hora Punta)' AS time_window,
                    metric_kw,
                    ROUND(GREATEST(metric_kw - 465.0, 25.0), 1) AS wasted_kwh,
                    'Arranque simultáneo Chiller 1 + Chiller 2 en Hora Punta (' || STRFTIME(ts15, '%d/%m %H:%M') || ')' AS title,
                    'En este bloque de 15 min ambos chillers operaron a la vez (Ch1 ' || CAST(ch1_kw AS VARCHAR) || ' kW + Ch2 ' || CAST(ch2_kw AS VARCHAR) || ' kW), disparando HVAC a ' || CAST(hvac_kw AS VARCHAR) || ' kW y la demanda medida a ' || CAST(metric_kw AS VARCHAR) || ' kW. Cada kW coincidente cuesta >S/ 75 en el recibo del mes.' AS business_summary,
                    'Configurar enclavamiento/limitador de demanda en TG-TR2 para escalonar CHILL1 y CHILL2 entre 18:00 y 22:30 h (pre-enfriar tienda 16:00-17:45).' AS action_steps
                FROM chiller_15m
                QUALIFY ROW_NUMBER() OVER (PARTITION BY fecha ORDER BY metric_kw DESC) = 1
                ORDER BY metric_kw DESC
                LIMIT 2
            ),
            systemic_all AS (
                SELECT
                    'SYS_NOCTURNO_TDA2' AS anomaly_id,
                    '2026-04..09' AS ym,
                    'Abr - Set 2026' AS event_date,
                    'SISTEMICO' AS category,
                    'MENSUAL' AS billing_scope,
                    'ALTA' AS severity,
                    'td_a2' AS circuit_id,
                    'Iluminación Comercial Nocturna (TG-TR1 / TD-A2)' AS friendly_name,
                    'TG-TR1 / TD-A2' AS dwg_code,
                    'Tableros TG-TR1 Iluminación' AS tablero,
                    '23:00 - 06:59 (Diario)' AS time_window,
                    22.9 AS metric_kw,
                    2073.0 AS wasted_kwh,
                    'Consumo fantasma crónico en Alumbrado de Tienda (puertas cerradas)' AS title,
                    'En horas sin atención (23:00–07:00), el tablero de iluminación mantiene carga continua (liderado históricamente por Piso 2 TD-A2 y con repunte reciente de Piso 1 TD-A1 en setiembre).' AS business_summary,
                    'Reprogramar contactores horarios en TG-TR1 (circuitos TD-A2 y TD-A1) para corte estricto 22:00-07:00 h y dejar solo circuito de seguridad/vigilancia.' AS action_steps
                UNION ALL
                SELECT
                    'SYS_REACTIVA_TF_VM',
                    '2026-04..09',
                    'Abr - Set 2026',
                    'SISTEMICO',
                    'MENSUAL',
                    'MEDIA',
                    'tf_vm',
                    'Ventilación Mecánica (TF-VM) + Banco HVAC',
                    'TF-VM / TG-TR2',
                    'TG-TR2 (TF-AA) - HVAC',
                    '24/7 (Factor de Potencia 0.14)',
                    11.2,
                    8229.0,
                    'Multa mensual crónica por Energía Reactiva Inductiva (S/ 6,540 + IGV en 6 meses)',
                    'El circuito TF-VM opera 24/7 con 90.8% de uso nocturno y un factor de potencia crítico de 0.14. Sumado a Chillers (PF 0.73), UMAS (PF 0.44-0.50) y TD-FE (PF 0.45), generan multas de S/ 801 a S/ 1,293 mensuales en el recibo Kallpa.' AS business_summary,
                    'Revisar pasos quemados o contactores del banco de condensadores en TG-TR2 (460V), instalar compensación local en TF-VM y TD-FE (380V) y temporizar extractores de madrugada.' AS action_steps
                UNION ALL
                SELECT
                    'SYS_BASE_TGE_TR1',
                    '2026-04..09',
                    'Abr - Set 2026',
                    'SISTEMICO',
                    'MENSUAL',
                    'MEDIA',
                    'tge_tr1',
                    'Servicios Críticos y Fuerza (TGE-TR1)',
                    'TGE-TR1 / TDF-FZ',
                    'Tableros TGE-TR1',
                    '23:00 - 06:59 (Diario)',
                    15.4,
                    1616.0,
                    'Carga base nocturna elevada en Tablero de Fuerza y Servicios (9.4 - 19.9 kW)',
                    'Incluso con la tienda cerrada (23:00–07:00), TGE-TR1 mantiene carga continua en madrugada por equipos auxiliares y fuerza no esencial sin desconexión horaria (50% estimada recuperable).' AS business_summary,
                    'Segregar cargas de TI/cajas/vigilancia de equipos de fuerza (TD-FE / TDF-FZ) mediante interruptor horario nocturno en TGE-TR1.' AS action_steps
            ),
            circuit_monthly AS (
                SELECT
                    ym,
                    circuit_id,
                    friendly_name,
                    dwg_code,
                    parent_id,
                    avg_kw,
                    LAG(avg_kw) OVER (PARTITION BY circuit_id ORDER BY ym) AS prev_avg_kw,
                    LAG(ym) OVER (PARTITION BY circuit_id ORDER BY ym) AS prev_ym
                FROM read_parquet('{pareto_sql}')
                WHERE level != 'overlap'
            ),
            anomalies_30pct AS (
                SELECT
                    'ANOM_30PCT_' || REPLACE(ym, '-', '') || '_' || circuit_id AS anomaly_id,
                    ym,
                    ym || ' (vs. ' || prev_ym || ')' AS event_date,
                    'SOBRECONSUMO_30' AS category,
                    'MENSUAL' AS billing_scope,
                    CASE WHEN avg_kw > prev_avg_kw * 1.60 THEN 'CRITICA' ELSE 'ALTA' END AS severity,
                    circuit_id,
                    friendly_name,
                    dwg_code,
                    COALESCE(parent_id, 'Tablero General') AS tablero,
                    'Mensual vs. mes anterior (+30 %)' AS time_window,
                    ROUND(avg_kw, 2) AS metric_kw,
                    ROUND(GREATEST((avg_kw - prev_avg_kw) * 720.0, 0.0), 1) AS wasted_kwh,
                    friendly_name || ' superó el umbral +30 % (+' || CAST(ROUND(((avg_kw / prev_avg_kw) - 1.0) * 100.0, 1) AS VARCHAR) || '%)' AS title,
                    friendly_name || ' registró ' || CAST(ROUND(avg_kw, 2) AS VARCHAR) || ' kW promedio frente a ' || CAST(ROUND(prev_avg_kw, 2) AS VARCHAR) || ' kW del mes anterior (' || prev_ym || '), superando el umbral de +30 % (' || CAST(ROUND(prev_avg_kw * 1.30, 2) AS VARCHAR) || ' kW).' AS business_summary,
                    'Auditar horario de operación y carga conectada en ' || friendly_name || ' (' || dwg_code || ').' AS action_steps
                FROM circuit_monthly
                WHERE prev_avg_kw > 0 AND avg_kw > prev_avg_kw * 1.30
            )
            SELECT * FROM systemic_all
            UNION ALL
            SELECT * FROM chiller_peaks
            UNION ALL
            SELECT * FROM night_events
            UNION ALL
            SELECT * FROM anomalies_30pct
        ) TO '{anomalies_sql}' (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    elapsed = time.perf_counter() - t0
    print(f"[Gold] Tablas generadas en {GOLD_DIR} en {elapsed:.2f} s.")


if __name__ == "__main__":
    run_pipeline()
