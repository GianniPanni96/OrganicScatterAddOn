# SPDX-License-Identifier: GPL-3.0-or-later
"""Visualizzazione live delle zone LOD nella viewport.

Mentre si modificano le distanze LOD appare il frustum della camera diviso in
bande colorate (LOD0..LOD3 + billboard), con anelli sulle soglie. Le soglie
sono sferiche: i LOD usano la distanza reale dalla camera, non la profondita'
lungo l'asse di vista. Inoltre la superficie viene colorata per zona (raggi
dalla camera, in cache finche' camera e superficie non cambiano), cosi' le
zone si leggono anche guardando dalla camera. Resta visibile SHOW_SECONDS dopo
l'ultima modifica e poi svanisce.
"""

import math
import time

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from . import core

SHOW_SECONDS = 2.0
FADE_SECONDS = 2.0
GRID = 12  # suddivisioni per lato di ogni calotta

# LOD0 (vicino), LOD1, LOD2, LOD3, Billboard
BAND_COLORS = (
    (0.15, 0.75, 0.35, 0.30),
    (1.00, 0.75, 0.15, 0.28),
    (1.00, 0.45, 0.12, 0.26),
    (0.90, 0.22, 0.22, 0.24),
    (0.35, 0.30, 0.90, 0.22),
)

_until = 0.0
_layer_name = None
_handle = None
_shader = None
last_error = None


def note_change(layer):
    """Chiamato dagli update delle distanze: mostra le zone e avvia il ridisegno."""
    global _until, _layer_name
    _layer_name = layer.name
    _until = time.time() + SHOW_SECONDS + FADE_SECONDS
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.0)


def _tag_redraw():
    wm = bpy.context.window_manager
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _tick():
    global last_error
    if time.time() >= _until + 0.2:
        _tag_redraw()
        return None
    try:
        layer = bpy.data.objects.get(_layer_name) if _layer_name else None
        if core.is_layer(layer):
            update_hits(layer.os_layer, bpy.context.scene, bpy.context.evaluated_depsgraph_get())
    except Exception as e:
        if str(e) != str(last_error):
            print("[Organic Scatter] zone LOD:", e)
        last_error = e
    _tag_redraw()
    return 1.0 / 30.0


def _bands(L):
    """[(a, b, colore), ...]: zone di distanza dalla camera."""
    lc = min(max(int(L.lod_count), 0), 3)
    ds = []
    prev = 0.0
    for k in range(1, lc + 1):
        prev = max(float(getattr(L, "lod_dist%d" % k)), prev + 1e-3)
        ds.append(prev)
    bb = None
    if L.use_billboards and any(it.billboard is not None and it.use_billboard for it in L.items):
        bb = max(float(L.bb_distance), (ds[-1] if ds else 0.0) + 1e-3)
    edges = ds + ([bb] if bb is not None else [])
    if not edges:
        return []
    far = edges[-1] * 1.25
    if L.use_far_cull:
        far = max(float(L.far_distance), edges[-1] + 1e-3)
    colors = [BAND_COLORS[i] for i in range(len(ds) + 1)]
    if bb is not None:
        colors.append(BAND_COLORS[4])
    bands = []
    start = 0.0
    for i, e in enumerate(edges + [far]):
        if e > start:
            bands.append((start, e, colors[i]))
        start = e
    return bands


