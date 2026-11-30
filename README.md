# FisiOps · Zeia Copilot — Centro de Mando Ejecutivo IA & Energía

> **HACK[CIS] UNI 2026 · Track IA & Energía (Sponsor: Zeia)**  
> **Caso Real:** *Cliente de prueba S.A. — Sede Salaverry* (Suministro `0000000`, Kallpa Generación, 686 kW contratados).

Un Gerente General o de Operaciones **no necesita interpretar armónicos ni jerga eléctrica**: necesita saber en 5 segundos **(1)** cuánto de su factura subió por tarifa externa vs. gasto evitable en tienda, **(2)** qué área o piso está quemando dinero, **(3)** aprobar medidas 100% desde la web (o activar nuevas sedes desde cualquier recibo PDF/imagen + plano), y **(4)** proyectar el ahorro en **1 a 300 locales** segmentado por arquetipos de tienda.

---

## Hallazgos Reales Descubiertos (Abr–Set 2026)

1. **Efecto Mercado vs. Efecto Desperdicio:** Entre mayo y setiembre el consumo de la sede bajó **-11.7%** (de `238.4 MWh` a `210.4 MWh` en medidor), pero la factura en dólares subió **+154%** (`US$ 15,419.85` → `US$ 39,209.65`) debido al alza del precio efectivo de energía en Hora Punta (`US$ 38.59` → `US$ 168.07/MWh`), llevando setiembre a **~S/ 204,391** (TC `3.75`).
2. **Consumo Fantasma "Puertas Cerradas" (`00:00–06:59`):** Alumbrado `TG-TR1` (liderado por Piso 2 `TD-A2` y repunte en Piso 1 `TD-A1`) más carga base `TGE-TR1` mantienen consumo continuo de madrugada, con incidencias puntuales como el `19/05` y `20/06` (hasta `124.8 kW`).
3. **Picos 15-min en Hora Punta (`18:00–23:00`):** Arranque simultáneo de `Chiller 1` + `Chiller 2` (`03/07` y `25/07`), elevando la demanda coincidente a `601 kW` en julio (cada kW adicional cuesta **>S/ 75/mes** inc. IGV).
4. **Multas Crónicas por Reactiva Inductiva (`S/ 6,540.36 + IGV` en 6 meses):** Atribuibles a `TG-TR2` (`TF-VM` con factor de potencia `0.14` operando 24/7, `Chiller 1/2`, `UMAS 1/2`) y `TD-FE` (`PF 0.45`).
5. **Reconciliación Honesta (`83.8%` / `16.2%`):** Los 3 alimentadores principales (`SUM3 = TG-TR2 + TG-TR1 + TGE-TR1`) cubren `82.4%–84.8%` del medidor principal Kallpa; el `~16.2%` restante se reporta explícitamente como *Cargas No Sub-medidas*.

---

## Arquitectura Medallón + Multi-Agente

```text
data_raw/ (CSV 754.6 MB · 4.5M filas + 6 PDFs Kallpa + DWG)
   │
   ▼  DuckDB (streaming sin cargar Pandas en RAM) + pdfplumber
data/silver/readings_15m.parquet (6.95 MB, MW→kW, VAr→kVAr, anti-gaps, sin doble conteo)
   │
   ▼  Motor Tarifario Kallpa + Forecasting + Detección Sistémico vs. Puntual
data/gold/*.parquet + invoices_active.json (<20 ms por consulta)
   │
   ├──► FastAPI Backend (backend/)
   │      ├── Agente Ejecutivo con Tool Calling real sobre DuckDB (Gemini SDK `google-genai` + SSE streaming + traza auditable + `site_id`)
   │      ├── Aprobación Web de Plan de Acción (`POST /api/actions/toggle` + franja proactiva Decisión #1 del mes)
   │      ├── Alta Dinámica Universal (`POST /api/sites/onboard` — cualquier recibo PDF/imagen + plano opcional)
   │      ├── Replay Piloto Automático Peak-Guard (episodios reales 25 Jul, 03 Jul y 15 Set tras carga)
   │      ├── Simulador Multi-Sede Segmentado por Arquetipos (1–300 locales) + Forecasting 30d + Business Case PDF
   │      ├── Briefing Ejecutivo por Voz instantáneo (caché disco Sol AI `<0.2 s` + streaming MP3 + fallback Web Speech `es-PE`)
   │      └── Ingesta PDF Drag & Drop thread-safe (validación `%PDF-`, máx. 5 MB)
   │
   └──► Next.js Executive Command Center (frontend/) — Corporativo Claro (Samsara + shadcn/ui + Linear Drawer, `AUDITADO` vs `PROYECCIÓN · POR VALIDAR`)
```

Especificación completa SDD y contratos agénticos en [`SPECS.md`](SPECS.md).

---

## Cómo Ejecutar Localmente

### 1. Variables de entorno (opcional; funciona 100% en modo fallback determinístico)
```bash
cp .env.example .env
# Opcional: añadir GEMINI_API_KEY y credenciales SOL_AI_*
```

### 2. Backend (FastAPI + DuckDB)
```bash
python -m venv .venv
# Windows:
.\.venv\Scripts\pip install -r backend\requirements.txt
# Regenerar Silver/Gold desde el CSV (solo si se tiene data_raw/*.csv):
.\.venv\Scripts\python pipelines\run_medallion.py
.\.venv\Scripts\python pipelines\validate_reconciliation.py
# Levantar API (puerto 8001 libre de conflictos Docker/WSL):
.\.venv\Scripts\uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8001
```

### 3. Frontend (Next.js Corporativo Claro + Proxy `/api/*`)
```bash
cd frontend
npm install
npm run dev
# Abrir http://localhost:3000 (incluye proxy automático hacia 127.0.0.1:8001, Selector Global de Sede, Alta Dinámica Recibo+Plano y Simulador 1–300 por arquetipos)
```

### 4. Tests
```bash
.\.venv\Scripts\pytest backend\tests\test_api.py -v
# 15 passed
```

---

## Equipo FisiOps & Ramas de Trabajo
- **`feat/etl-duckdb` — Jack:** Pipeline Medallón DuckDB/Parquet, parser Kallpa y reconciliación.
- **`feat/frontend-ui` — Eli:** Consola Ejecutiva Next.js (Samsara/shadcn/Linear Drawer), alta dinámica y simulador 1–300.
- **`feat/multiagent-ai` — Jack / Eli:** Agente Ejecutivo Tool Calling, Aprobación Web de Medidas y Voz Sol AI.
- **`docs/topology-business-deliverables` — Juan Pablo y Matías:** Diccionario del plano `.dwg`, deck PDF (≤7 láminas) y Video Demo (≤60 s).

Licencia: **MIT** ([LICENSE](LICENSE)).
