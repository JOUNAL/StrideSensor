// simulator.js — se hace pasar por la ESP32: emite líneas con el mismo formato que el serial.
import { SENS_XY, SENS_Z } from "./protocol.js";

// Mismo orden que la ESP32 real (bus 0 y luego bus 1, por dirección):
// 0:0C hallux, 0:0D metatarso izq, 0:0E metatarso der, 1:0C talón, 1:0F mediopié
const N = 5;
// ejes X e Y de cada sensor en ejes del pie (eje_x / eje_y de python/pie_config.json), mismo orden
const AXES = [[[0, 1], [-1, 0]], [[0, 1], [-1, 0]], [[0, -1], [1, 0]], [[-1, 0], [0, -1]], [[1, 0], [0, 1]]];

function toRaw(lsb, res) {                    // inversa de signed() en protocol.js
  let v;
  if (res === 2) v = lsb + 32768;
  else if (res === 3) v = lsb + 16384;
  else v = lsb < 0 ? lsb + 65536 : lsb;
  return Math.max(0, Math.min(65535, Math.round(v)));
}
const bump = (ph, c, w) => Math.exp(-(((ph - c) / w) ** 2));

export class Simulator {
  constructor(onLine, { hz = 100, stepS = 1.4 } = {}) {
    this.onLine = onLine; this.hz = hz; this.stepS = stepS;
    this.cfg = { gain: 0, res: 2, osr: 0, filt: 2 };
    this.rest = false;                        // true = pie sin carga (para la tara)
    this.timer = null; this.t0 = 0;
  }
  start() { this.t0 = performance.now(); this.emitInfo(); this.timer = setInterval(() => this.tick(), 1000 / this.hz); }
  stop() { clearInterval(this.timer); }

  send(cmd) {                                 // mismos comandos que la ESP real
    cmd = cmd.trim().toLowerCase();
    const m = cmd.match(/^set (\d+) (\d+) (\d+) (\d+)$/);
    if (m) {
      const [g, r, o, f] = m.slice(1).map(Number);
      if (g > 7 || r > 3 || o > 3 || f > 7) return this.onLine("#ERR uso: set <gain 0-7> <res 0-3> <osr 0-3> <filt 0-7>");
      if ((o === 0 && f < 2) || (o === 1 && f === 0)) return this.onLine(`#ERR OSR=${o} con FILT=${f} no permitido con HALLCONF=0xC`);
      this.cfg = { gain: g, res: r, osr: o, filt: f };
      this.emitInfo();
    } else if (cmd === "cfg" || cmd === "scan") this.emitInfo();
    else if (cmd) this.onLine(`#ERR comando desconocido: '${cmd}'`);
  }
  emitInfo() {
    const c = this.cfg;
    this.onLine("S,5,0:0C,0:0D,0:0E,1:0C,1:0F");
    this.onLine(`C,${c.gain},${c.res},${c.osr},${c.filt},2770`);
  }

  // compresión [mm] por sensor a lo largo de una pisada (talón -> punta)
  compression(ph) {
    if (this.rest) return Array(N).fill(0);
    return [4.5 * bump(ph, .82, .08), 4.0 * bump(ph, .50, .13), 3.0 * bump(ph, .46, .13),
            3.5 * bump(ph, .12, .10), 2.0 * bump(ph, .30, .12)];
  }

  tick() {
    const now = performance.now();
    const ph = (((now - this.t0) / 1000) / this.stepS) % 1;
    const comp = this.compression(ph);
    const { gain, res } = this.cfg;
    const kz = (SENS_Z[gain] * 2 ** res) / 1000, kxy = (SENS_XY[gain] * 2 ** res) / 1000;
    // cortante en ejes del pie [mT]: hacia atrás al apoyar el talón, hacia delante al despegar
    const fy = -1.8 * bump(ph, .15, .1) + 2.2 * bump(ph, .78, .12), fx = 0.6 * Math.sin(2 * Math.PI * ph);
    const errS2 = Math.random() < 0.01;       // un error en S2 de vez en cuando
    let line = `D,${Math.round(now * 1000)}`;
    for (let i = 0; i < N; i++) {
      if (i === 1 && errS2) { line += ",0,19,65535,65535,65535,65535"; continue; }
      const d = 10 - comp[i];                                          // distancia imán-sensor [mm]
      const bz = 6898 / (d + 5.1) ** 3 + (Math.random() - 0.5) * 0.1;  // mT, ley 1/r³
      const noise = () => Math.round((Math.random() - 0.5) * 8);
      const k = this.rest ? 0 : 0.6 * comp[i] / 4.5, [ex, ey] = AXES[i];      // pie -> ejes del sensor
      const bx = k * (fx * ex[0] + fy * ex[1]), by = k * (fx * ey[0] + fy * ey[1]);
      line += `,0,0,${toRaw(8000, 2)},${toRaw(bx / kxy + noise(), res)},${toRaw(by / kxy + noise(), res)},${toRaw(bz / kz, res)}`;
    }
    this.onLine(line);
  }
}