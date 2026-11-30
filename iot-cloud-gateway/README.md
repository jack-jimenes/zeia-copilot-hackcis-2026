# Zeia Cloud IoT Gateway

Aplicación estática para enviar las lecturas de una sede al panel de gerencia. Iníciala desde la raíz del repositorio.

```bash
python -m http.server 3001 --directory iot-cloud-gateway
```

1. Abre [el gateway local](http://127.0.0.1:3001) y conserva `http://127.0.0.1:8001` como URL del backend si FastAPI corre localmente.
2. Inicia sesión con tu cuenta de gerente. Elige una sede con equipos identificados en su plano.
3. Selecciona [el CSV IoT del kit público](../samples/iot_en_vivo_ejemplo.csv) para esa sede, o `output/demo_slices/corte_b_iot_vivo.csv` para una sede privada con catálogo compatible.
4. Usa **Iniciar envío automático** para enviar un corte cada tres segundos, o **Enviar siguiente corte** para avanzar manualmente. **Pausar** conserva la posición y **Reiniciar transmisión** limpia el estado en vivo de la sede para repetir el archivo.

El archivo se lee en el navegador. El backend recibe los cortes agrupados en intervalos de 15 minutos. El registro muestra los equipos reconocidos, la demanda y la respuesta de cada envío. El kit público incluye 16 cortes con una demanda alta a las **18:15**, hora de Lima.

Para servirlo en Vercel, configura `iot-cloud-gateway` como directorio raíz y usa la opción de sitio estático sin comando de compilación. En el gateway ingresa la URL HTTPS de Railway y agrega el origen público del gateway a `CORS_ORIGINS` en el backend. [Configuración de la aplicación](../README.md)
