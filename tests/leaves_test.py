"""blender -b --factory-startup --python tests/leaves_test.py

Foglie in volo: palette campionata dalle texture foglia, numero massimo,
partenza nella chioma, deriva nel verso del vento, niente foglie sotto terra,
push dei parametri senza rebuild, spegnimento.
"""
import math
import os
import sys
import time

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import flutter_test  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, presets, nodes_builder as NB  # noqa: E402

RED, GREEN = (0.8, 0.15, 0.05), (0.1, 0.5, 0.08)


def leaf_texture():
    """Materiale 'Leaves' con texture meta' rossa e meta' verde (sRGB), alpha 0 sul bordo."""
    img = bpy.data.images.new("leaf_col.png", 32, 32, alpha=True)
    px = np.zeros((32, 32, 4), np.float32)
    px[:, :16, :3] = RED
    px[:, 16:, :3] = GREEN
    px[4:28, 4:28, 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.pack()
    m = bpy.data.materials["Leaves"]
    m.use_nodes = True
    nt = m.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])


def slots(obj):
    """Tutte le particelle (anche non nate o a terra), in ordine fisso: centro e dimensione."""
    co, _col, _g, s = leaves(obj, every=True)
    return co, s


def pair(obj, sc, f1, f2):
    """Spostamento tra due frame delle particelle vive in entrambi e nello stesso ciclo."""
    sc.frame_set(f1)
    a, sa = slots(obj)
    sc.frame_set(f2)
    b, sb = slots(obj)
    d = b - a
    ok = (sa > 1e-6) & (sb > 1e-6) & (np.linalg.norm(d, axis=1) < 3.0)
    return d[ok], a[ok], ok


def leaves(obj, every=False):
    """Foglie valutate: centro, colore, quota del terreno dell'emettitore (realizzando le istanze)."""
    probe = bpy.data.objects.get("probe")
    if probe is None:
        probe = bpy.data.objects.new("probe", bpy.data.meshes.new("probe"))
        bpy.context.scene.collection.objects.link(probe)
        ng = bpy.data.node_groups.new("probe", 'GeometryNodeTree')
        ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
        oi = ng.nodes.new("GeometryNodeObjectInfo")
        oi.transform_space = 'RELATIVE'
        oi.inputs["Object"].default_value = obj
        ri = ng.nodes.new("GeometryNodeRealizeInstances")
        out = ng.nodes.new("NodeGroupOutput")
        ng.links.new(oi.outputs["Geometry"], ri.inputs[0])
        ng.links.new(ri.outputs[0], out.inputs[0])
        probe.modifiers.new("p", 'NODES').node_group = ng
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = probe.evaluated_get(dg).data
    n = len(me.vertices)
    if "os_leaf_col" not in me.attributes:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0), np.zeros(0)
    co = np.empty(n * 3, np.float32)
    me.vertices.foreach_get("co", co)
    col = np.empty(n * 3, np.float32)
    me.attributes["os_leaf_col"].data.foreach_get("vector", col)
    g = np.empty(n, np.float32)
    me.attributes["os_lf_g"].data.foreach_get("value", g)
    s = np.empty(n, np.float32)
    me.attributes["os_lf_s"].data.foreach_get("value", s)
    co, col = co.reshape(-1, 3), col.reshape(-1, 3)
    m = np.abs(col).sum(1) > 0
    # 4 vertici per foglia, consecutivi
    co, col, g, s = co[m].reshape(-1, 4, 3).mean(1), col[m][::4], g[m][::4], s[m][::4]
    if every:
        return co, col, g, s
    # le foglie a terra restano nella mesh con dimensione 0
    a = s > 1e-6
    return co[a], col[a], g[a], s[a]


