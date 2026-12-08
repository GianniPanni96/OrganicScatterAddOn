"""blender -b --factory-startup --python tests/occlusion_test.py

Culling degli oggetti occlusi: colline della superficie e collezione di ostacoli.
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, nodes_builder as NB  # noqa: E402
from culling_frustum_test import instance_positions  # noqa: E402

UP = Vector((0.0, 0.0, 1.0))


def hidden(bvhs, p, cam, lift):
    q = p + UP * lift
    to_c = cam - q
    d = to_c.normalized()
    o = q + d * NB.OCC_EPS
    return any(b.ray_cast(o, d, to_c.length - NB.OCC_EPS)[0] is not None for b in bvhs)


def key(p):
    return (round(p.x, 3), round(p.y, 3), round(p.z, 3))


def run():
    sc, terrain, assets, cam = smoke_test.build_scene()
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
    t_bvh = BVHTree.FromObject(terrain, dg)
    camp = cam.matrix_world.translation.copy()

    L.occlusion_cull = True
    L.occlusion_viewport = True
    L.occlusion_margin = 0.3
    _, P = core.inst_params(obj, L, sc)
    hs = [v for k, v in P.items() if k.endswith("occh") and v > 0]
    hmin, hmax = min(hs), max(hs)
    m = L.occlusion_margin
    must_keep = [p for p in base if not hidden([t_bvh], p, camp, m)]
    must_go = [p for p in base if hidden([t_bvh], p, camp, hmax + m)]
    print("   istanze %d, base visibile %d, nascoste anche in cima %d, altezze %.2f-%.2f"
          % (len(base), len(must_keep), len(must_go), hmin, hmax))
    check(len(must_go) > 50 and len(must_keep) > 50, "scena di test con colline che nascondono oggetti")

    kept = instance_positions(obj)
    ks = {key(p) for p in kept}
    lost = sum(1 for p in must_keep if key(p) not in ks)
    stay = sum(1 for p in must_go if key(p) in ks)
    check(len(kept) < len(base), "culling attivo: %d -> %d" % (len(base), len(kept)))
    check(lost <= len(base) * 0.005, "non elimina oggetti con la base visibile (%d errori)" % lost)
    check(stay <= len(base) * 0.005, "elimina gli oggetti nascosti anche in cima (%d tenuti)" % stay)
    tall = [p for p in base if hidden([t_bvh], p, camp, m) and not hidden([t_bvh], p, camp, hmin + m)]
    check(all(key(p) in ks for p in tall), "tiene gli oggetti con la cima visibile (%d)" % len(tall))

    # parametri aggiornati in-place, un solo nodo superficie
    tree = obj.modifiers[NB.MOD_INST].node_group
    sig0, n0 = tree.get("os_sig"), len(tree.nodes)
    L.occlusion_margin = 50.0
    check(tree.get("os_sig") == sig0 and len(tree.nodes) == n0, "margine aggiornato senza ricostruire")
    check(len(instance_positions(obj)) == len(base), "margine grande: nessun culling")
    L.occlusion_margin = m
    surf_nodes = [n for n in tree.nodes if n.bl_idname == 'GeometryNodeObjectInfo'
                  and NB.sin(n, "Object").default_value == terrain]
    check(len(surf_nodes) == 1, "un solo nodo superficie (%d)" % len(surf_nodes))

    L.near_keep = 1000.0
    check(len(instance_positions(obj)) == len(base), "'Mantieni entro' protegge dal culling")
    L.near_keep = 0.0
    L.occlusion_viewport = False
    check(len(instance_positions(obj)) == len(base), "in viewport solo se richiesto")
    L.occlusion_viewport = True

    # ---- collezione di ostacoli: muro davanti alla camera, superficie esclusa
    wall_c = bpy.data.collections.new("Ostacoli")
    sc.collection.children.link(wall_c)
    me = bpy.data.meshes.new("Wall")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(me)
    bm.free()
    wall = bpy.data.objects.new("Wall", me)
    wall_c.objects.link(wall)
    wall.location = (-20.0, -20.0, 5.0)
    wall.rotation_euler = (0, 0, math.radians(-45))
    wall.scale = (14.0, 1.0, 30.0)
    L.occlusion_surface = False
    L.occlusion_collection = wall_c
    bpy.context.view_layer.update()
    w_bvh = BVHTree.FromPolygons([wall.matrix_world @ v.co for v in wall.data.vertices],
                                 [p.vertices for p in wall.data.polygons])
    behind = [p for p in base if hidden([w_bvh], p, camp, hmax + m)]
    free = [p for p in base if not hidden([w_bvh], p, camp, m)]
    kept = instance_positions(obj)
    ks = {key(p) for p in kept}
    check(len(behind) > 20, "oggetti dietro il muro: %d" % len(behind))
    check(sum(1 for p in behind if key(p) in ks) == 0, "elimina gli oggetti dietro il muro")
    bad = sum(1 for p in free if key(p) not in ks)
    check(bad == 0, "le colline non contano senza Superficie come ostacolo (%d di %d eliminati, tenuti %d)" % (bad, len(free), len(kept)))

    L.occlusion_surface = True
    both = len(instance_positions(obj))
    check(both < len(kept), "superficie + ostacoli: %d" % both)
    L.occlusion_cull = False
    check(len(instance_positions(obj)) == len(base), "disattivato: tutte le istanze")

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
