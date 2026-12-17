# StrideSensor — MLX90393 + ESP32

## Archivos
- `firmware/StrideSensor/StrideSensor.ino`: detecta de 1 a 4 MLX90393 en los dos buses I2C, los configura, mide y envía los valores **crudos** con sus status bytes.
- `firmware/StrideSensorC3/StrideSensorC3.ino`: misma función y mismo protocolo para **ESP32-C3 Super Mini**, de 1 a 5 sensores en dos buses I2C por software (ver abajo).
- `python/viewer.py`: gráficas en tiempo real, cambio de configuración, estado por sensor y registro de mensajes del ESP32.
- `python/viewer_pie.py`: mapa de calor de la carga en el pie (ver abajo).
- `python/viewer_grid.py`: grilla 2x3 con el pie (mapa 2D o plantilla 3D) y una tarjeta por sensor con Bx/By/Bz y la distancia (ver abajo).
- `python/insole3d.py`: plantilla 3D en OpenGL que usa `viewer_grid.py` (`python python/insole3d.py` la muestra sola con una pisada simulada).
- `web/`: el mismo visor (señales + carga en el pie) en el navegador, con simulador y conexión USB por Web Serial (ver `web/README.md`).
- `banco_calibracion/`: banco de calibración con motor paso a paso (independiente, ver su README).

## Conexión
Todos los sensores: VDD y CS a 3V3, GND común.

| Bus | SDA | SCL |
|---|---|---|
| `Wire` (bus0) | GPIO21 | GPIO22 |
| `Wire1` (bus1) | GPIO23 | GPIO4 |

- Se buscan sensores en 0x0C–0x1B en ambos buses (máx. 4). Dos sensores en el mismo bus necesitan direcciones distintas (A0/A1).
- Pull-ups de 4.7 kΩ en SDA/SCL de cada bus si el breakout no los trae.

### ESP32-C3 Super Mini (`StrideSensorC3`)
La C3 tiene un solo controlador I2C, así que los dos buses se manejan por software (bit-banging).

| Bus | SDA | SCL | Sensores previstos |
|---|---|---|---|
| bus0 | GPIO4 | GPIO3 | 3: hallux 0x0C, metatarso izq 0x0D, metatarso der 0x0E |
| bus1 | GPIO6 | GPIO7 | 2: talón 0x0C, mediopié 0x0F |

- Máx. 5 sensores en total; en cada bus, direcciones distintas (A0/A1).
- Pull-ups externos de 2.2–4.7 kΩ obligatorios (los internos de ~45 kΩ no bastan).
- Arduino IDE: placa *ESP32C3 Dev Module*, **USB CDC On Boot: Enabled** (si no, no compila: la Super Mini no tiene conversor USB-UART).
- `arduino-cli compile --fqbn esp32:esp32:esp32c3:CDCOnBoot=cdc firmware/StrideSensorC3`
- PlatformIO: `pio run -d firmware/StrideSensorC3 -t upload` (config en `firmware/StrideSensorC3/platformio.ini`).

## Uso
1. Cargar `firmware/StrideSensor/StrideSensor.ino` con Arduino IDE (placa ESP32).
2. `pip install -r python/requirements.txt`
3. `python python/viewer.py` (o `--port COM5`)

## Visor
- Bx, By, Bz en mT de todos los sensores; líneas discontinuas = rango de la config actual.
- Tabla por sensor: Bz, |B| y estado:
  - `OK`
  - `SAT`: algún eje al ≥98 % del rango de salida → subir rango (bajar GAIN o subir RES).
  - `ERR SM …` / `ERR RM …`: el sensor rechazó la medida o no respondió, con el status byte decodificado.
- Configuración GAIN / RES / OSR / DIG_FILT con vista previa de sensibilidad, rango y tiempo de conversión.
- **Mensajes del ESP32**: todo lo que envía el firmware, más los errores de lectura (máx. 1 línea/s por sensor, con los datos crudos). Botón **Copiar** para pegarlo al depurar.
- Campo de comando para enviar comandos a mano.

El sensor empieza a saturarse magnéticamente a ~50 mT (BSAT); por encima no confiar en la lectura aunque no marque `SAT`.

## Protocolo serial (921600 baud)
ESP32 → PC
```
S,<n>,<bus>:<addr>,...                      sensores encontrados (addr en hex)
C,<gain>,<res>,<osr>,<filt>,<tconv_us>
D,<t_us>,<sm>,<rm>,<T>,<X>,<Y>,<Z>,...      6 campos por sensor
#<texto>
```
- `sm`, `rm`: status byte de los comandos SM y RM (`-1` = sin respuesta I2C). Bit 0x10 = ERROR.
- `T X Y Z`: palabras crudas de 16 bits. Conversión (TCMP_EN=0, tabla 21): RES 0/1 → complemento a 2; RES 2 → `raw − 32768`; RES 3 → `raw − 16384`. Luego × sensibilidad (tabla 17 × 2^RES).

PC → ESP32
```
set <gain 0-7> <res 0-3> <osr 0-3> <filt 0-7>
cfg     reenvía S y C
scan    vuelve a buscar sensores
regs    vuelca registros 0x00–0x02 de cada sensor
```
Con HALLCONF=0xC no se permiten OSR=0 con FILT 0/1 ni OSR=1 con FILT 0.

## Visor experimental: distribución de carga en el pie (`python/viewer_pie.py`)
Mapa de calor del % de carga de cada sensor (solo eje Z), interpolado sobre la silueta del pie, con el centro de presión (COP) y su estela de 2 s.

