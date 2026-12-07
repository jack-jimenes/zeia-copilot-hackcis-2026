# ZEIA Copilot

**Copiloto de energía para la gerencia de tiendas.** ZEIA Copilot lee el recibo eléctrico, las lecturas cada 15 minutos y el plano de la tienda, y responde en soles qué cambió en el gasto, dónde ocurre y qué conviene revisar primero.

Proyecto del equipo **FisiOps** para HACK[CIS] UNI 2026, track IA y Energía (sponsor ZEIA).

| | Enlace |
|---|---|
| Portal gerencial | https://zeia-copilot-hackcis-2026.vercel.app |
| Administración ZEIA y gateway IoT | https://zeia-copilot-hackcis-2026-iot-cloud.vercel.app |

El caso de validación es una tienda por departamentos en Lima (sede Salaverry). Sus recibos, lecturas y planos son privados y no forman parte de este repositorio. La carpeta [`samples/`](samples) trae un recibo, un plano y un histórico sintéticos para probar el sistema desde cero.

---

## Qué hace

- **Gasto y oportunidades.** Desglosa el recibo por concepto y explica el cambio frente al mes anterior: cuánto se debe al precio de la energía y cuánto al consumo de la tienda. Mientras el recibo del mes no llega, compara lo medido con los mismos días de la semana del mes anterior y valoriza la diferencia con la última tarifa conocida.
- **Proyección del mes.** Estima el cierre del mes en curso con un rango, a partir de las lecturas acumuladas.
- **Consumo fuera de lo habitual.** Detecta consumo nocturno con la tienda cerrada, picos en hora punta y circuitos que se alejan de su patrón, y los ubica en el piso y el tablero que los alimenta.
- **Qué revisar primero.** Ordena las medidas por ahorro estimado. La gerencia las aprueba desde la web y queda el registro.
- **Infraestructura.** Convierte el diagrama unifilar en DWG o DXF en una red eléctrica navegable y en planos por piso, sin preparar archivos a mano.
- **Preguntar a ZEIA.** Un agente responde por texto o voz con las cifras del tablero y cita de dónde sale cada una.
- **Portafolio.** Proyecta el ahorro de 1 a 300 locales según el tamaño de cada tienda.

## Cómo calcula

- **Datos en capas (arquitectura Medallion).** Bronze guarda las lecturas y los recibos tal como llegan. Silver las normaliza en intervalos de 15 minutos con DuckDB y Parquet. Gold reúne los totales por mes, circuito y franja horaria que usa el portal.
- **Ahorro medible.** Cada medida compara el consumo contra una línea base del propio equipo, en la línea del protocolo IPMVP de medición y verificación, y lo valoriza con las reglas de la tarifa: hora punta, demanda coincidente y energía reactiva.
- **Cifras trazables.** Los cálculos son determinísticos y salen del recibo o de las lecturas. Lo que no tiene medición propia se muestra como estimado.
- **Modelo de lenguaje.** El agente y los textos gerenciales usan Gemini Flash-Lite (`gemini-3.5-flash-lite` por defecto). El modelo solo redacta a partir de métricas agregadas. Sin clave de API, el sistema usa textos locales.

## Arquitectura y despliegue

```text
Administración ZEIA (iot-cloud-gateway/)  ── Vercel
  Altas de gerentes y locales, recibos, telemetría.
  Simula el gateway IoT: publica lecturas de 15 minutos.
        │  HTTPS + JWT
        ▼
API FastAPI + DuckDB (backend/)  ── Railway (Docker)
  Análisis, proyección, anomalías, lectura de recibos y planos, agente.
        │
        ├──► Supabase: PostgreSQL (cuentas, sedes, estado) y Storage privado (Parquet, recibos, planos)
        ▲
        │  HTTPS + JWT
Portal gerencial Next.js (frontend/)  ── Vercel
```

Para simular el gateway del edificio se construyó una aplicación aparte, **Administración ZEIA**. Desde ella se dan de alta gerentes y locales, se cargan los recibos y se publican las lecturas cada 15 minutos. En la demo reproduce septiembre de 2026 a partir del histórico real, intervalo por intervalo, como lo haría un medidor conectado.

## Estructura

