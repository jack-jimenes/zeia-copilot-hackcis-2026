# FisiOps · Zeia Copilot — Centro de Mando Ejecutivo IA & Energía

> **HACK[CIS] UNI 2026 · Track IA & Energía (Sponsor: Zeia)**  
> **Caso de Validación:** *Cliente de prueba S.A. — Sede Salaverry* (Kallpa Generación, 686 kW contratados).
> *Nota de privacidad: los insumos privados reales (CSV de 754.6 MB, 6 recibos PDF, `.dwg`/planos originales y datos procesados en `/data/`) están excluidos del repositorio público mediante `.gitignore`.*

Un Gerente General o de Operaciones **no necesita interpretar armónicos ni jerga eléctrica**: necesita saber en 5 segundos **(1)** cuánto de su factura subió por tarifa externa vs. gasto evitable en tienda, **(2)** qué piso o área operativa está quemando dinero, **(3)** aprobar recomendaciones 100% desde la web (o activar nuevas sedes desde su recibo + plano + histórico ligero), y **(4)** proyectar el ahorro en **1 a 300 locales** segmentado por arquetipos de tienda.

---

## Hallazgos Reales Descubiertos (Abr–Set 2026)

1. **Efecto Mercado vs. Efecto Desperdicio:** Entre mayo y setiembre el consumo de la sede bajó **-11.7%** (de `238.4 MWh` a `210.4 MWh` en medidor), pero la factura en dólares subió **+154%** (`US$ 15,419.85` → `US$ 39,209.65`) debido al alza del precio efectivo de energía en Hora Punta (`US$ 38.59` → `US$ 168.07/MWh`), llevando setiembre a **~S/ 204,391** (TC `3.75`).
2. **Consumo Fantasma "Puertas Cerradas" (`00:00–06:59`):** Alumbrado `TG-TR1` (liderado por Piso 2 `TD-A2` y repunte en Piso 1 `TD-A1`) más carga base `TGE-TR1` mantienen consumo continuo de madrugada, con incidencias puntuales como el `19/05` y `20/06` (hasta `124.8 kW`).
3. **Picos 15-min en Hora Punta (`18:00–23:00`):** Arranque simultáneo de `Chiller 1` + `Chiller 2` (`03/07` y `25/07`), elevando la demanda coincidente a `601 kW` en julio (cada kW adicional cuesta **>S/ 75/mes** inc. IGV).
4. **Multas Crónicas por Reactiva Inductiva (`S/ 6,540.36 + IGV` en 6 meses):** Atribuibles a `TG-TR2` (`TF-VM` con factor de potencia `0.14` operando 24/7, `Chiller 1/2`, `UMAS 1/2`) y `TD-FE` (`PF 0.45`).
5. **Reconciliación Honesta (`83.8%` / `16.2%`):** Los 3 alimentadores principales (`SUM3 = TG-TR2 + TG-TR1 + TGE-TR1`) cubren `82.4%–84.8%` del medidor principal Kallpa; el `~16.2%` restante se reporta explícitamente como *Sin medición propia / Cargas auxiliares*.

---

## Arquitectura Objetivo (Vercel + Railway + Supabase + Gateway IoT)

```text
Fuentes del Gerente (privadas por cuenta `owner_id`, nunca en Git público)
  ├── Recibo PDF/Imagen + Plano PDF/PNG (≤ 5 MB)
  ├── Corte A: CSV histórico ligero (< 5 MB) ──► POST /api/sites/{id}/ingest-history (Medallón en vivo)
  └── Corte B: Gateway Nube IoT (app separada `iot-cloud-gateway/`) ──► POST /api/iot/ingest (15-min en vivo)
         │
         ▼
Railway · FastAPI + DuckDB (`backend/`)
  ├── Auth JWT + Aislamiento por usuario (`owner_id`) + Arranque limpio `empty_state`
  ├── Extracción dinámica de pisos/circuitos (máx. 8 pisos) + planos 2D cacheados en Storage
  ├── Agente Ejecutivo Tool Calling sobre DuckDB (métricas agregadas anonimizadas + SSE)
  ├── Aprobación Web 1-Clic (`POST /api/actions/toggle`) + Simulador 1–300 por arquetipos
  └── Briefing Ejecutivo por Voz (Sol AI + caché + fallback Web Speech `es-PE`)
         │
         ├──► Supabase (`PostgreSQL` + `Storage < 30 MB`: usuarios, sedes, catálogo, recibos, parquet y planos 2D)
         └──► Vercel · Next.js App Gerente (`frontend/`: `EnergyReport`, `BuildingExplorer`, `PortfolioView`, `PeakShavingSim`, `LinearAgentDrawer`)
```

