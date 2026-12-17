"""
insole3d.py — Plantilla 3D (OpenGL) para viewer_grid.py.

  - Capa inferior fija con la marca de cada sensor.
  - Capa superior: se desplaza en el plano con el cortante (vector por sensor, ya en mm de dibujo),
    baja con la compresión (Bz) y se colorea con el % de carga. Entre capas, "espuma" translúcida
    y una línea de cada sensor a su imán.
  - Los valores por sensor se interpolan con el mismo núcleo gaussiano que el mapa de calor 2D.
  - Ratón: arrastrar = girar, rueda = zoom, botón central = mover. reset_view() vuelve a la isométrica.

Prueba sin hardware:  python insole3d.py   (pisada sintética)
"""

import json
import math
from pathlib import Path

import numpy as np
import pyqtgraph as pg
import pyqtgraph.opengl as gl
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

from viewer_pie import FOOT_OUTLINE

SLAB = 5.0           # grosor capa inferior [mm de dibujo]
GAP = 24.0           # separación en reposo
TOP = 4.0            # grosor capa superior
KZ = 6.0             # mm de dibujo por mm de compresión
NV, NU = 90, 26      # resolución de la malla (largo x ancho)
BG = "#141a21"
CMAP = pg.ColorMap([0, 0.25, 0.6, 1.0], ["#3a4658", "#7b3fbf", "#f0642c", "#ffe45c"])
LIGHT = np.array([0.45, -0.55, 0.70])
LIGHT /= np.linalg.norm(LIGHT)


def rgba(c, a=1.0):
    q = pg.mkColor(c)
    return np.array([q.redF(), q.greenF(), q.blueF(), a])


def side_chains(outline):
    """Contorno y-monótono -> (y, x_izq, x_der) para parametrizar la malla por filas."""
    pts = np.array(outline, float)
    i0, i1 = int(np.argmin(pts[:, 1])), int(np.argmax(pts[:, 1]))
    n = len(pts)
    a = [pts[(i0 + k) % n] for k in range((i1 - i0) % n + 1)]
    b = [pts[(i0 - k) % n] for k in range((i0 - i1) % n + 1)]
    # en la fila más alta puede haber un borde horizontal: el segundo extremo es el último de b
    a, b = np.array(a), np.array(b)
    return a, b