| Carpeta | Contenido |
|---|---|
| `backend/` | API FastAPI, servicios de análisis, agente y pruebas |
| `frontend/` | Portal gerencial en Next.js |
| `iot-cloud-gateway/` | Consola de administración y simulador del gateway ([guía](iot-cloud-gateway/README.md)) |
| `pipelines/` | Procesamiento Medallion, lector de recibos y preparación del histórico |
| `samples/` | Recibo, plano e histórico sintéticos |
| `docs/` | Decisiones de arquitectura y contrato de medición |
| `SPECS.md` | Especificación, requisitos y contratos de la API |

## Ejecución local

Requisitos: Python 3.11, Node.js 20 o superior. Para leer recibos escaneados hace falta Tesseract con el idioma `spa`. Para planos DWG hace falta `dwg2dxf` (LibreDWG) u ODA File Converter en el `PATH`; la imagen Docker ya los incluye.

### 1. Variables de entorno

```bash
cp .env.example .env
```

Todas las variables son opcionales en desarrollo. Sin Supabase, los datos se guardan en `.zeia-storage/`. Sin `GEMINI_API_KEY`, el agente responde con textos locales. En producción son obligatorias `APP_ENV=production`, `JWT_SECRET` (al menos 32 bytes), `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` y `CORS_ORIGINS`. Las claves solo se configuran en el servidor.

### 2. Backend

```bash
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements.txt      # en Linux o macOS: .venv/bin/pip
.venv/Scripts/uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8001
```

### 3. Portal gerencial

```bash
cd frontend
npm install
npm run dev        # http://localhost:3000
```

En local, el portal envía las llamadas a `http://127.0.0.1:8001` mediante un proxy de Next.js.

### 4. Administración ZEIA

```bash
python -m http.server 3001 --bind 127.0.0.1 --directory iot-cloud-gateway
```

La cuenta de administración debe figurar en `ADMIN_USER_IDS`. La [guía de la consola](iot-cloud-gateway/README.md) explica el alta de locales, la carga de recibos y la publicación de lecturas.

### 5. Prueba rápida con datos sintéticos

1. En Administración, crea un gerente y asígnale un local con el [recibo](samples/recibo_ejemplo.pdf) y el [plano de tres pisos](samples/plano_tienda_3pisos.pdf).
2. En **Operación de Sedes**, abre el local y pulsa **Vincular flujo de telemetría (Dataset base)**.
3. Entra al portal gerencial con la cuenta del gerente y revisa **Gasto y oportunidades**, **Infraestructura** y **Preguntar a ZEIA**.

## Pruebas

```bash
.venv/Scripts/python -m pytest backend/tests -q
```

Son 114 pruebas con almacenamiento temporal y datos sintéticos. No necesitan los datos privados ni credenciales externas.

## Despliegue

| Servicio | Plataforma | Configuración |
|---|---|---|
| API | Railway | `backend/Dockerfile`. Variables de producción de `.env.example`. |
| Base de datos y archivos | Supabase | Ejecuta [`backend/sql/supabase_schema.sql`](backend/sql/supabase_schema.sql) en el editor SQL. Crea las tablas y el bucket privado `zeia-assets`. |
| Portal gerencial | Vercel | Directorio raíz `frontend`. `NEXT_PUBLIC_API_URL` con la URL de Railway. |
| Administración ZEIA | Vercel | Directorio raíz `iot-cloud-gateway`. `NEXT_PUBLIC_API_URL` con la URL de Railway. |

Agrega los orígenes de ambos proyectos de Vercel a `CORS_ORIGINS` en Railway.

## Privacidad y seguridad

- Los recibos, lecturas, planos y entregables del cliente están excluidos del repositorio con `.gitignore`.
- Las contraseñas se guardan con hash y las sesiones usan JWT firmados en el servidor.
- Cada gerente solo ve sus propias sedes. El agente recibe métricas agregadas, sin nombres de cliente ni números de suministro.
- Las cuentas de administración no tienen credenciales en el código; el acceso se concede con `ADMIN_USER_IDS`.

## Equipo FisiOps

- **Jack**: datos, integración de recibos y agente.
- **Elizabeth**: experiencia gerencial, Infraestructura y despliegue.
- **Juan Pablo**: topología eléctrica y reglas del agente.
- **Matías**: análisis de negocio y presentación.

Licencia [MIT](LICENSE).
