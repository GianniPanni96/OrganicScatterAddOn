"""blender -b --factory-startup --python tests/wind_test.py

Vento: linee spezzate di anteprima, rotazione delle istanze, preset, risposta per oggetto.
"""
import math
import os
import sys
import time

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, presets, nodes_builder as NB  # noqa: E402

SEG = NB.LINE_SEGMENTS


def key(p):
    return (round(p.x, 3), round(p.y, 3))


def instances(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    return {key(i.matrix_world.translation): i.matrix_world.copy() for i in dg.object_instances
            if i.is_instance and i.parent and i.parent.original == obj}


def lines(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = obj.evaluated_get(dg).data
    co = [v.co.copy() for v in me.vertices]
    return [co[i:i + SEG + 1] for i in range(0, len(co), SEG + 1)], len(me.edges)


def sag(l):
    """Distanza massima dei vertici interni dalla corda."""
    return max((l[i] - l[0].lerp(l[-1], i / SEG)).length for i in range(1, SEG))


def at(frame, fn, obj):
    bpy.context.scene.frame_set(frame)
    return fn(obj)


def run():
    sc, terrain, assets, cam = smoke_test.build_scene()
    sc.render.fps = 24
    obj = core.create_layer(bpy.context, terrain, assets)
    L = obj.os_layer
    L.density = 0.3
    L.display_mode = 'LOD'
    L.lod_count = 0
    for it in L.items:
        it.sink = 0.0

    still = at(1, instances, obj)
    check(still == at(13, instances, obj), "senza vento le istanze sono ferme")

    presets.apply_wind_preset(obj, "MODERATE")
    check(L.wind_use and abs(L.wind_strength - math.radians(10)) < 1e-6 and L.wind_preset == 'MODERATE',
          "preset applicato e vento attivo")
    i1, i13 = at(1, instances, obj), at(13, instances, obj)
    check(len(i1) == len(still) and set(i1) == set(still), "il vento non sposta le basi (%d istanze)" % len(i1))
    ang = [math.degrees((i1[k].to_3x3() @ Vector((0, 0, 1))).angle(i13[k].to_3x3() @ Vector((0, 0, 1))))
           for k in i1]
    check(sum(ang) / len(ang) > 1.0, "le istanze oscillano nel tempo (variazione media %.1f gradi)" % (sum(ang) / len(ang)))
    s_max = math.degrees(L.wind_strength) * (1 + L.wind_turbulence) * 1.2 * max(it.wind_response for it in L.items)
    lean = [math.degrees((m.to_3x3() @ Vector((0, 0, 1))).angle(still[k].to_3x3() @ Vector((0, 0, 1))))
            for k, m in i1.items()]
    check(0.5 < max(lean) <= s_max + 0.1, "inclinazione da vento entro i limiti (%.1f <= %.1f gradi)" % (max(lean), s_max))

    tree = obj.modifiers[NB.MOD_INST].node_group
    sig0, n0 = tree.get("os_sig"), len(tree.nodes)
    L.wind_frequency = 1.3
    L.wind_strength = math.radians(12)
    check(tree.get("os_sig") == sig0 and len(tree.nodes) == n0, "parametri del vento aggiornati senza ricostruire")
    presets.apply_wind_preset(obj, "MODERATE")

    # ---- linee vento
    L.display_mode = 'LINES'
    ls, ne = at(1, lines, obj)
    check(len(ls) == len(i1) and ne == SEG * len(ls), "una spezzata da %d segmenti per istanza (%d linee, %d spigoli)"
          % (SEG, len(ls), ne))
    seg = [[(a - b).length for a, b in zip(l[1:], l[:-1])] for l in ls]
    ratio = max(max(s) / min(s) for s in seg)
    check(ratio < 1.03, "segmenti uguali (rapporto max %.3f)" % ratio)
    by_base = {key(l[0]): l for l in ls}
    check(set(by_base) == set(i1), "linee alla base delle istanze")
    dev = []
    for k, m in i1.items():
        l = by_base[k]
        dev.append(math.degrees((l[-1] - l[0]).angle(m.to_3x3() @ Vector((0, 0, 1)))))
    check(max(dev) < 1.0, "corda della linea inclinata come l'oggetto (scarto max %.2f gradi)" % max(dev))
    bend = max(sag(l) for l in ls)
    check(bend > 0.01, "le linee si piegano ad arco (freccia max %.3f m)" % bend)
    ls13, _ = at(13, lines, obj)
    mv = sum((a[-1] - b[-1]).length for a, b in zip(ls, ls13)) / len(ls)
    check(mv > 0.02, "le cime si muovono tra i frame (%.3f m in media)" % mv)
    h = [sum(s) for s in seg]
    check(min(h) > 0.1, "linee alte come gli oggetti (%.2f-%.2f m)" % (min(h), max(h)))

    # ---- risposta per oggetto
    for it in L.items:
        it.wind_response = 0.0
    a1, a13 = at(1, lines, obj)[0], at(13, lines, obj)[0]
    check(max((a[-1] - b[-1]).length for a, b in zip(a1, a13)) < 1e-5, "risposta 0: oggetti fermi")
    straight = max(sag(l) for l in a1)
    check(straight < 1e-4, "risposta 0: linee dritte")
    for it in L.items:
        it.wind_response = 1.0

    # ---- render: linee solo in viewport (Switch pigro), in render le istanze
    L.wind_use = False
    ls0, _ = at(1, lines, obj)
    check(at(1, lines, obj)[0] == at(13, lines, obj)[0], "senza vento le linee sono ferme")

    # ---- tempi
    L.wind_use = True
    L.density = 2.0
    for mode in ('LINES', 'LOD'):
        L.display_mode = mode
        bpy.context.scene.frame_set(1)
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        t0 = time.perf_counter()
        for f in range(2, 12):
            bpy.context.scene.frame_set(f)
        dt = (time.perf_counter() - t0) * 100.0
        n = len(instances(obj)) if mode == 'LOD' else len(lines(obj)[0])
        print("   %s: %d oggetti, %.1f ms per frame" % (mode, n, dt))

    print("\n==== %s (%d errori)" % ("SUCCESSO" if not FAIL else "ERRORI", len(FAIL)))
    for f in FAIL:
        print("   -", f)


if __name__ == "__main__":
    import traceback
    print("Blender", bpy.app.version_string)
    organic_scatter.register()
    try:
        run()
    except Exception:
        traceback.print_exc()
        FAIL.append("eccezione")
    sys.stdout.flush()
    if FAIL:
        sys.exit(1)