class Insole3D(gl.GLViewWidget):
    def __init__(self, cfg, side="der"):
        super().__init__()
        fmt = self.format()                      # conserva la versión de GL; solo agrega antialiasing
        fmt.setSamples(4)
        self.setFormat(fmt)
        self.setBackgroundColor(BG)
        L, W = cfg["largo_mm"], cfg["ancho_mm"]
        self.sigma = cfg["sigma_mm"]
        self.scale_pct = cfg.get("escala_max_pct", 100)
        self.mirror = side == "izq"
        fx = (lambda x: W - x) if self.mirror else (lambda x: x)
        self.pts = cfg["puntos"]
        self.cx, self.cy = W / 2, L / 2                       # se dibuja centrado en el origen
        self.pos = np.array([[fx(p["x"]) - self.cx, p["y"] - self.cy] for p in self.pts], float)
        self.colors = [rgba(p.get("color", "#fff")) for p in self.pts]

        # malla estructurada (fila v: talón -> punta; columna u: un borde -> el otro)
        a, b = side_chains([(u * W, v * L) for u, v in FOOT_OUTLINE])
        v = 0.5 - 0.5 * np.cos(np.linspace(0, math.pi, NV))   # más filas cerca de talón y punta
        y = a[0, 1] + v * (a[-1, 1] - a[0, 1])
        xa = np.interp(y, a[:, 1], a[:, 0])
        xb = np.interp(y, b[:, 1], b[:, 0])
        u = np.linspace(0, 1, NU)
        gx = xa[:, None] + u[None, :] * (xb - xa)[:, None]
        self.rx = np.vectorize(fx)(gx) - self.cx               # posición en reposo
        self.ry = np.repeat(y[:, None], NU, axis=1) - self.cy
        # anillo del borde (índices de la malla) en orden
        ring = [(i, 0) for i in range(NV)] + [(NV - 1, j) for j in range(1, NU)] \
            + [(i, NU - 1) for i in range(NV - 2, -1, -1)] + [(0, j) for j in range(NU - 2, 0, -1)]
        self.ring = tuple(np.array(ring).T)
        q = [(i * NU + j, i * NU + j + 1, (i + 1) * NU + j + 1, (i + 1) * NU + j)
             for i in range(NV - 1) for j in range(NU - 1)]
        q = np.array(q)
        self.faces_grid = np.vstack([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])
        if self.mirror:
            self.faces_grid = self.faces_grid[:, ::-1]
        w = np.exp(-((self.rx[..., None] - self.pos[:, 0]) ** 2 + (self.ry[..., None] - self.pos[:, 1]) ** 2)
                   / (2 * self.sigma ** 2))
        self.kern = w / np.maximum(w.sum(-1), 1.0)[..., None]  # (NV, NU, n)
        w_s = np.exp(-((self.pos[:, None, 0] - self.pos[None, :, 0]) ** 2
                       + (self.pos[:, None, 1] - self.pos[None, :, 1]) ** 2) / (2 * self.sigma ** 2))
        self.kern_pts = w_s / np.maximum(w_s.sum(-1), 1.0)[:, None]   # campo evaluado en los sensores

        self.build()
        self.set_state(np.zeros((len(self.pts), 2)), np.zeros(len(self.pts)), np.zeros(len(self.pts)))
        self.reset_view()

    # ---------- geometría
    def slab_mesh(self, x, y, z_lo, z_hi, top_colors, side_color):
        """Prisma entre z_lo y z_hi sobre la malla (x, y): cara superior con colores por vértice,
        paredes con sombreado según su orientación. Devuelve (vértices, caras, colores)."""
        n = NV * NU
        top = np.column_stack([x.ravel(), y.ravel(), z_hi.ravel()])
        verts, faces, cols = [top], [self.faces_grid], [top_colors.reshape(n, 4)]
        rx, ry = x[self.ring], y[self.ring]
        rlo, rhi = z_lo[self.ring], z_hi[self.ring]
        m = len(rx)
        j = np.roll(np.arange(m), -1)
        quad = np.empty((m * 4, 3))
        quad[0::4] = np.column_stack([rx, ry, rlo])
        quad[1::4] = np.column_stack([rx[j], ry[j], rlo[j]])
        quad[2::4] = np.column_stack([rx[j], ry[j], rhi[j]])
        quad[3::4] = np.column_stack([rx, ry, rhi])
        k = n + np.arange(m)[:, None] * 4
        f = np.vstack([np.hstack([k, k + 1, k + 2]), np.hstack([k, k + 2, k + 3])])
        # normal de cada pared en el plano -> brillo
        nx, ny = ry[j] - ry, -(rx[j] - rx)
        nn = np.hypot(nx, ny) + 1e-9
        sign = -1 if self.mirror else 1
        lit = 0.55 + 0.6 * np.clip(sign * (nx * LIGHT[0] + ny * LIGHT[1]) / nn, -0.6, 1)
        c = np.repeat(side_color[None, :], m, 0)
        c[:, :3] *= lit[:, None]
        verts.append(quad)
        faces.append(f)
        cols.append(np.repeat(c, 4, 0))
        return np.vstack(verts), np.vstack(faces), np.vstack(cols)

    def build(self):
        z0 = np.zeros_like(self.rx)
        top_c = np.tile(rgba("#2b4954"), (NV, NU, 1))
        v, f, c = self.slab_mesh(self.rx, self.ry, z0, z0 + SLAB, top_c, rgba("#2f5a68"))
        self.bottom = gl.GLMeshItem(vertexes=v, faces=f, vertexColors=c, smooth=False, glOptions="opaque")
        self.addItem(self.bottom)
        outline = np.column_stack([self.rx[self.ring], self.ry[self.ring], np.full(len(self.ring[0]), SLAB + 0.05)])
        self.addItem(gl.GLLinePlotItem(pos=np.vstack([outline, outline[:1]]), color=rgba("#3f5966"),
                                       width=1.5, antialias=True, mode="line_strip"))
        sz = 4.0
        for (x, y), col in zip(self.pos, self.colors):
            sq = np.array([[x - sz, y - sz, SLAB + 0.1], [x + sz, y - sz, SLAB + 0.1],
                           [x + sz, y + sz, SLAB + 0.1], [x - sz, y + sz, SLAB + 0.1]])
            self.addItem(gl.GLMeshItem(vertexes=sq, faces=np.array([[0, 1, 2], [0, 2, 3]]),
                                       color=col, smooth=False, glOptions="opaque"))

        self.shadow = gl.GLMeshItem(smooth=False, glOptions="translucent")
        self.foam = gl.GLMeshItem(smooth=False, glOptions="translucent")
        self.wires = gl.GLLinePlotItem(mode="lines", color=(0.55, 0.75, 0.95, 0.35), width=1, antialias=True)
        self.pillars = gl.GLLinePlotItem(mode="lines", width=2, antialias=True)
        self.top = gl.GLMeshItem(smooth=False, glOptions="translucent")   # deja ver sensor -> imán
        self.grid = gl.GLLinePlotItem(mode="lines", color=(1, 1, 1, 0.22), width=1, antialias=True)
        self.edge = gl.GLLinePlotItem(mode="line_strip", color=rgba("#cfd8e3"), width=1.6, antialias=True)
        self.rest = gl.GLLinePlotItem(mode="line_strip", color=(1, 1, 1, 0.35), width=1.2, antialias=True)
        self.arrows = gl.GLLinePlotItem(mode="lines", width=3, antialias=True)
        self.heads = gl.GLScatterPlotItem(size=8, pxMode=True)
        for k, it in enumerate([self.shadow, self.foam, self.wires, self.pillars, self.top,
                                self.grid, self.edge, self.rest, self.arrows, self.heads]):
            it.setDepthValue(k)
            self.addItem(it)
        rt = np.column_stack([self.rx[self.ring], self.ry[self.ring], np.full(len(self.ring[0]), SLAB + GAP + TOP + 0.2)])
        self.rest.setData(pos=np.vstack([rt, rt[:1]]))

    def reset_view(self):
        self.opts["fov"] = 12
        self.setCameraPosition(pos=QtGui.QVector3D(0, 0, (SLAB + GAP) / 2), distance=1150,
                               elevation=35.26, azimuth=-45 if not self.mirror else -135)

    # ---------- estado
    def set_state(self, shear, comp, pct):
        """shear: (n, 2) desplazamiento de la capa superior en cada sensor [mm de dibujo, ejes del dibujo];
        comp: compresión [mm]; pct: % de carga."""
        shear, comp, pct = (np.nan_to_num(np.asarray(a, float)) for a in (shear, comp, pct))
        sx, sy = self.kern @ shear[:, 0], self.kern @ shear[:, 1]
        c, pc = self.kern @ comp, self.kern @ pct
        x, y = self.rx + sx, self.ry + sy
        z_lo = SLAB + GAP - KZ * c
        z_hi = z_lo + TOP

        # sombra en la capa inferior (se corre con el cortante)
        sh = np.column_stack([x.ravel(), y.ravel(), np.full(x.size, SLAB + 0.15)])
        self.shadow.setMeshData(vertexes=sh, faces=self.faces_grid, color=(0, 0, 0, 0.35))
        # espuma: paredes translúcidas del borde inferior al superior
        bx, by = self.rx[self.ring], self.ry[self.ring]
        tx, ty, tz = x[self.ring], y[self.ring], z_lo[self.ring]
        m = len(bx)
        j = np.roll(np.arange(m), -1)
        quad = np.empty((m * 4, 3))
        quad[0::4] = np.column_stack([bx, by, np.full(m, SLAB)])
        quad[1::4] = np.column_stack([bx[j], by[j], np.full(m, SLAB)])
        quad[2::4] = np.column_stack([tx[j], ty[j], tz[j]])
        quad[3::4] = np.column_stack([tx, ty, tz])
        k = np.arange(m)[:, None] * 4
        self.foam.setMeshData(vertexes=quad, faces=np.vstack([np.hstack([k, k + 1, k + 2]), np.hstack([k, k + 2, k + 3])]),
                              color=(0.35, 0.63, 0.9, 0.06))
        sel = np.arange(0, m, 5)
        w = np.empty((len(sel) * 2, 3))
        w[0::2] = np.column_stack([bx[sel], by[sel], np.full(len(sel), SLAB)])
        w[1::2] = np.column_stack([tx[sel], ty[sel], tz[sel]])
        self.wires.setData(pos=w)

        # capa superior
        tc = CMAP.map(np.clip(pc / self.scale_pct, 0, 1).ravel(), mode="float").reshape(NV, NU, -1)
        if tc.shape[-1] == 3:
            tc = np.concatenate([tc, np.ones((NV, NU, 1))], -1)
        tc[..., 3] = 0.88
        v, f, col = self.slab_mesh(x, y, z_lo, z_hi, tc, rgba("#4a5870", 0.88))
        self.top.setMeshData(vertexes=v, faces=f, vertexColors=col)
        e = np.column_stack([tx, ty, z_hi[self.ring] + 0.1])
        self.edge.setData(pos=np.vstack([e, e[:1]]))
        # rejilla sobre la superficie (se curva con el cortante)
        seg = []
        zz = z_hi + 0.15
        for i in range(0, NV, 9):
            p = np.column_stack([x[i], y[i], zz[i]])
            seg.append(np.repeat(p, 2, 0)[1:-1])
        for jj in range(0, NU, 5):
            p = np.column_stack([x[:, jj], y[:, jj], zz[:, jj]])
            seg.append(np.repeat(p, 2, 0)[1:-1])
        self.grid.setData(pos=np.vstack(seg))

        # sensor -> imán, y flechas de cortante sobre la superficie
        ps = self.kern_pts @ shear
        cs = self.kern_pts @ comp
        zt = SLAB + GAP - KZ * cs
        lines, lcol, arr, acol, heads = [], [], [], [], []
        for (px, py), (dx, dy), z, col in zip(self.pos, ps, zt, self.colors):
            lines += [[px, py, SLAB], [px + dx, py + dy, z]]
            lcol += [col * [1, 1, 1, 0.9]] * 2
            a0 = [px + dx, py + dy, z + TOP + 0.4]
            a1 = [px + 3.5 * dx, py + 3.5 * dy, z + TOP + 0.4]      # flecha x3.5 del desplazamiento
            arr += [a0, a1]
            acol += [col, col]
            heads.append(a1)
        self.pillars.setData(pos=np.array(lines), color=np.array(lcol))
        self.arrows.setData(pos=np.array(arr), color=np.array(acol))
        big = np.hypot(ps[:, 0], ps[:, 1]) > 0.5
        self.heads.setData(pos=np.array(heads)[big] if big.any() else np.zeros((0, 3)),
                           color=np.array(self.colors)[big] if big.any() else (1, 1, 1, 1))