def _directions(cam, scene):
    """Griglia (GRID+1)^2 di raggi nell'inquadratura, in spazio camera.

    Restituisce una funzione r -> punti (mondo) a distanza r dalla camera.
    """
    cd = cam.data
    sh, ax, ay = core.camera_frustum(cam, scene, 0.0)
    mw = cam.matrix_world
    steps = [-1.0 + 2.0 * i / GRID for i in range(GRID + 1)]
    if cd.type == 'ORTHO':
        hx, hy = cd.ortho_scale * 0.5 * ax, cd.ortho_scale * 0.5 * ay
        offs = [[(u * hx, v * hy) for u in steps] for v in steps]

        def at(r):
            return [[mw @ Vector((x, y, -math.sqrt(max(r * r - x * x - y * y, 0.0)))) for x, y in row]
                    for row in offs]
        return at
    tx = sh / max(float(cd.lens), 1e-3) * ax
    ty = sh / max(float(cd.lens), 1e-3) * ay
    dirs = [[Vector((u * tx, v * ty, -1.0)).normalized() for u in steps] for v in steps]

    def at(r):
        return [[mw @ (d * r) for d in row] for row in dirs]
    return at


def _border(grid):
    n = len(grid) - 1
    return ([grid[0][i] for i in range(n)] + [grid[j][n] for j in range(n)]
            + [grid[n][n - i] for i in range(n)] + [grid[n - j][0] for j in range(n)])


def _geometry(cam, scene, bands):
    """Pareti del frustum per banda + anelli (bordo delle calotte) sulle soglie."""
    at = _directions(cam, scene)
    near = max(float(cam.data.clip_start), 0.05)
    tris, tcol, lines, lcol = [], [], [], []

    def quad(p0, p1, p2, p3, c):
        tris.extend((p0, p1, p2, p0, p2, p3))
        tcol.extend((c,) * 6)

    for i, (a, b, col) in enumerate(bands):
        a = max(a, near)
        if b <= a:
            continue
        ba, bb_ = _border(at(a)), _border(at(b))
        for j in range(len(ba)):
            k = (j + 1) % len(ba)
            quad(ba[j], ba[k], bb_[k], bb_[j], col)
        ring_col = bands[i + 1][2] if i + 1 < len(bands) else col
        outline = (ring_col[0], ring_col[1], ring_col[2], 0.9)
        for j in range(len(bb_)):
            lines.extend((bb_[j], bb_[(j + 1) % len(bb_)]))
            lcol.extend((outline, outline))
    return tris, tcol, lines, lcol


# --------------------------------------------------------------------------
# Zone sul terreno: raggi dalla camera sulla superficie (con cache)
# --------------------------------------------------------------------------

RAYS_X, RAYS_Y = 128, 72
_hits_key = None
_hits = None  # griglia [riga][colonna] -> (punto mondo sollevato, distanza) | None


def _hits_cache_key(cam, surfs, scene):
    cd = cam.data
    return (cam.name, tuple(round(v, 4) for r in cam.matrix_world for v in r), round(cd.lens, 4),
            round(cd.ortho_scale, 4), cd.type, scene.render.resolution_x, scene.render.resolution_y,
            tuple((s.name, s.data.as_pointer(), len(s.data.polygons),
                   tuple(round(v, 4) for r in s.matrix_world for v in r)) for s in surfs))