def run():
    sc, obj, tree = flutter_test.scene_with_trees()
    L = obj.os_layer
    leaf_texture()
    presets.apply_wind_preset(obj, "BREEZE")
    L.wind_direction = math.radians(30)
    w = np.array([math.cos(math.radians(30)), math.sin(math.radians(30)), 0.0])

    L.leaves_use = True
    pal = [tuple(getattr(L, "leaf_col%d" % j)) for j in range(L.leaf_ncol)]
    lin = [tuple(core._srgb_to_linear(np.array(c))) for c in (RED, GREEN)]
    near = lambda c, ref: max(abs(a - b) for a, b in zip(c, ref)) < 0.03
    check(L.leaf_ncol >= 2 and all(any(near(c, r) for r in lin) for c in pal)
          and all(any(near(c, r) for c in pal) for r in lin),
          "palette campionata dalla texture (rosso e verde, senza i pixel trasparenti): %d colori" % L.leaf_ncol)
    check(bpy.data.materials.get(core.LEAF_MATERIAL) is not None, "materiale foglie creato")

    L.leaves_rate, L.leaves_lifetime = 50.0, 4.0
    sc.frame_set(48)
    co, col, g, s = leaves(obj)
    n_max, rate, mean = core.leaf_budget(L)
    check(n_max == math.ceil(L.leaves_rate * L.leaves_lifetime / mean) and abs(rate - 50.0) < 0.1 and 0.05 < mean < 0.9,
          "particelle in proporzione al distacco: %d (probabilita' media %.2f, %.1f foglie/s)" % (n_max, mean, rate))
    dg = bpy.context.evaluated_depsgraph_get()
    n_inst4 = sum(1 for i in dg.object_instances if i.is_instance and i.parent and i.parent.original == obj
                  and len(getattr(i.object.data, "vertices", ())) == 4)
    lm = obj.evaluated_get(dg).data
    att = [n for n in bpy.data.materials[core.LEAF_MATERIAL].node_tree.nodes if n.type == 'ATTRIBUTE']
    check(n_inst4 == 0 and "os_leaf_col" in lm.attributes and att and att[0].attribute_type == 'GEOMETRY',
          "foglie in una sola mesh (%d vertici), colore come attributo della mesh" % len(lm.vertices))
    nv = set()
    for f in (48, 49, 60, 61, 130):
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        nv.add(len(obj.evaluated_get(dg).data.vertices))
    check(nv == {4 * n_max}, "numero di vertici costante tra i frame (%s, attesi %d)" % (sorted(nv), 4 * n_max))
    sc.frame_set(48)
    check(0 < len(co) <= n_max, "%d foglie vive (massimo %d)" % (len(co), n_max))
    check(bool(np.all(co[:, 2] >= g - 1e-3)), "nessuna foglia sotto la quota del terreno")
    fac = []
    for c in col:
        best = min(pal, key=lambda p: np.linalg.norm(np.cross(c, p)) / (np.linalg.norm(c) * np.linalg.norm(p)))
        fac.append(np.dot(c, best) / np.dot(best, best))
        if np.linalg.norm(np.cross(c, best)) / (np.linalg.norm(c) * np.linalg.norm(best)) > 1e-3:
            fac[-1] = -1
    fac = np.array(fac)
    check(bool(np.all((fac > 0.84) & (fac < 1.16))), "colori dalla palette (x %.2f..%.2f)" % (fac.min(), fac.max()))
    check(bool(np.all(s <= L.leaves_size * 1.31)), "dimensione entro +30%% (max %.3f)" % s.max())

    # partenza: senza deriva, caduta e caos le foglie restano nel cilindro della chioma
    lo, hi, r = core.crown_span(L.items[0], tree, None)
    check(1.7 < lo < 2.6 and 4.3 < hi < 5.1 and 0.8 < r < 1.6,
          "chioma stimata sulle facce foglia: z %.2f..%.2f, raggio %.2f" % (lo, hi, r))
    tng = obj.modifiers[NB.MOD_INST].node_group
    sig0 = tng.get("os_sig")
    t0 = time.perf_counter()
    L.leaves_drift, L.leaves_velocity, L.leaves_chaos = 0.0, (0.0, 0.0, 0.0), 0.0
    # inerzia minima: la velocita' del ramo si perde subito, restano deriva e caduta
    L.leaves_inertia, L.leaves_sync, L.leaves_spread = 0.05, 0.5, 1.0
    check(tng.get("os_sig") == sig0, "deriva, caduta, caos, distacco, inerzia, spessore: nessun rebuild (%.1f ms)"
          % ((time.perf_counter() - t0) * 1000))
    L.leaves_lifetime = 100.0
    check(tng.get("os_sig") == sig0, "lifetime: nessun rebuild")
    sc.frame_set(30)
    co, col, g, s = leaves(obj)
    dz = co[:, 2] - g
    check(len(co) > 0 and dz.min() > lo - 0.2 and dz.max() < hi + 0.2,
          "partenza nella chioma: %.2f..%.2f m sopra il terreno" % (dz.min(), dz.max()))

    # deriva: tra due frame vicini le foglie (nessuna rinasce) si spostano nel verso del vento
    L.leaves_drift = 1.0
    d, _a, ok = pair(obj, sc, 30, 42)
    vw = (0.6 + 0.22 * math.degrees(L.wind_strength))
    check(ok.sum() > 100, "%d foglie vive in entrambi i frame" % ok.sum())
    along = d @ w
    perp = np.linalg.norm(d - np.outer(along, w), axis=1)
    check(abs(np.median(along) - vw * 0.5) < 0.05 and np.percentile(perp, 90) < 0.25,
          "deriva lungo il vento: %.2f m in 0.5 s (attesi %.2f), laterale %.2f" % (np.median(along), vw * 0.5,
                                                                                  np.percentile(perp, 90)))
    # velocita' propria come vettore: senza deriva, lo spostamento segue il vettore
    L.leaves_drift, L.leaves_velocity = 0.0, (1.0, -0.5, 0.2)
    check(tng.get("os_sig") == sig0, "vettore caduta: nessun rebuild")
    d, _a, ok = pair(obj, sc, 30, 42)
    med = np.median(d, axis=0)
    check(np.abs(med - np.array((0.5, -0.25, 0.1))).max() < 0.05,
          "caduta (1, -0.5, 0.2) m/s: spostamento %s in 0.5 s" % np.round(med, 3).tolist())
    L.leaves_drift, L.leaves_velocity = 1.0, (0.0, 0.0, 0.0)
    L.leaves_chaos = 1.0
    d, _a, ok = pair(obj, sc, 30, 42)
    along = d @ w
    iqr = np.percentile(along, 75) - np.percentile(along, 25)
    check(iqr > 0.1 and np.median(along) > 0.0, "caos: velocita' diverse (scarto interquartile %.2f m) ma verso il vento"
          % iqr)

    L.leaves_velocity = (0.0, 0.0, -0.9)
    L.leaves_lifetime = 8.0
    L.leaves_inertia, L.leaves_sync, L.leaves_spread = 0.8, 0.8, 0.5
    for f in (1, 60, 200):
        sc.frame_set(f)
        co, col, g, s = leaves(obj)
        if np.any(co[:, 2] < g - 1e-3):
            check(False, "foglie sotto terra al frame %d" % f)
            break
    else:
        check(True, "nessuna foglia sotto terra (frame 1, 60, 200)")

    L.leaves_rate = 1e6
    check(core.leaf_params(L, 0)["lf_n"] == core.LEAF_MAX, "numero limitato a %d" % core.LEAF_MAX)
    L.leaves_rate = 30.0

    # oggetti che non sono alberi: nessuna foglia
    L.items[0].leaves_emit = False
    sc.frame_set(60)
    check(len(leaves(obj)[0]) == 0, "'Albero: perde foglie' spento sull'unico oggetto: nessuna foglia")
    L.items[0].leaves_emit = True

    sc.frame_set(60)
    t = []
    for f in range(60, 68):
        t0 = time.perf_counter()
        sc.frame_set(f)
        bpy.context.evaluated_depsgraph_get().update()
        t.append(time.perf_counter() - t0)
    n = len(leaves(obj)[0])
    print("  %d foglie, tempo per frame %.1f ms" % (n, sum(t[2:]) / len(t[2:]) * 1000))

    def n_inst():
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        return sum(1 for i in dg.object_instances if i.is_instance and i.parent and i.parent.original == obj)
    n_objs, n_lv = n_inst(), len(leaves(obj)[0])
    L.leaves_solo = True
    check(tng.get("os_sig") == sig0 and n_inst() == 0 and len(leaves(obj)[0]) == n_lv,
          "solo foglie in viewport: %d oggetti nascosti, %d foglie restano, nessun rebuild" % (n_objs, n_lv))
    L.display_mode = 'POINTS'
    check(n_inst() == 0 and len(leaves(obj)[0]) == n_lv, "solo foglie anche con la viewport a punti")
    L.display_mode = 'LOD'
    L.leaves_solo = False
    check(n_inst() == n_objs, "solo foglie spento: oggetti di nuovo visibili")

    L.leaves_use = False
    check(len(leaves(obj)[0]) == 0, "foglie spente")
    L.leaves_use = True
    L.wind_use = False
    check(len(leaves(obj)[0]) == 0, "vento spento: niente foglie")


