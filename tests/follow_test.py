"""blender -b --factory-startup --python tests/follow_test.py

Distribuzione congelata + terreno con displacement animato: le istanze devono
restare sulla superficie deformata, nello stesso punto, senza ridistribuire.
"""
import os
import sys
import time

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core  # noqa: E402
from organic_scatter import nodes_builder as NB  # noqa: E402


def instances(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    out = []
    for inst in dg.object_instances:
        if inst.is_instance and inst.parent and inst.parent.original == obj:
            m = inst.matrix_world
            out.append((inst.object.original.name, m.translation.copy(), (m.to_3x3() @ Vector((0, 0, 1))).normalized()))
    return out


def surface_error(terrain, inst):
    dg = bpy.context.evaluated_depsgraph_get()
    bvh = BVHTree.FromObject(terrain, dg)
    dmax, nmin = 0.0, 1.0
    for name, p, z in inst:
        loc, nrm, _, d = bvh.find_nearest(p)
        dmax = max(dmax, d)
        if name.startswith("Rock_B"):  # align_normal = 1
            nmin = min(nmin, z.dot(nrm))
    return dmax, nmin


def run():
    sc, terrain, assets, cam = smoke_test.build_scene()
    sc.frame_start, sc.frame_end = 1, 60

    # displacement animato (texture Clouds, intensita' 0 -> 6)
    tex = bpy.data.textures.new("clouds", 'CLOUDS')
    tex.noise_scale = 8.0
    disp = terrain.modifiers.new("Disp", 'DISPLACE')
    disp.texture = tex
    disp.direction = 'Z'
    disp.mid_level = 0.0
    disp.strength = 0.0
    disp.keyframe_insert("strength", frame=1)
    disp.strength = 6.0
    disp.keyframe_insert("strength", frame=40)

    obj = core.create_layer(bpy.context, terrain, assets)
    L = obj.os_layer
    L.density = 0.3
    L.display_mode = 'LOD'
    L.lod_count = 0  # un solo livello: ordine delle istanze stabile per il confronto
    for it in L.items:
        it.sink = 0.0
        it.tilt = 0.0
        it.align_normal = 1.0 if it.obj.name == "Rock_B" else 0.0

    sc.frame_set(1)
    n = core.freeze(bpy.context, obj)
    check(L.frozen and L.anchored, "congelato e agganciato (%d punti)" % n)
    check(terrain.add_rest_position_attribute, "Rest Position attivata sulla superficie")
    check(core.is_following(L), "aggancio attivo")
    tree = obj.modifiers[NB.MOD_INST].node_group
    check(any(nd.bl_idname == 'GeometryNodeSampleNearestSurface' for nd in tree.nodes), "nodi di aggancio nell'albero")

    a = instances(obj)
    sc.frame_set(40)
    t = time.perf_counter()
    b = instances(obj)
    dt = (time.perf_counter() - t) * 1000
    check(len(a) == len(b) and len(a) > 100, "stesso numero di istanze dopo la deformazione (%d)" % len(b))
    check([x[0] for x in a] == [x[0] for x in b], "stessi oggetti negli stessi punti (nessuna ridistribuzione)")
    dz = sum(abs(q[1].z - p[1].z) for p, q in zip(a, b)) / len(a)
    check(dz > 0.5, "le istanze si sono mosse col terreno (dz medio %.2f m)" % dz)
    dxy = max((Vector((q[1].x - p[1].x, q[1].y - p[1].y))).length for p, q in zip(a, b))
    check(dxy < 1e-3, "nessuno scivolamento laterale (displacement verticale): %.5f m" % dxy)
    dmax, nmin = surface_error(terrain, b)
    check(dmax < 2e-3, "istanze sulla superficie deformata (errore max %.5f m)" % dmax)
    check(nmin > 0.9, "rocce allineate alla nuova normale (dot min %.3f)" % nmin)
    print("   valutazione frame 40 con aggancio: %.1f ms" % dt)

    # senza aggancio i punti restano dove erano
    L.follow_surface = False
    c = instances(obj)
    dmax2, _ = surface_error(terrain, c)
    check(dmax2 > 0.5, "aggancio disattivato: istanze staccate (%.2f m)" % dmax2)
    L.follow_surface = True

    # salva / riapri a un altro frame
    path = os.path.join(bpy.app.tempdir, "os_follow.blend")
    name = obj.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    sc = bpy.context.scene
    obj = bpy.data.objects[name]
    terrain = bpy.data.objects["Terrain"]
    sc.frame_set(25)
    d = instances(obj)
    dmax3, _ = surface_error(terrain, d)
    check(len(d) == len(a) and dmax3 < 2e-3, "dopo riapertura, frame 25: ancora agganciate (%.5f m)" % dmax3)

    # sblocca: torna live
    core.unfreeze(bpy.context, obj)
    check(not obj.os_layer.frozen and not obj.os_layer.anchored and len(instances(obj)) > 0, "sblocca")

    # icona nell'elenco dei layer: congela/sblocca un layer anche se non e' quello attivo
    S = sc.os_settings
    other = core.create_layer(bpy.context, terrain, bpy.data.collections["Assets"])
    S.layer_index = [r.obj for r in S.layer_refs].index(other)
    bpy.ops.oscatter.freeze(layer=obj.name)
    check(obj.os_layer.frozen and not other.os_layer.frozen, "icona elenco: congela un layer non attivo")
    bpy.ops.oscatter.freeze(layer=obj.name)
    check(not obj.os_layer.frozen, "icona elenco: lo sblocca")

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