```
python python/viewer_pie.py                 # pie derecho (por defecto del config)
python python/viewer_pie.py --pie izq       # espeja las coordenadas
python python/viewer_pie.py --config otro.json
```
1. Con el pie **sin carga**, pulsar **Tara**. Repetirla si cambias la configuración del sensor.
2. Bz se convierte a distancia imán–sensor con la curva del banco de calibración (`"calibracion"` en el config): `d = poly(|Bz|^(-1/3)) + offset_mm`. **Por ahora se usa la del primer sensor para los 5** (`calib_20261130_222644.csv`, rep 1, RMSE 70 µm, válida para |Bz| entre 2 y 52 mT ≈ 12 a 2 mm). El banco se calibró con 2 mm de offset, así que `offset_mm = 2` (no afecta la compresión ni el %, porque se cancela con la tara). Fuera de ese rango se recorta y la tabla lo marca con `*`.
3. Carga de cada sensor = compresión = d en la tara − d (mm). Por debajo de `umbral_mm` cuenta como 0.
4. Color = % de la suma de las compresiones. Si la suma es menor que `umbral_total_mm`, muestra "Sin carga".
5. Un sensor con `ERR` o `SAT` queda fuera del total.

Cuando tengas la curva de cada sensor, agrega `"calibracion": {...}` dentro de su punto, con el mismo formato que la global.

Posiciones en `python/pie_config.json`: mm sobre un pie derecho visto desde arriba (x = 0 borde medial, y = 0 talón). Cada punto se identifica por `"id": "<bus>:<addr>"` (tal como lo informa la ESP32 en la línea `S`), así que el mapeo no cambia si falta un sensor. El nombre y el `"color"` de cada sensor se usan en **todos** los visores (`viewer.py`, `viewer_pie.py`, `viewer_grid.py` y `web/`).

| Sensor | Bus (firmware C3) | Dirección | Color | `eje_x` | `eje_y` |
|---|---|---|---|---|---|
| Talón | 1 (GPIO6/7) | 0x0C | rosado `#ff5fa2` | `-x`* | `-y` (punta→talón) |
| Mediopié | 1 (GPIO6/7) | 0x0F | verde `#3ddc84` | `+x`* | `+y` (talón→punta) |
| Metatarso izq (1º, medial) | 0 (GPIO4/3) | 0x0D | naranja `#ff9f1c` | `+y` (talón→punta) | `-x`* |
| Metatarso der (5º, lateral) | 0 (GPIO4/3) | 0x0E | cyan `#22d3ee` | `-y` (punta→talón) | `+x`* |
| Hallux | 0 (GPIO4/3) | 0x0C | morado `#a970ff` | `+y` (talón→punta) | `-x`* |

`eje_x` / `eje_y`: hacia dónde apuntan los ejes X e Y del sensor en ejes del pie (`+x` medial→lateral, `+y` talón→punta). Solo se usan para el cortante de la vista 3D. \* = deducido con la regla de la mano derecha suponiendo que la Z del sensor apunta hacia el imán; si un sensor está montado con la Z hacia abajo, invertir ese signo.

Orden de detección (S1…S5): bus 0 y luego bus 1, por dirección → hallux, metatarso izq, metatarso der, talón, mediopié.

## Visor en grilla (`python/viewer_grid.py`)
Grilla 2x3: el primer espacio es el pie y los otros 5 son los sensores de `pie_config.json`, en el orden de `"puntos"`.

```
python python/viewer_grid.py                # autodetecta el puerto
python python/viewer_grid.py --port COM5 --pie izq
```

- **Tarjeta de cada sensor:** Bx, By y Bz en tres gráficas apiladas (eje de tiempo compartido) y una barra vertical con la distancia imán–sensor: línea discontinua = tara, rayado naranja = compresión. Estado `OK` / `SAT` / `ERR` / `fuera de calibración` y % de carga.
- **Zoom:** rueda = zoom en Y, arrastrar = mover en Y. **Ventana** fija los segundos visibles; con **Pausa** también se hace zoom y se mueve en X (todas las gráficas a la vez).
- **Clic derecho en una gráfica:** fijar inicio y fin del eje Y (en esa gráfica o en la misma componente de todos los sensores), volver a automático, o todo automático. En automático el eje Y nunca mide menos de 2 mT, para que el ruido no parezca señal. **Auto Y** restablece todas.
- **Tara (sin carga):** guarda la distancia y Bx/By/Bz de referencia de cada sensor.
- **Botón 3D/2D** en la tarjeta del pie: mapa de calor 2D (como `viewer_pie.py`) o plantilla 3D (OpenGL):
  - capa inferior fija; la superior baja con la compresión, se colorea con el % de carga y se desplaza con el cortante;
  - cortante = (Bx, By) − (Bx, By) en la tara, × signo de Bz (polaridad del imán), rotado a ejes del pie con `eje_x` / `eje_y`;
  - **aún no hay calibración de cortante**: el slider **Sensibilidad cortante** (debajo del mapa) fija cuántos mm de dibujo corresponden a 1 mT;
  - arrastrar = girar, rueda = zoom, **Vista iso** vuelve a la vista isométrica.
- **Mensajes** muestra el registro del ESP32 (todo el serial se guarda además en `python/logs/`).

La vista 3D necesita PyOpenGL (incluido en `requirements.txt`); sin él, el botón 3D queda desactivado y lo demás funciona igual. Si se ejecuta forzando X11 en una sesión Wayland (`QT_QPA_PLATFORM=xcb`) y la vista 3D da errores de contexto, usar `PYOPENGL_PLATFORM=glx`.