def update_hits(L, scene, depsgraph):
    """Lancia i raggi sulla superficie valutata (tutti gli oggetti). Da chiamare fuori dal disegno."""
    global _hits_key, _hits
    from mathutils.bvhtree import BVHTree
    cam = core.active_camera(L, scene)
    surfs = core.surface_objects(L)
    if cam is None or not surfs:
        _hits_key, _hits = None, None
        return
    key = _hits_cache_key(cam, surfs, scene)
    if key == _hits_key:
        return
    targets = [(BVHTree.FromObject(s, depsgraph), s.matrix_world.inverted(), s.matrix_world.copy()) for s in surfs]
    cd = cam.data
    cm = cam.matrix_world
    origin = cm.translation
    sh, ax, ay = core.camera_frustum(cam, scene, 0.0)
    grid = []
    for j in range(RAYS_Y + 1):
        v = -1.0 + 2.0 * j / RAYS_Y
        row = []
        for i in range(RAYS_X + 1):
            u = -1.0 + 2.0 * i / RAYS_X
            if cd.type == 'ORTHO':
                o = cm @ Vector((u * cd.ortho_scale * 0.5 * ax, v * cd.ortho_scale * 0.5 * ay, 0.0))
                d = (cm.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
            else:
                o = origin
                d = (cm.to_3x3() @ Vector((u * sh / cd.lens * ax, v * sh / cd.lens * ay, -1.0))).normalized()
            p = None
            for bvh, inv, mw in targets:
                hit, _, _, _ = bvh.ray_cast(inv @ o, (inv.to_3x3() @ d).normalized(), cd.clip_end)
                if hit is not None:
                    q = mw @ hit
                    if p is None or (q - o).length < (p - o).length:
                        p = q
            if p is None:
                row.append(None)
                continue
            dist = (p - origin).length
            # sollevato verso la camera per non lottare col terreno nello z-buffer
            row.append((p - d * max(dist * 0.002, 0.01), dist))
        grid.append(row)
    _hits_key, _hits = key, grid


def _zone_color(dist, bands):
    for a, b, col in bands:
        if dist < b:
            return col
    return None


def _terrain_geometry(bands):
    tris, tcol = [], []
    if not _hits:
        return tris, tcol
    g = _hits
    for j in range(len(g) - 1):
        r0, r1 = g[j], g[j + 1]
        for i in range(len(r0) - 1):
            c = (r0[i], r0[i + 1], r1[i + 1], r1[i])
            if None in c:
                continue
            cols = [_zone_color(h[1], bands) for h in c]
            if None in cols:
                continue
            pts = [h[0] for h in c]
            tris.extend((pts[0], pts[1], pts[2], pts[0], pts[2], pts[3]))
            tcol.extend((cols[0], cols[1], cols[2], cols[0], cols[2], cols[3]))
    return tris, tcol


def _get_shader():
    global _shader
    if _shader is None:
        for name in ('SMOOTH_COLOR', '3D_SMOOTH_COLOR'):
            try:
                _shader = gpu.shader.from_builtin(name)
                break
            except (ValueError, TypeError):
                continue
    return _shader


def draw():
    global last_error
    remaining = _until - time.time()
    if remaining <= 0.0 or _layer_name is None:
        return
    try:
        scene = bpy.context.scene
        layer = bpy.data.objects.get(_layer_name)
        if not core.is_layer(layer) or layer.name not in scene.objects:
            return
        L = layer.os_layer
        cam = core.active_camera(L, scene)
        if cam is None:
            return
        bands = _bands(L)
        if not bands:
            return
        fade = 1.0 if remaining >= FADE_SECONDS else remaining / FADE_SECONDS
        tris, tcol, lines, lcol = _geometry(cam, scene, bands)
        gt, gc = _terrain_geometry(bands)
        tris += gt
        tcol += [(c[0], c[1], c[2], min(c[3] * 1.6, 0.6)) for c in gc]
        tcol = [(c[0], c[1], c[2], c[3] * fade) for c in tcol]
        lcol = [(c[0], c[1], c[2], c[3] * fade) for c in lcol]
        shader = _get_shader()

        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('LESS_EQUAL')
        gpu.state.depth_mask_set(False)
        gpu.state.face_culling_set('NONE')
        try:
            shader.bind()
            if tris:
                batch_for_shader(shader, 'TRIS', {"pos": tris, "color": tcol}).draw(shader)
            if lines:
                batch_for_shader(shader, 'LINES', {"pos": lines, "color": lcol}).draw(shader)
        finally:
            gpu.state.depth_mask_set(True)
            gpu.state.depth_test_set('NONE')
            gpu.state.blend_set('NONE')
        last_error = None
    except Exception as e:  # mai rompere il ridisegno della viewport
        if str(e) != str(last_error):
            print("[Organic Scatter] frustum LOD:", e)
        last_error = e


def register():
    global _handle
    if _handle is None:
        _handle = bpy.types.SpaceView3D.draw_handler_add(draw, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _handle
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, 'WINDOW')
        _handle = None
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
