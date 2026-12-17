# Visor web (`web/`)

Versión en navegador de `python/viewer.py` + `python/viewer_pie.py`, sin dependencias.

## Uso
Servir desde la **raíz del repo** (los módulos JS y `fetch` no funcionan con `file://`):
```
python -m http.server 8000
```
y abrir `http://localhost:8000/web/` en **Chrome o Edge**.

Fuentes de datos (barra superior):
- **Simulador**: 5 sensores con una pisada sintética; sirve sin hardware.
- **USB**: ESP32 por cable con el firmware actual (`firmware/StrideSensor` o `StrideSensorC3`), vía Web Serial a 921600 baud. Pide elegir el puerto. Solo Chrome/Edge y desde `localhost` (o HTTPS). Cierra antes el visor Python: el puerto no se puede compartir.
- **WiFi**: WebSocket en `ws://<host>/ws` (por defecto `192.168.4.1`). **El firmware actual no lo implementa**; queda preparado para una versión con WiFi.

## Archivos
- `protocol.js`: parseo de las líneas `S`/`C`/`D`/`#` y conversión a mT (mismo protocolo que el README principal).
- `simulator.js`: falsa ESP32 con el mismo protocolo y comandos.
- `pie.js`: mapa de carga del pie (port de `viewer_pie.py`). Usa `web/pie_config.json` si existe; si no, `../python/pie_config.json`; si no, una calibración de demostración.
- `app.js`, `index.html`: interfaz (tarjetas por sensor, Bx/By/Bz de los últimos 10 s, configuración, consola de comandos).
- `test.mjs`, `test-sim.mjs`: pruebas rápidas con Node (`node web/test.mjs`).
