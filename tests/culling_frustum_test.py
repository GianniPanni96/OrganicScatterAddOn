"""blender -b --factory-startup --python tests/culling_frustum_test.py

Culling dei versanti nascosti e geometria delle zone LOD (senza GPU).
"""
import math
import os
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, frustum  # noqa: E402


def instance_positions(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    return [inst.matrix_world.translation.copy() for inst in dg.object_instances
            if inst.is_instance and inst.parent and inst.parent.original == obj]


def run():
    sc, terrain, assets, cam = smoke_test.build_scene()
    # camera bassa dentro il terreno ondulato: molti versanti girati, molte colline piu' alte della camera
    cam.location = (-30.0, -30.0, 4.0)
    cam.rotation_euler = (math.radians(88), 0, math.radians(-45))
    obj = core.create_layer(bpy.context, terrain, assets)
    L = obj.os_layer
    L.density = 0.4
    L.display_mode = 'LOD'
    L.lod_count = 0
    L.near_keep = 0.0
    for it in L.items:
        it.sink = 0.0

    base = instance_positions(obj)
    dg = bpy.context.evaluated_depsgraph_get()
    bvh = BVHTree.FromObject(terrain, dg)
    camp = cam.matrix_world.translation

    def facing(p):
        _, n, _, _ = bvh.find_nearest(p)
        return n.dot((camp - p).normalized())

    tol = math.radians(15)
    lim = -math.sin(tol)
    expected_kept = [p for p in base if facing(p) >= lim]
    above = [p for p in expected_kept if p.z > camp.z]
    print("   istanze %d, attese visibili %d (di cui %d piu' alte della camera)" % (len(base), len(expected_kept), len(above)))
    check(len(above) > 50, "scena di test con oggetti visibili piu' alti della camera")

    L.backface_cull = True
    L.backface_tolerance = tol
    kept = instance_positions(obj)
    bad = [p for p in kept if facing(p) < lim - 0.02]
    check(0 < len(kept) < len(base), "culling attivo: %d -> %d" % (len(base), len(kept)))
    check(not bad, "nessun oggetto tenuto su versante nascosto (%d errori)" % len(bad))
    missing = abs(len(kept) - len(expected_kept))
    check(missing <= len(base) * 0.01, "elimina esattamente i versanti nascosti (atteso %d, tenuti %d)" % (len(expected_kept), len(kept)))
    check(sum(1 for p in kept if p.z > camp.z) >= len(above) * 0.99,
          "gli oggetti piu' alti della camera non vengono eliminati per l'altezza")

    L.backface_tolerance = math.radians(90)
    check(len(instance_positions(obj)) == len(base), "tolleranza 90 gradi: nessun culling")
    L.backface_tolerance = tol
    L.near_keep = 1000.0
    check(len(instance_positions(obj)) == len(base), "'Mantieni vicino' protegge dal culling")
    L.near_keep = 0.0
    L.backface_cull = False

    # ---- zone LOD
    L.lod_count = 2
    L.lod_dist1, L.lod_dist2 = 20.0, 50.0
    bands = frustum._bands(L)
    check([(round(a), round(b)) for a, b, _ in bands] == [(0, 20), (20, 50), (50, 62)], "bande LOD %s" % [(round(a), round(b)) for a, b, _ in bands])
    L.lod_count = 0
    check(frustum._bands(L) == [], "nessun LOD e nessun billboard: niente bande")
    tris, tcol, lines, lcol = frustum._geometry(cam, sc, [(0.0, 20.0, frustum.BAND_COLORS[0]), (20.0, 50.0, frustum.BAND_COLORS[1])])
    check(len(tris) % 3 == 0 and len(tris) == len(tcol) and len(lines) == len(lcol) and tris, "geometria frustum coerente")
    radial = [abs((p - camp).length - 20.0) for p in lines[:frustum.GRID * 8]]
    check(max(radial) < 1e-3, "soglie = distanza reale dalla camera (calotta sferica), errore %.5f" % max(radial))
    # punti della calotta dentro l'inquadratura
    inv = cam.matrix_world.inverted()
    sh, ax, ay = core.camera_frustum(cam, sc, 0.0)
    t = sh / cam.data.lens
    inside = all(abs((inv @ p).x / -(inv @ p).z) <= t * ax + 1e-4 and abs((inv @ p).y / -(inv @ p).z) <= t * ay + 1e-4
                 for p in tris[:600])
    check(inside, "frustum congruente con l'inquadratura della camera")

    # zone sul terreno
    import time
    L.lod_count = 2
    bands = frustum._bands(L)
    t0 = time.perf_counter()
    frustum.update_hits(L, sc, bpy.context.evaluated_depsgraph_get())
    dt = (time.perf_counter() - t0) * 1000
    hits = [h for row in frustum._hits for h in row if h is not None]
    check(len(hits) > 1000, "raggi sul terreno: %d colpi in %.0f ms" % (len(hits), dt))
    t0 = time.perf_counter()
    frustum.update_hits(L, sc, bpy.context.evaluated_depsgraph_get())
    check((time.perf_counter() - t0) * 1000 < 5, "cache: nessun ricalcolo se camera e superficie non cambiano")
    on_surface = max(bvh.find_nearest(h[0])[3] for h in hits[::25])
    check(on_surface < 0.5, "punti appoggiati sul terreno (scarto max %.3f m)" % on_surface)
    gt, gc = frustum._terrain_geometry(bands)
    wrong = sum(1 for p, c in zip(gt, gc) if frustum._zone_color((p - camp).length, bands) != c
                and abs((p - camp).length - 20.0) > 0.5 and abs((p - camp).length - 50.0) > 0.5)
    check(gt and wrong == 0, "terreno colorato per zona LOD (%d triangoli, %d errori)" % (len(gt) // 3, wrong))

    # note_change: timer di ridisegno avviato e fermato
    frustum.note_change(obj)
    check(bpy.app.timers.is_registered(frustum._tick), "timer di ridisegno avviato")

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