# ---------------- prueba con pisada sintética --------------------------------
def gait(phase, n=5):
    centers = [0.15, 0.35, 0.6, 0.55, 0.8]
    amp = [1.9, 1.0, 1.7, 1.5, 1.2]
    load = np.array([amp[i] * math.exp(-((phase - c) ** 2) / 0.012) for i, c in enumerate(centers)])[:n]
    fy = -1.8 * math.exp(-((phase - 0.15) ** 2) / 0.01) + 2.2 * math.exp(-((phase - 0.75) ** 2) / 0.015)
    fx = 0.6 * math.sin(2 * math.pi * phase)
    shear = 12 * np.column_stack([load / max(amp) * fx, load / max(amp) * fy])
    return shear, load, 100 * load / max(load.sum(), 1e-6)


def main():
    cfg = json.loads((Path(__file__).resolve().parent / "pie_config.json").read_text(encoding="utf-8"))
    app = QtWidgets.QApplication([])
    w = Insole3D(cfg)
    w.resize(700, 750)
    t = {"ph": 0.0}

    def step():
        t["ph"] = (t["ph"] + 0.01) % 1.0
        w.set_state(*gait(t["ph"], len(w.pts)))
    QtCore.QTimer(w, timeout=step).start(33)
    w.show()
    app.exec()


if __name__ == "__main__":
    main()
