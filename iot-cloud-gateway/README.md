# Administración ZEIA

Abre la consola desde la raíz del proyecto con el backend de ZEIA en marcha.

```powershell
python -m http.server 3001 --directory iot-cloud-gateway
```

Entra a `http://127.0.0.1:3001`. La consola usa automáticamente el backend local en `http://127.0.0.1:8001`. La cuenta debe existir y su UUID tiene que figurar en `ADMIN_USER_IDS` en el backend. Puedes consultar el UUID en `GET /api/auth/me` con la sesión gerencial de la cuenta antes de asignarle el rol, o en la tabla `public.users` si usas Supabase. Reinicia FastAPI después de cambiar esa variable y vuelve a iniciar sesión desde Administración. Las cuentas de gerente usan el portal gerencial. Con esta configuración, el alta de cuentas y locales se realiza en administración.

En Vercel, usa `iot-cloud-gateway` como directorio raíz y configura `NEXT_PUBLIC_API_URL` con el origen HTTPS del backend de Railway. La compilación toma esa dirección de la configuración del proyecto. Agrega el origen HTTPS de la consola a `CORS_ORIGINS` en Railway.

## Operación de Sedes y Altas y Permisos

En **Operación de Sedes**, elige empresa, gerente y local. La ficha muestra su horario, plano, recibos e histórico, además del estado y la última lectura del gateway. En **Altas y Permisos**, crea gerentes y locales manualmente, revisa sus asignaciones y genera credenciales para el local seleccionado.

El gateway físico usa `POST /api/gateways/ingest` con `Authorization: Bearer <credencial>`. El JSON incluye `site_id`, `virtual_timestamp` (inicio del cuarto de hora), `interval_minutes: 15` y `readings`. Cada lectura lleva `circuit_code` (ID del dispositivo), `active_kw_or_mw` y `unit` (`kW`, `MW` o `W`). Tras el primer envío, pulsa **Actualizar lecturas** y vincula cada dispositivo a su circuito. Una nueva credencial revoca la anterior.

## Publicación automática desde el servidor

En el backend, configura `IOT_HISTORICAL_SITE_IDS` con los UUID de las sedes autorizadas, separados por comas. Cada sede debe tener un histórico que incluya cortes del 16 al 30 de septiembre de 2026. El backend recorre estos cortes continuamente. Publica el último cuarto de hora completado en cada límite :00, :15, :30 y :45, con una marca de tiempo de operación actual. Si faltan lecturas para un corte, espera al siguiente sin generar lecturas artificiales. El estado persistido evita publicar dos veces el mismo corte al reiniciar el servidor.

El gateway físico tiene prioridad y se configura desde **Altas y Permisos**. Las sedes sin un gateway conectado o sin histórico autorizado aparecen como **Sin conexión**.
