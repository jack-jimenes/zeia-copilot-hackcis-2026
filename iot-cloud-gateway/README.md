# Administración ZEIA

Abre la consola desde la raíz del proyecto con el backend de ZEIA en marcha.

```powershell
python -m http.server 3001 --directory iot-cloud-gateway
```

Entra a `http://127.0.0.1:3001`. La consola usa automáticamente el backend local en `http://127.0.0.1:8001`. La cuenta debe existir y su UUID tiene que figurar en `ADMIN_USER_IDS` en el backend. Puedes consultar el UUID en `GET /api/auth/me` con la sesión gerencial de la cuenta antes de asignarle el rol, o en la tabla `public.users` si usas Supabase. Reinicia FastAPI después de cambiar esa variable y vuelve a iniciar sesión desde Administración. Las cuentas de gerente usan el portal gerencial. Con esta configuración, el alta de cuentas y locales se realiza en administración.

En Vercel, usa `iot-cloud-gateway` como directorio raíz y configura `NEXT_PUBLIC_API_URL` con el origen HTTPS del backend de Railway. La compilación toma esa dirección de la configuración del proyecto. Agrega el origen HTTPS de la consola a `CORS_ORIGINS` en Railway.

## Alta manual y gateway

1. Crea la cuenta del gerente e indica el nombre del cliente. El gerente puede manejar varios locales. Cada local pertenece a un gerente.
2. Crea un local bajo ese gerente con su recibo y su plano. Puedes agregar recibos posteriores desde **Recibos e histórico**.
3. En **Dispositivos IoT**, genera una credencial y copia la URL de ingesta y el ID del local. Al emitir otra credencial se revoca la anterior.
4. El gateway usa `POST /api/gateways/ingest` con `Authorization: Bearer <credencial>` y un JSON con `site_id`, `virtual_timestamp` (inicio del cuarto de hora), `interval_minutes: 15` y `readings`. Cada lectura incluye `circuit_code` (ID emitido por el dispositivo), `active_kw_or_mw` y `unit` (`kW`, `MW` o `W`).
5. Tras el primer envío, pulsa **Actualizar lecturas** y vincula cada dispositivo con su circuito. Los siguientes cortes con lecturas vinculadas aparecerán en el panel del gerente.

Para comprobar un local creado manualmente, genera la credencial en modo **Gateway simulado**. El comando pide la credencial sin mostrarla y envía cortes automáticamente, uno cada tres segundos. Puedes repetir `--device` por cada medidor.

```powershell
python pipelines/send_gateway_demo.py --api http://127.0.0.1:8001 --site UUID_DEL_LOCAL --device iot-luces
```

## Salaverry

Selecciona el gerente y el local de Salaverry. En su ficha, carga el histórico completo y los recibos en **Plano CAD, histórico y recibos**. En **Emulador Gateway IoT**, pulsa **Iniciar reproducción** al comenzar la demo. ZEIA muestra primero el acumulado al 15 de septiembre. Publica un corte de 15 minutos cada tres segundos reales a partir del 16 de septiembre de 2026. El último corte empieza el día 30 a las 23:45, hora de Lima. Al cumplirse los 72 minutos de reproducción, habilita el recibo de septiembre cargado y conserva el último corte.

**Pausar** congela el corte actual, **Reanudar** continúa desde allí y **Avanzar corte** publica un intervalo y deja el emulador en pausa. **Reiniciar al 15 sep** usa el histórico más reciente del local y deja el emulador en pausa al final del día 15. Si subes un CSV durante la reproducción, ese CSV se aplica al emulador al reiniciar.

FastAPI guarda el momento de inicio y el Parquet en el almacenamiento privado de ese local. El servidor calcula la posición de la reproducción a partir del tiempo transcurrido, incluso después de reiniciar el servicio. Durante la preparación se puede procesar el histórico sin iniciar aún el reloj.
