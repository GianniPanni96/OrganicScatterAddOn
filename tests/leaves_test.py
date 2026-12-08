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


def leaves(obj):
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
    n_max = math.ceil(L.leaves_rate * L.leaves_lifetime)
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
    L.leaves_drift, L.leaves_fall, L.leaves_chaos = 0.0, 0.0, 0.0
    check(tng.get("os_sig") == sig0, "deriva, caduta, caos: nessun rebuild (%.1f ms)"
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
    sc.frame_set(30)
    a, *_ = leaves(obj)
    sc.frame_set(42)
    b, *_ = leaves(obj)
    vw = (0.6 + 0.22 * math.degrees(L.wind_strength))
    check(len(a) == len(b), "stesse foglie nei due frame (%d)" % len(a))
    d = b - a
    along = d @ w
    perp = np.linalg.norm(d - np.outer(along, w), axis=1)
    check(abs(np.median(along) - vw * 0.5) < 0.05 and np.percentile(perp, 90) < 0.25,
          "deriva lungo il vento: %.2f m in 0.5 s (attesi %.2f), laterale %.2f" % (np.median(along), vw * 0.5,
                                                                                  np.percentile(perp, 90)))
    L.leaves_chaos = 1.0
    sc.frame_set(30)
    a, *_ = leaves(obj)
    sc.frame_set(42)
    b, *_ = leaves(obj)
    d = b - a
    along = d @ w
    iqr = np.percentile(along, 75) - np.percentile(along, 25)
    check(iqr > 0.1 and np.median(along) > 0.0, "caos: velocita' diverse (scarto interquartile %.2f m) ma verso il vento"
          % iqr)

    L.leaves_fall = 0.9
    L.leaves_lifetime = 8.0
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

    sc.frame_set(60)
    t = []
    for f in range(60, 68):
        t0 = time.perf_counter()
        sc.frame_set(f)
        bpy.context.evaluated_depsgraph_get().update()
        t.append(time.perf_counter() - t0)
    n = len(leaves(obj)[0])
    print("  %d foglie, tempo per frame %.1f ms" % (n, sum(t[2:]) / len(t[2:]) * 1000))

    L.leaves_use = False
    check(len(leaves(obj)[0]) == 0, "foglie spente")
    L.leaves_use = True
    L.wind_use = False
    check(len(leaves(obj)[0]) == 0, "vento spento: niente foglie")


if __name__ == "__main__":
    import traceback
    print("Blender", bpy.app.version_string)
    organic_scatter.register()
    try:
        run()
    except Exception:
        traceback.print_exc()
        FAIL.append("eccezione")
    print("\n==== %s (%d errori)" % ("SUCCESSO" if not FAIL else "ERRORI", len(FAIL)))
    for f in FAIL:
        print("   -", f)
    sys.stdout.flush()
    if FAIL:
        sys.exit(1)
