# SPECS.md — Especificación Técnica y Trazabilidad (Spec-Driven Development)

**Proyecto:** FisiOps · Zeia Copilot (`zeia-copilot-hackcis-2026`)  
**Sponsor & Track:** Zeia — IA & Energía (HACK[CIS] UNI 2026)  
**Caso de Validación:** *Cliente de prueba S.A. — Sede Salaverry* (Kallpa Generación, 686 kW contratados. Los insumos privados están excluidos del repositorio público).

---

## 1. Problema de Negocio & Buyer Persona
Un **Gerente General o de Operaciones** sin formación eléctrica no interpreta armónicos ni kVAr crudos. Entre mayo y setiembre 2026, el consumo de Salaverry bajó **-11.7%** (`238.4 → 210.4 MWh` en medidor), pero la factura en dólares saltó **+154%** (`US$ 15,419.85 → US$ 39,209.65`) por el alza de tarifa efectiva en Hora Punta (`US$ 38.59 → US$ 168.07/MWh`), alcanzando **S/ 204,391** en setiembre (TC `3.75`). El gerente necesita separar qué sube por el mercado externo vs. cuánto dinero puede recuperar dentro de su tienda, visualizar sus pisos y aprobar medidas al instante desde la web.

---

## 2. Arquitectura de Despliegue y Persistencia
- **Frontend (App Gerente):** Next.js (`frontend/src/app/page.tsx`) desplegado en **Vercel** (conectado directamente al backend mediante `NEXT_PUBLIC_API_URL` para evitar límites de proxy).
- **Backend (Motor Analítico + Agente IA):** FastAPI + DuckDB desplegado en **Railway** (`backend/Dockerfile`).
- **Persistencia (Fuente de Verdad):** **Supabase** con siete tablas, incluidas `site_floors` e `iot_live_state`. El bucket privado conserva Parquet, recibos, planos originales, planos por piso y audios.
- **Segunda App Independiente (Gateway Nube IoT):** `iot-cloud-gateway/` (interfaz ligera en puerto separado) que consulta `GET /api/sites/{site_id}/circuits` y emite intervalos reales de 15 minutos por HTTP (`POST /api/iot/ingest`).

---

## 3. Requisitos Funcionales (RF)

| ID | Requisito | Implementación / Módulo | Estado |
|---|---|---|---|
| **RF-01** | **Auditoría Forense Mercado vs. Desperdicio** | `backend/app/services/analytics.py` + `EnergyReport.tsx` | Activo con recibos propios e histórico cuando está disponible |
| **RF-02** | **Coherencia Matemática & Cero Doble Conteo** | `pipelines/run_medallion.py` (`SUM3 = TG-TR2 + TG-TR1 + TGE-TR1`; cobertura transparente + resto no sub-medido) + `validate_reconciliation.py` | Activo |
| **RF-03** | **Copiloto Agéntico con Tool Calling** | `backend/app/agents/tools.py` + `orchestrator.py` + `LinearAgentDrawer.tsx` (métricas agregadas y etiquetas genéricas) | Activo |
| **RF-04** | **Aprobación Web 1-Clic de Recomendaciones** | `POST /api/actions/toggle` desde `EnergyReport.tsx` y persistencia por `owner_id` y `site_id` | Activo |
| **RF-05** | *(Retirado)* ~~Replay Peak-Guard~~ | Flujo reemplazado por IoT en vivo (`RF-09`) | Retirado |
| **RF-06** | **Briefing Ejecutivo por Voz** | `backend/app/services/voice.py` (`POST /api/voice/briefing`, `GET /api/voice/briefing/stream` + caché en Storage/disco + fallback Web Speech `es-PE`) | Activo |
| **RF-07** | **Simulador por Arquetipos (1–300 locales) & Business Case** | `simulator.py` + `PeakShavingSim.tsx` + `PortfolioView.tsx` + `BusinessCaseModal.tsx` (20% Grande / 50% Estándar / 30% Compacto) | Activo |
| **RF-08** | **Alta Dinámica de Sedes, Planos 2D y Catálogo** | Alta con progreso SSE, recibo y plano PDF/PNG/JPG/WEBP de hasta 5 MB, extracción de texto horizontal y vertical, hasta **8 pisos** y generación única de esquemas con respaldo SVG | Activo |
| **RF-09** | **Motor Medallón Dual (Histórico CSV + Gateway IoT)** | `ingest-history` procesa CSV de hasta 5 MB en DuckDB. El gateway independiente transmite cortes de 15 minutos. El panel actualiza la demanda, los pisos y las alertas automáticamente | Activo |
| **RF-10** | **Autenticación Gerencial, Aislamiento y Clon Limpio** | Registro e inicio de sesión con JWT, aislamiento por `owner_id` y estado vacío sin insumos privados | Activo |