def tree_motion(obj, frames):
    """Inclinazione osservata di ogni albero (asse Z dell'istanza, componenti xy) per frame."""
    sc = bpy.context.scene
    tilt, base = {}, None
    for f in frames:
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        cur = {}
        for i in dg.object_instances:
            if i.is_instance and i.parent and i.parent.original == obj and i.object.original.name.startswith("Tree"):
                m = i.matrix_world
                cur[(round(m[0][3], 2), round(m[1][3], 2))] = (np.array(m.translation), np.array(m.col[2][:3])[:2] / np.linalg.norm(m.col[2][:3]))
        keys = sorted(cur)
        if base is None:
            base = np.array([cur[k][0] for k in keys])
            order = keys
        tilt[f] = np.array([cur[k][1] for k in order])
    return base, tilt


def run_release():
    """Distacco sulle frenate dell'albero e velocita' ereditata dal ramo."""
    sc, obj, tree = flutter_test.scene_with_trees()
    fps = sc.render.fps
    L = obj.os_layer
    for it in L.items:
        it.tilt, it.scale_jitter, it.align_normal = 0.0, 0.0, 0.0
    presets.apply_wind_preset(obj, "BREEZE")
    L.wind_strength, L.wind_frequency = math.radians(15.0), 0.5
    w = np.array([math.cos(L.wind_direction), math.sin(L.wind_direction)])
    L.leaves_use = True
    L.leaves_rate, L.leaves_lifetime, L.leaves_size = 400.0, 2.0, 0.1
    L.leaves_drift, L.leaves_chaos, L.leaves_velocity = 0.0, 0.0, (0.0, 0.0, 0.0)
    L.leaves_sync, L.leaves_inertia, L.leaves_spread = 1.0, 1000.0, 0.5

    frames = list(range(20, 141))
    base, tilt = tree_motion(obj, [frames[0] - 1] + frames + [frames[-1] + 1])
    check(len(base) >= 5, "%d alberi" % len(base))
    young, brake = [], []
    vel_ok = []
    for f in frames:
        om = (tilt[f + 1] - tilt[f - 1]) * (fps / 2.0)
        al = (tilt[f + 1] + tilt[f - 1] - 2.0 * tilt[f]) * fps * fps
        wn = np.maximum(np.linalg.norm(om, axis=1), 1e-6)
        br = np.maximum(-(al * om).sum(1) / wn, 0.0) * ((om @ w) / wn * 0.5 + 0.5)
        sc.frame_set(f)
        co, s = slots(obj)
        sc.frame_set(f + 1)
        co2, s2 = slots(obj)
        # appena nate: dimensione nella prima frazione della comparsa (eta' < ~0.1 s)
        yg = (s > 1e-6) & (s < L.leaves_size * 0.7 * 0.25) & (s2 > s)
        near = np.argmin(np.linalg.norm(co[yg, None, :2] - base[None, :, :2], axis=2), axis=1)
        young.append(np.bincount(near, minlength=len(base)))
        brake.append(br)
        # velocita' della foglia (moto rettilineo con inerzia infinita) e del ramo nello stesso punto
        v = (co2[yg] - co[yg]) * fps
        h = co[yg, 2] - base[near, 2]
        vb = om[near] * h[:, None]
        nb = np.linalg.norm(vb, axis=1)
        m = nb > 1.0
        vel_ok.append(np.stack((np.sum(v[m, :2] * vb[m], 1) / (nb[m] ** 2), np.ones(m.sum())), 1))
    young, brake = np.array(young, float), np.array(brake)
    hi = brake > np.percentile(brake, 80)
    lo = brake <= np.percentile(brake, 40)
    r_hi, r_lo = young[hi].mean(), young[lo].mean()
    check(r_hi > 4.0 * max(r_lo, 1e-3),
          "distacco sulle frenate: %.3f foglie nuove per albero e frame quando la chioma frena, %.3f quando no"
          % (r_hi, r_lo))
    ratio = np.concatenate(vel_ok)[:, 0]
    q = np.percentile(ratio, [25, 75])
    check(len(ratio) > 50 and 0.85 < np.median(ratio) < 1.15 and q[0] > 0.6 and q[1] < 1.4,
          "velocita' ereditata dal ramo: rapporto mediano %.2f (quartili %.2f..%.2f) su %d foglie appena nate"
          % (np.median(ratio), q[0], q[1], len(ratio)))

    # distacco costante: niente correlazione con le frenate
    L.leaves_sync = 0.0
    young0 = []
    for f in frames[:60]:
        sc.frame_set(f)
        co, s = slots(obj)
        sc.frame_set(f + 1)
        _c, s2 = slots(obj)
        yg = (s > 1e-6) & (s < L.leaves_size * 0.7 * 0.25) & (s2 > s)
        near = np.argmin(np.linalg.norm(co[yg, None, :2] - base[None, :, :2], axis=2), axis=1)
        young0.append(np.bincount(near, minlength=len(base)))
    young0 = np.array(young0, float)
    b0 = brake[:60]
    h0, l0 = young0[b0 > np.percentile(brake, 80)].mean(), young0[b0 <= np.percentile(brake, 40)].mean()
    check(abs(h0 - l0) < 0.35 * max(h0, l0), "distacco 0: emissione costante (%.3f / %.3f)" % (h0, l0))


