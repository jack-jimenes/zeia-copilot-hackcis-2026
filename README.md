# FisiOps · Zeia Copilot

Panel ejecutivo para entender la factura eléctrica, localizar oportunidades por área y evaluar escenarios de ahorro de 1 a 300 sedes. El código utiliza Next.js, FastAPI y DuckDB.

[Demo pública con datos sintéticos](https://zeia-energia-demo.vercel.app). La demo estática también se puede ejecutar en local desde `frontend/public/demo/index.html` mediante un servidor HTTP sencillo.

## Getting started

1. Solicita al responsable del equipo acceso al **paquete privado**. Prepáralo fuera del repositorio o colócalo en las rutas locales ignoradas:

   | Ruta dentro del paquete | Contenido |
   | --- | --- |
   | `data/bronze/` | Índice de recibos y estado inicial de la demo |
   | `data/silver/` y `data/gold/` | Parquet generados e `invoices_active.json` |
   | `docs/topology_map.json` | Mapa de circuitos |
   | `data_raw/unifilar_salaverry.png` | Plano opcional para la vista autenticada |
   | `data_raw/recibos/` | Recibos originales para regenerar datos o cargar el ejemplo local |

   Usa `PRIVATE_DATA_ROOT` en el `.env` de la raíz si el paquete está fuera del repositorio. Guarda el DWG, los zooms, el plan de trabajo, las visualizaciones y los audios con los entregables privados del equipo. Para regenerar con `pipelines/run_medallion.py`, coloca los insumos en la raíz del proyecto como espera el pipeline, incluido el CSV privado. Este paso escribe los derivados y restablece el archivo de facturas activas.

2. En PowerShell, desde la raíz:

   ```powershell
   Copy-Item .env.example .env
   python -m venv .venv
   .\.venv\Scripts\python -m pip install -r backend/requirements.txt
   .\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8001
   ```

   Si ya tienes un `.env`, conserva ese archivo y añade solo las variables que te falten.

3. En otra terminal:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

   Abre [localhost:3000](http://localhost:3000). Para compilar producción, ejecuta `npm run build`. La compilación usa Webpack con el cargador de Tailwind incluido en el proyecto.

Los PDF e imágenes requieren un total máximo de 4 MiB por operación. Gemini es opcional para el agente. Cuando está configurado, las imágenes de recibos y los PDF que no se pueden leer localmente pueden enviarse a Gemini para extraer sus campos. Sol AI recibe el texto del resumen si se solicita voz con la integración activa. Habilita esas credenciales solo con autorización para procesar los datos mediante esos proveedores.

## Despliegue privado

1. Publica FastAPI en un host HTTPS con almacenamiento persistente. Crea la imagen desde la raíz con `docker build -f backend/Dockerfile -t zeia-backend .`. Monta el paquete privado en `/private`. Usa una sola instancia y un solo worker mientras el estado se guarde en archivos. Haz copias de seguridad del volumen.
2. Añade `BACKEND_API_TOKEN` al backend con un valor aleatorio de al menos 32 caracteres. La imagen usa `APP_ENV=production`, que deshabilita reset, carga de muestra y documentación interactiva. Mantén las claves de Gemini y Sol AI en el servidor.
3. En Vercel, selecciona el preset Next.js y el directorio raíz `frontend`. Configura `BACKEND_INTERNAL_URL` con la URL HTTPS de FastAPI, copia `BACKEND_API_TOKEN` y añade `DASHBOARD_PASSWORD` con un valor aleatorio de al menos 16 caracteres. El usuario del piloto es `zeia`. Crea primero un Preview con datos autorizados.
4. Antes de abrir el acceso, comprueba el inicio de sesión, el rechazo de solicitudes sin credenciales, los planes, la navegación por mes, el simulador, y el chat y audio si están habilitados. El acceso compartido sirve para un piloto de un solo equipo. Para varios clientes, implementa cuentas, roles y aislamiento de datos por organización.

[Variables de entorno en Vercel](https://vercel.com/docs/environment-variables) · [Límites de funciones](https://vercel.com/docs/functions/limitations)

## Datos y cálculos

Salaverry utiliza lecturas y recibos del paquete privado. Las sedes incorporadas muestran el período extraído del recibo y estimaciones basadas en el modelo de referencia. El simulador aplica escenarios de ahorro y sus resultados dependen de los controles activos.

Antes de actualizar una copia antigua del repositorio, guarda el paquete privado fuera de la carpeta de Git. La actualización que retira los archivos rastreados puede borrar esas rutas al cambiar de commit. Para revisar la extracción y los derivados en tu equipo, ejecuta `python -m pipelines.audit_sources` desde la raíz con los datos privados disponibles. El script genera los derivados de comparación en una carpeta temporal.

Los archivos de una versión anterior pueden seguir accesibles en el historial público. Coordina con los administradores del repositorio la limpieza del historial y la revisión de ramas, etiquetas y forks.

[Especificación](SPECS.md) · [Licencia MIT](LICENSE)