Especificación completa SDD, contratos de API y plan de implementación en 4 bloques en [`SPECS.md`](SPECS.md).

**Bloques completados** · 1 Base de despliegue · 2 Autenticación y persistencia · 3 Planos e histórico · 4 Gateway IoT, kit público y verificación.

---

## Cómo Ejecutar Localmente (y Probar en Clon Limpio)

### 1. Variables de entorno
```bash
cp .env.example .env
# Configurar según corresponda:
# - GEMINI_API_KEY / SOL_API_KEY (opcional; opera con fallback determinístico y Web Speech)
# - SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY activan Supabase cuando ambas están definidas.
# - JWT_SECRET debe tener al menos 32 bytes y es obligatorio en producción.
# - NEXT_PUBLIC_API_URL (en local vacío usa rewrite hacia 127.0.0.1:8001; en Vercel apunta a Railway)
```

El modo local guarda las cuentas, sedes y archivos en `STORAGE_DIR` (por defecto, `.zeia-storage/`). Si falta `JWT_SECRET` en desarrollo, la sesión caduca al reiniciar el proceso.

En Supabase, aplica [el esquema](backend/sql/supabase_schema.sql) desde el editor SQL. Crea las tablas y el bucket privado `zeia-assets`. Configura las variables de Supabase, `APP_ENV=production`, `JWT_SECRET` y `CORS_ORIGINS` en el backend de Railway. Incluye en `CORS_ORIGINS` los orígenes de la app gerencial y del gateway. Las claves de Supabase y JWT son exclusivas del servidor.

La imagen Docker incluye Tesseract con idioma español para leer recibos escaneados. Si ejecutas FastAPI directamente en tu equipo, instala Tesseract con el idioma `spa` para procesar imágenes o PDFs escaneados.

Para incorporar una sede, adjunta su recibo y, opcionalmente, un plano. El límite es 25 MB para DWG o DXF y 5 MB para el recibo, PDF o imagen. El importador conserva el original y un archivo privado con los textos, atributos, capas, posiciones y rotaciones, incluidos los bloques sin insertar. Usa DBSCAN para agrupar rótulos y combina el trazado, las columnas de circuitos y los cuadros de alimentadores. `CAD_CLUSTER_EPS` y `CAD_COLUMN_TOLERANCE` permiten ajustar las tolerancias en unidades del dibujo. Docker incluye LibreDWG. En local se acepta `dwg2dxf` u `ODAFileConverter` en el `PATH`. El DXF se lee directamente.

Para los planos PDF, PNG, JPG o WEBP, Infraestructura muestra los pisos detectados y sus esquemas. Con `GEMINI_API_KEY` se generan imágenes a partir de zonas genéricas. El servidor guarda los esquemas locales cuando el servicio de imágenes no está disponible.

En **Por piso**, selecciona una línea para resaltar los ambientes vinculados y consultar el impacto de un corte según el plano. En **Por revisar**, puedes guardar el piso o el tablero de un rótulo ambiguo. La asignación registra su ubicación. Para habilitar esta escritura en Supabase, aplica el [esquema actualizado](backend/sql/supabase_schema.sql). Las sedes CAD existentes se reprocesan al abrir Infraestructura.

El gasto estimado usa el consumo vinculado del período y el costo promedio por kWh de su recibo (importe total dividido entre la energía facturada). Con `GEMINI_API_KEY`, la redacción gerencial usa un JSON validado y recibe únicamente conteos por tipo de isla y categoría. El análisis funciona con redacción local si el modelo no está disponible.