---

## 4. Requisitos No Funcionales, Seguridad y Privacidad (RNF)
- **RNF-01 (Escala de Datos y Nube):** DuckDB procesa el CSV histórico offline (`754.6 MB`) hacia Parquet (`~7 MB`); **nunca** se sube el CSV crudo completo a Supabase (peso total en nube `< 30 MB`). Consultas Gold `< 25 ms`.
- **RNF-02 (Lenguaje 100% Gerencial en UI):** Cero jerga técnica interna en mensajes de progreso (ej. *"Generando planos 2D por cada piso..."*, *"Organizando consumos por área..."*); nunca exponer nombres de modelos de IA ni conteos técnicos crudos de filas/nulos al gerente.
- **RNF-03 (Separación Auditado vs. Proyección):** Toda cifra escalada o estimada sin sub-medición directa exhibe badge `PROYECCIÓN · POR VALIDAR`.
- **RNF-04 (Seguridad de Ingesta y Sesiones):** `MAX_UPLOAD_BYTES = 5 MB` (`413`), validación de firmas/extensiones (`PDF`, `PNG/JPG/WEBP`, `CSV` en `ingest-history`), verificación JWT y propiedad `owner_id` en lecturas, mutaciones y borrado de sedes (`DELETE /api/sites/{site_id}`).
- **RNF-05 (Privacidad de Datos y Repo Público):** El índice de Git permanece libre de archivos privados (`/data/`, `/data_raw/`, `docs/topology_map.json`, planos reales, `.docx` de planificación y claves `.env`). Las llamadas a IA reciben únicamente métricas agregadas sin identificadores corporativos.
- **RNF-06 (Tests Desacoplados para Clon Limpio):** `backend/tests/test_api.py` tiene 27 pruebas aprobadas en Windows y Docker limpio con almacenamiento temporal y el kit sintético. La suite prescinde de `/data/`, `/data_raw/`, `docs/topology_map.json` y credenciales externas.

---

## 5. Contratos de Endpoints FastAPI (`backend/app/main.py`)
- **Salud y Autenticación:** `GET /health`, `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me` *(Bloque 2)*
- **Dashboard, Portafolio y Simulador:** `GET /api/dashboard`, `GET /api/portfolio`, `POST /api/simulate`
- **Agente y Voz:** `POST /api/agent/chat`, `POST /api/agent/chat/stream` (SSE), `POST /api/voice/briefing`, `GET /api/voice/briefing/stream`
- **Sedes, Planos, Ingesta y Aprobaciones:**
  - `POST /api/invoices/upload`
  - `POST /api/sites/onboard`, `POST /api/sites/onboard/stream` (SSE), `DELETE /api/sites/{site_id}`
  - `GET /api/sites/{site_id}/plan`, `GET /api/sites/{site_id}/circuits`, `GET /api/sites/{site_id}/floors/{floor_number}/image`
  - `POST /api/sites/{site_id}/ingest-history`
  - `POST /api/actions/toggle`
  - `POST /api/iot/ingest`, `GET /api/iot/status?site_id=...` y `POST /api/iot/reset?site_id=...` requieren el JWT del propietario.
- **Endpoints Retirados (no mantener en producción):** `GET /api/peak-guard/replay`, `POST /api/invoices/load-september`, `POST /api/invoices/reset-demo`.

---

## 6. Bloques completados

1. **Bloque 1 completado** · Limpieza del frontend, retiro de rutas de demo, API directa y base Docker.
2. **Bloque 2 completado** · JWT, persistencia Supabase o local, privacidad del agente, aprobaciones y estado vacío.
3. **Bloque 3 completado** · Alta con progreso, catálogo, planos por piso e histórico CSV.
4. **Bloque 4 completado** · Gateway independiente, monitoreo gerencial, cortes privados, kit sintético y suite limpia de 27 pruebas.

Los recortes reales se conservan en `output/demo_slices/`, fuera de Git. Para reproducir el recorrido completo con figuras y lecturas ficticias, sigue la [guía para evaluadores](README.md#5-guía-rápida-para-evaluadores).