def run_follow():
    """Terreno animato, layer congelato e agganciato: gli alberi salgono col terreno,
    le foglie gia' staccate no (partenza fissata alla nascita dalla Simulation Zone)."""
    sc, obj, tree = flutter_test.scene_with_trees()
    terrain = obj.os_layer.surface
    tex = bpy.data.textures.new("clouds", 'CLOUDS')
    tex.noise_scale = 8.0
    disp = terrain.modifiers.new("Disp", 'DISPLACE')
    disp.texture, disp.direction, disp.mid_level = tex, 'Z', 0.0
    disp.strength = 0.0
    disp.keyframe_insert("strength", frame=1)
    disp.strength = 8.0
    disp.keyframe_insert("strength", frame=40)
    sc.frame_set(1)
    core.freeze(bpy.context, obj)
    L = obj.os_layer
    presets.apply_wind_preset(obj, "BREEZE")
    L.leaves_use = True
    L.leaves_rate, L.leaves_lifetime = 50.0, 100.0
    L.leaves_drift, L.leaves_chaos, L.leaves_velocity = 0.0, 0.0, (0.0, 0.0, -0.9)
    L.leaves_solo = True
    check(core.is_following(L), "layer agganciato al terreno animato")
    ng = obj.modifiers[NB.MOD_INST].node_group
    check(sum(n.bl_idname == 'GeometryNodeSimulationOutput' for n in ng.nodes) == 1,
          "Simulation Zone per la partenza delle foglie")

    def raw():
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        me = obj.evaluated_get(dg).data
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        return co.reshape(-1, 4, 3).mean(1)

    pos = {}
    for f in range(1, 31):          # riproduzione: la simulazione avanza un frame alla volta
        sc.frame_set(f)
        if f in (20, 30):
            pos[f] = raw()
    # quanto sale il terreno sotto gli alberi nello stesso intervallo
    tz = []
    for f in (20, 30):
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        me = terrain.evaluated_get(dg).data
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        tz.append(co.reshape(-1, 3)[:, 2])
    rise = float(np.median(tz[1] - tz[0])) / (10 / 24)
    vz = (pos[30][:, 2] - pos[20][:, 2]) / (10 / 24)
    check(rise > 1.0 and abs(np.median(vz) + 0.9) < 0.15 and np.percentile(np.abs(vz + 0.9), 90) < 0.35,
          "le foglie cadono a %.2f m/s (attesi -0.9) mentre il terreno sale a %.2f m/s" % (np.median(vz), rise))
    L.follow_surface = False
    check(sum(n.bl_idname == 'GeometryNodeSimulationOutput' for n in ng.nodes) == 0,
          "senza aggancio nessuna Simulation Zone (moto solo analitico)")


if __name__ == "__main__":
    import traceback
    print("Blender", bpy.app.version_string)
    organic_scatter.register()
    try:
        run()
        run_release()
        run_follow()
    except Exception:
        traceback.print_exc()
        FAIL.append("eccezione")
    print("\n==== %s (%d errori)" % ("SUCCESSO" if not FAIL else "ERRORI", len(FAIL)))
    for f in FAIL:
        print("   -", f)
    sys.stdout.flush()
    if FAIL:
        sys.exit(1)
