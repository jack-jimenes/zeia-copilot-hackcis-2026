# SPECS.md — Especificación Técnica y Trazabilidad (Spec-Driven Development)

**Proyecto:** FisiOps · Zeia Copilot (`zeia-copilot-hackcis-2026`)  
**Sponsor & Track:** Zeia — IA & Energía (HACK[CIS] UNI 2026)  
**Caso Real:** *Cliente de prueba S.A. — Sede Salaverry* (Suministro `0000000`, Kallpa Generación, 686 kW contratados).

---

## 1. Problema de Negocio & Buyer Persona
Un **Gerente General o de Operaciones** sin formación eléctrica no interpreta armónicos ni kVAr crudos. Entre mayo y setiembre 2026, el consumo de Salaverry bajó **-11.7%** (`238.4 → 210.4 MWh` en medidor), pero la factura en dólares saltó **+154%** (`US$ 15,419.85 → US$ 39,209.65`) por el alza de tarifa efectiva en Hora Punta (`US$ 38.59 → US$ 168.07/MWh`), alcanzando **S/ 204,391** en setiembre (TC `3.75`). El gerente necesita separar qué sube por el mercado externo vs. cuánto dinero puede recuperar dentro de su tienda y despachar órdenes al instante.

---

## 2. Requisitos Funcionales (RF)
| ID | Requisito | Implementación Exacta | Verificación |
|---|---|---|---|
| **RF-01** | **Auditoría Forense Mercado vs. Desperdicio** | `backend/app/services/analytics.py` (`compute_forensic_breakdown`) | `test_forensic_and_no_spoilers` |
| **RF-02** | **Coherencia Matemática & Cero Doble Conteo** | `pipelines/run_medallion.py` (`SUM3 = TG-TR2 + TG-TR1 + TGE-TR1`; cobertura `83.8%` + `16.2%` resto de sede; alertas `MENSUAL` ≤ `desperdicio_total_pen`) | `validate_reconciliation.py` + `test_anomaly_math_invariant` |
| **RF-03** | **Copiloto Agéntico con Tool Calling Real DuckDB** | `backend/app/agents/tools.py` (`get_monthly_forensic`, `query_circuit_metrics`, `get_peak_and_night_incidents`, `simulate_executive_savings`) + `orchestrator.py` (SSE streaming + `tool_trace` visible) | `test_agent_tool_calling_and_trace` |
| **RF-04** | **Traductor Gerente ↔ Electricista (WhatsApp 1-Clic)** | `backend/app/agents/work_order.py` + `DualAgentPanel.tsx` (burbuja WhatsApp con código de plano `.dwg`) | `test_work_order_generation` |
| **RF-05** | **Replay Autónomo Peak-Guard (25 Jul / 03 Jul)** | `GET /api/peak-guard/replay` + `PeakGuardReplay.tsx` sobre intervalos 15-min reales de `readings_15m.parquet` | `test_peak_guard_replay` |
| **RF-06** | **Briefing Ejecutivo por Voz (Sol AI Instantáneo)** | `backend/app/services/voice.py` (`GET /api/voice/briefing/stream` con pre-caché MP3 + `sol.speech.stream` + fallback Web Speech `es-PE`) | `test_voice_streaming_and_cache` |
| **RF-07** | **Simulador Multi-Sede & Business Case PDF** | `backend/app/services/simulator.py` (factor SEIN `0.22 kg CO2/kWh`, badge `PROYECCION_POR_VALIDAR`) + `BusinessCaseModal.tsx` | `test_simulator_assumptions_and_forecast_match` |
| **RF-08** | **Ingesta Live PDF Medallón (Bronze→Silver→Gold→Agente)** | `POST /api/invoices/upload` + `PdfUploadModal.tsx` (seed `Abr–Ago` y carga live de `SET 2026`) | `test_live_upload_september_and_restore` |

---

## 3. Requisitos No Funcionales, Seguridad y Latencia (RNF)
- **RNF-01 (Escala de Datos):** Procesamiento columnar con DuckDB de `4,508,280` filas (`754.6 MB`) sin cargar Pandas en RAM → `readings_15m.parquet` (`6.95 MB`) + consultas Gold `< 25 ms`.
- **RNF-02 (Latencia Demo):** Audio Sol AI pre-cacheado `< 0.2 s` (`stream` HTTP `audio/mpeg`); Copiloto Gemini `thinking_level="minimal"` + SSE token-a-token.
- **RNF-03 (Seguridad de Ingesta):** `MAX_UPLOAD_BYTES = 5 MB` (`413`), firma mágica `%PDF-` (`400`), parser defensivo (`422`), escritura atómica con `threading.Lock()`.
- **RNF-04 (Seguridad Agéntica & Secretos):** `max_length=500`, guardrail anti-*prompt injection*, CORS explícito sin `*`, `0` API keys en historial Git.
- **RNF-05 (Separación Auditado vs. Proyección):** Toda cifra proyectada (Multi-Sede, Capex, CO₂, Payback) muestra badge `PROYECCIÓN · POR VALIDAR`.

---

## 4. Arquitectura de Endpoints FastAPI (`backend/app/main.py`)
- `GET /health`
- `GET /api/dashboard?tc=3.75&month=2026-08`
- `GET /api/peak-guard/replay?episode=2026-07-25&tc=3.75`
- `POST /api/simulate`
- `POST /api/agent/chat` y `POST /api/agent/chat/stream` (SSE)
- `POST /api/agent/work-order`
- `POST /api/voice/briefing` y `GET /api/voice/briefing/stream` (`audio/mpeg`)
- `POST /api/invoices/upload`, `POST /api/invoices/load-september`, `POST /api/invoices/reset-demo`
