# Administración ZEIA

Abre la consola desde la raíz del proyecto con el backend de ZEIA en marcha.

```powershell
python -m http.server 3001 --bind 127.0.0.1 --directory iot-cloud-gateway
```

Entra a `http://127.0.0.1:3001`. La consola usa automáticamente el backend local en `http://127.0.0.1:8001`. La cuenta debe existir y su UUID tiene que figurar en `ADMIN_USER_IDS` en el backend. Puedes consultar el UUID en `GET /api/auth/me` con la sesión gerencial de la cuenta antes de asignarle el rol, o en la tabla `public.users` si usas Supabase. Reinicia FastAPI después de cambiar esa variable y vuelve a iniciar sesión desde Administración. Las cuentas de gerente usan el portal gerencial. Con esta configuración, el alta de cuentas y locales se realiza en administración.

Para habilitar **Probar cuenta de administrador** en el formulario local, guarda un archivo `demo-admin.local.js` junto a `app.js` que exporte `demoAdmin` con los campos `email` y `password` de tu cuenta de prueba. Git y la compilación de Vercel excluyen este archivo.

En Vercel, usa `iot-cloud-gateway` como directorio raíz y configura `NEXT_PUBLIC_API_URL` con el origen HTTPS del backend de Railway. La compilación toma esa dirección de la configuración del proyecto. Agrega el origen HTTPS de la consola a `CORS_ORIGINS` en Railway.

## Operación de Sedes y Altas y Permisos

En **Altas y Permisos**, la tabla reúne las empresas, los gerentes y sus locales. Usa **+ Nuevo Gerente / Empresa** para dar de alta una cuenta y **+ Asignar Local** o **+ Sede** para crear un local para ese gerente. Puedes abrir la ficha de cada local haciendo clic en su nombre. **Editar acceso** permite cambiar los datos del gerente o suspender su acceso a todos sus locales.

En **Operación de Sedes**, elige la empresa y el local. El gerente responsable aparece automáticamente según la empresa, también al asignar un local. La ficha muestra el horario, el plano, los recibos, el histórico y la última lectura. Salaverry queda vinculada automáticamente. En otro local, pulsa **Vincular flujo de telemetría (Dataset base)**. El consumo estimado usa el 60 %, 80 % o 120 % del perfil base para los tamaños compacto, mediano o grande. El costo por hora usa la tarifa efectiva del último recibo del local o S/ 0.55 por kWh si falta esa información.

## Recibos Kallpa

En **Control mensual de recibos eléctricos**, selecciona uno o varios PDF. El sistema devuelve el resultado de cada archivo y usa el punto de suministro registrado para asignarlo a una sede de la gerencia. Para registrar un suministro nuevo, selecciona la sede y confirma la asignación en el formulario. Una coincidencia ambigua queda pendiente de revisión y un recibo existente para la sede y el mes conserva su importe.

## Reproducción de septiembre

Para la demo, el histórico de Salaverry se precarga con `pipelines/seed_local_demo.py --history <archivo.csv>` antes de abrir el portal. En la ficha de la sede puedes iniciar, pausar, reanudar y avanzar cortes del 1 al 30 de septiembre. **Exposición** publica un cuarto de hora cada tres segundos. **Avance rápido** permite recorrer tramos largos. El panel y el agente usan el mismo reloj y el recibo de septiembre queda pendiente.

## Publicación automática desde el servidor

En Supabase, aplica los campos requeridos de `backend/sql/supabase_schema.sql` antes de desplegar. Registra Salaverry y adjunta su plano. Si hay varias sedes con «Salaverry» en el nombre, configura `IOT_BASE_SITE_ID` con el UUID de la sede autorizada.

Prepara los datos una vez desde un entorno privado con acceso al mismo almacenamiento que FastAPI. El CSV de origen se lee localmente y el Parquet procesado se guarda en el almacenamiento privado. La ficha de la sede muestra los meses disponibles.

```powershell
python pipelines/prepare_telemetry_base.py "ruta/al/histórico.csv" --salaverry-site UUID_DE_SALAVERRY
```

El gerente de Salaverry comienza con el histórico hasta el 15 de septiembre de 2026. El servidor publica cortes a los minutos :00, :15, :30 y :45, empezando con el del 16 a las 00:00. El recibo de septiembre aparece en el informe al llegar al cierre si está guardado. Después, el flujo sigue en bucle y el acumulado de septiembre queda cerrado. Las otras sedes vinculadas reciben estimaciones escaladas del flujo.

En local, puedes ejecutar el comando sin `--salaverry-site` para preparar el flujo de referencia antes de registrar Salaverry. El histórico gerencial de Salaverry se prepara al identificar su sede con la opción.