Desde **Herramientas → Cargar histórico**, selecciona un CSV de hasta 5 MB con fecha, equipo o medidor y potencia activa. Se aceptan columnas separadas de fecha y hora, potencia reactiva opcional y el formato original del reto. Se conservan las lecturas procesadas de 15 minutos en Storage. Los pisos con lecturas para el período seleccionado se identifican como **AUDITADO · HISTÓRICO**.

### 2. Backend (FastAPI + DuckDB)
```bash
python -m venv .venv
# Windows:
.\.venv\Scripts\pip install -r backend\requirements.txt

# Opcional (solo en entorno local con data_raw/ privado para regenerar Silver/Gold offline):
.\.venv\Scripts\python pipelines\run_medallion.py
.\.venv\Scripts\python pipelines\validate_reconciliation.py

# Levantar API:
.\.venv\Scripts\uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8001
```

### 3. Frontend (Next.js App Gerente)
```bash
cd frontend
npm install
npm run dev
# Abrir http://localhost:3000
```

### 4. Gateway Nube IoT (Bloque 4)
Desde la raíz del repositorio, inicia el gateway en un puerto independiente.

```bash
python -m http.server 3001 --directory iot-cloud-gateway
```

En [el gateway local](http://127.0.0.1:3001), inicia sesión con la misma cuenta de gerente y elige la sede. El panel gerencial consulta el estado cada tres segundos mientras la pestaña está visible. Una lectura permanece en vivo hasta 30 segundos después de llegar. [Documentación del gateway](iot-cloud-gateway/README.md)

### 5. Guía rápida para evaluadores

1. Inicia el backend, el frontend y el gateway. Abre [la aplicación gerencial](http://localhost:3000) y crea una cuenta.
2. Elige **Incorporar mi primera sede** y adjunta el [recibo ficticio](samples/recibo_ejemplo.pdf) y el [plano sintético de tres pisos](samples/plano_tienda_3pisos.pdf). Abre **Infraestructura** para ver los pisos.
3. Elige **Herramientas → Cargar histórico** y sube el [CSV histórico sintético](samples/historico_ejemplo.csv). Los pisos con lecturas del período mostrarán **AUDITADO · HISTÓRICO**.
4. Elige la misma sede en el gateway, carga el [CSV IoT sintético](samples/iot_en_vivo_ejemplo.csv) e inicia el envío. El panel muestra **Monitoreo en vivo · Corte HH:MM**. Puedes avanzar por corte hasta **18:15**, hora de Lima, para ver la alerta de demanda.

El kit contiene dos días de histórico y cuatro horas de lecturas sucesivas. Todo el contenido de `samples/` es sintético.

### Cortes privados para la demostración

```bash
python pipelines/extract_demo_slices.py
```

El script lee el CSV de `data_raw/` y escribe los dos cortes en `output/demo_slices/`, una carpeta ignorada por Git. El Corte A se carga en el panel y el Corte B se selecciona en el gateway de la sede privada.

### 6. Tests

La suite tiene **27 pruebas** con almacenamiento temporal y datos sintéticos. Se verificó en una copia local limpia y en el contenedor, sin `data/`, `data_raw/` ni `docs/topology_map.json`.

```bash
python -m pytest backend/tests/test_api.py -v
docker build --file backend/Dockerfile --tag zeia-backend:local .
docker run --rm --entrypoint python zeia-backend:local -m pytest backend/tests/test_api.py -v
```

---

## Equipo FisiOps & Ramas de Trabajo
- **`feat/etl-duckdb` — Jack:** Pipeline Medallón DuckDB/Parquet, parser Kallpa y reconciliación.
- **`feat/frontend-ui` — Eli:** Frontend Next.js (`EnergyReport`, `BuildingExplorer`, alta dinámica, simulador 1–300 y despliegue Vercel).
- **`feat/multiagent-ai` — Jack / Eli:** Agente Ejecutivo Tool Calling, Auth/Supabase, Gateway IoT y Voz Sol AI.
- **`docs/topology-business-deliverables` — Juan Pablo y Matías:** Diccionario del plano `.dwg`, deck PDF (≤7 láminas) y Video Demo (≤60 s).

Licencia: **MIT** ([LICENSE](LICENSE)).
