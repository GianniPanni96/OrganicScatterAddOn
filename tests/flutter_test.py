"""blender -b --factory-startup --python tests/flutter_test.py

Fremito della chioma: varianti delle mesh LOD (originali intatti), deformazione
limitata e ferma alla base, fasi diverse, push senza rebuild, pulizia.
"""
import math
import os
import sys
import time

import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, presets, nodes_builder as NB  # noqa: E402


def make_tree(col, name="Tree"):
    """Tronco (cilindro 0..2 m, 'Bark') + chioma (icosfera raggio 1.5 a z 3.5, 'Leaves')."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=0.15, radius2=0.12, depth=2.0)
    for v in bm.verts:
        v.co.z += 1.0
    ico = bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.5)
    for v in ico["verts"]:
        v.co.z += 3.5
    crown = set(ico["verts"])
    bm.to_mesh(me)
    bm.free()
    me.materials.append(bpy.data.materials.get("Bark") or bpy.data.materials.new("Bark"))
    me.materials.append(bpy.data.materials.get("Leaves") or bpy.data.materials.new("Leaves"))
    for p in me.polygons:
        p.material_index = 1 if all(me.vertices[i].co.z > 1.9 for i in p.vertices) else 0
    o = bpy.data.objects.new(name, me)
    col.objects.link(o)
    o.location.x = 300
    return o


def scene_with_trees():
    sc, terrain, _assets, cam = smoke_test.build_scene()
    sc.render.fps = 24
    col = bpy.data.collections.new("Trees")
    sc.collection.children.link(col)
    tree = make_tree(col)
    obj = core.create_layer(bpy.context, terrain, col)
    L = obj.os_layer
    L.density = 0.03
    L.display_mode = 'LOD'
    L.lod_count = 0
    for it in L.items:
        it.sink = 0.0
        it.wind_response = 1.0
        it.scale_min = it.scale_max = 1.0
    return sc, obj, tree


def variants(obj):
    uid = obj.os_layer.flutter_uid
    return sorted((o for o in bpy.data.objects if uid and o.get("os_flut_layer") == uid),
                  key=lambda o: o["os_flut_idx"])


def eval_co(o):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = o.evaluated_get(dg).data
    return [v.co.copy() for v in me.vertices]


def inst_objects(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    names = {}
    for i in dg.object_instances:
        if i.is_instance and i.parent and i.parent.original == obj:
            n = i.object.original.name
            names[n] = names.get(n, 0) + 1
    return names


def run():
    sc, obj, tree = scene_with_trees()
    L = obj.os_layer
    check(len(variants(obj)) == 0, "senza vento nessuna variante")

    presets.apply_wind_preset(obj, "BREEZE")
    check(L.flutter_use and abs(L.flutter_amount - 2.2) < 1e-6 and abs(L.flutter_frequency - 0.9) < 1e-6,
          "il preset Brezza imposta il fremito (2.2%, 0.9 Hz)")
    vs = variants(obj)
    check(len(vs) == 2 and all(v.data == tree.data for v in vs), "2 varianti che condividono la mesh: %s" % [v.name for v in vs])
    check(not any(m.name == core.FLUTTER_MOD for m in tree.modifiers), "l'originale non ha il modificatore")
    check(all(v.users_collection and v.users_collection[0].name == core.FLUTTER_COLLECTION for v in vs),
          "varianti nella collezione nascosta")
    names = inst_objects(obj)
    tot = sum(names.values())
    check(set(names) == {v.name for v in vs} and min(names.values()) > tot * 0.3,
          "le istanze usano tutte e due le varianti, a caso: %s" % names)

    rest = [v.co.copy() for v in tree.data.vertices]
    H = max(c.z for c in rest) - min(c.z for c in rest)
    A = L.flutter_amount / 100.0 * H
    sc.frame_set(1)
    a1, b1 = eval_co(vs[0]), eval_co(vs[1])
    sc.frame_set(13)
    a13 = eval_co(vs[0])
    d_time = [(p - q).length for p, q in zip(a1, a13)]
    d_rest = [(p - q).length for p, q in zip(a1, rest)]
    base = [d for d, c in zip(d_rest, rest) if c.z < 0.3]
    top = [d for d, c in zip(d_rest, rest) if c.z > 4.0]
    check(max(base) < A * 0.02, "base ferma (max %.4f m)" % max(base))
    check(A * 0.2 < max(top) <= A * 2.2, "cima mossa entro i limiti (%.3f m, ampiezza %.3f)" % (max(top), A))
    check(max(d_time) > A * 0.2, "si muove nel tempo (%.3f m tra frame 1 e 13)" % max(d_time))
    check(max((p - q).length for p, q in zip(a1, b1)) > A * 0.2, "le due varianti hanno fasi diverse")

    tree_ng = obj.modifiers[NB.MOD_INST].node_group
    sig0, n0 = tree_ng.get("os_sig"), len(tree_ng.nodes)
    t0 = time.perf_counter()
    L.flutter_amount = 6.6
    dt = time.perf_counter() - t0
    check(tree_ng.get("os_sig") == sig0 and len(tree_ng.nodes) == n0, "ampiezza: nessun rebuild (%.1f ms)" % (dt * 1000))
    sc.frame_set(1)
    a1b = eval_co(vs[0])
    top2 = max((p - q).length for p, q, c in zip(a1b, rest, rest) if c.z > 4.0)
    check(abs(top2 / max(top) - 3.0) < 0.05, "ampiezza x3 -> spostamento x%.2f" % (top2 / max(top)))
    L.flutter_frequency = 1.6
    L.flutter_size = 1.0
    check(tree_ng.get("os_sig") == sig0, "frequenza e dimensione rami: nessun rebuild")

    L.flutter_render_only = True
    sc.frame_set(7)
    vp = eval_co(variants(obj)[0])
    check(max((p - q).length for p, q in zip(vp, rest)) < 1e-6, "solo render: in viewport mesh ferma")
    L.flutter_render_only = False

    L.flutter_variants = 3
    vs = variants(obj)
    check(len(vs) == 3 and len(inst_objects(obj)) == 3, "3 varianti usate")
    L.flutter_variants = 1
    check(len(variants(obj)) == 1 and len(inst_objects(obj)) == 1, "1 variante, le altre eliminate")
    L.flutter_variants = 2

    it = L.items[0]
    it.wind_response = 0.0
    check(len(variants(obj)) == 0 and set(inst_objects(obj)) == {tree.name}, "risposta 0: nessuna variante, originale")
    it.wind_response = 1.0
    L.flutter_use = False
    check(len(variants(obj)) == 0, "fremito spento: varianti eliminate")
    L.flutter_use = True
    check(len(variants(obj)) == 2, "riacceso: 2 varianti")

    # LOD generati: varianti per ogni livello usato, originale e LOD intatti
    L.lod_count = 2
    L.lod_dist1, L.lod_dist2 = 15.0, 35.0
    with bpy.context.temp_override(scene=sc):
        bpy.ops.oscatter.generate_lods(scope='ALL')
    srcs = {o["os_flut_src"] for o in variants(obj)}
    check(len(variants(obj)) == 6 and srcs == {tree.name, it.lod1.name, it.lod2.name},
          "LOD0/1/2 con 2 varianti ciascuno: %s" % sorted(srcs))
    check(not any(m.name == core.FLUTTER_MOD for o in (it.lod1, it.lod2) for m in o.modifiers),
          "i LOD generati non hanno il modificatore")
    L.lod_dist1 = 0.0
    srcs = {o["os_flut_src"] for o in variants(obj)}
    check(len(variants(obj)) == 4 and srcs == {it.lod1.name, it.lod2.name},
          "LOD1 da 0 m: nessuna variante dell'originale (%s)" % sorted(srcs))
    L.lod_dist1 = 15.0
    check(len(variants(obj)) == 6, "LOD1 da 15 m: varianti dell'originale ricreate")

    # duplicato del layer: varianti proprie; rimozione: varianti eliminate
    bpy.context.view_layer.objects.active = obj
    S = sc.os_settings
    S.layer_index = [r.obj for r in S.layer_refs].index(obj)
    with bpy.context.temp_override(scene=sc):
        bpy.ops.oscatter.layer_duplicate()
    dup = core.active_layer(bpy.context)
    check(dup != obj and dup.os_layer.flutter_uid != L.flutter_uid and len(variants(dup)) == 6,
          "duplicato con uid e varianti propri")
    core.remove_layer(bpy.context, dup)
    check(len(variants(obj)) == 6 and not any(o.get("os_flut_layer") and o.get("os_flut_layer") not in
                                              (L.flutter_uid,) for o in bpy.data.objects),
          "rimozione del duplicato: restano solo le varianti del primo")

    t = []
    for f in range(1, 9):
        t0 = time.perf_counter()
        sc.frame_set(f)
        bpy.context.evaluated_depsgraph_get().update()
        t.append(time.perf_counter() - t0)
    print("  tempo per frame con fremito (6 varianti): %.1f ms" % (sum(t[2:]) / len(t[2:]) * 1000))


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
