"""Test headless:  blender -b --factory-startup --python tests/smoke_test.py

Crea una scena di prova, un layer di scatter, genera i LOD e verifica le
istanze valutate in tutte le modalita'.
"""
import math
import os
import re
import sys
import traceback
from collections import Counter

import bpy
import bmesh

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_PARENT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, PKG_PARENT)

import organic_scatter  # noqa: E402
from organic_scatter import core, presets  # noqa: E402
from organic_scatter import nodes_builder as NB  # noqa: E402

FAIL = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAIL.append(msg)


def counts(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    c = Counter()
    for inst in dg.object_instances:
        if inst.is_instance and inst.parent and inst.parent.original == obj:
            o = inst.object.original
            c[o.name if o is not obj else "<geom>"] += 1
    return c


def build_scene(reset=True):
    if reset:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    else:
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o, do_unlink=True)
    sc = bpy.context.scene
    # terreno ondulato 80x80
    me = bpy.data.meshes.new("Terrain")
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=60, y_segments=60, size=40)
    for v in bm.verts:
        x, y = v.co.x, v.co.y
        v.co.z = 6 * math.sin(x / 9.0) * math.cos(y / 11.0) + 0.08 * x
    bm.to_mesh(me)
    bm.free()
    terrain = bpy.data.objects.new("Terrain", me)
    sc.collection.objects.link(terrain)
    vg = terrain.vertex_groups.new(name="paint")
    vg.add([v.index for v in me.vertices if v.co.x > 0], 1.0, 'REPLACE')

    assets = bpy.data.collections.new("Assets")
    sc.collection.children.link(assets)
    for name, fn in (("Tree_A", lambda b: bmesh.ops.create_icosphere(b, subdivisions=4, radius=1.0)),
                     ("Rock_B", lambda b: bmesh.ops.create_cube(b, size=1.0)),
                     ("Grass_C", lambda b: bmesh.ops.create_cone(b, cap_ends=True, segments=48, radius1=0.3, radius2=0, depth=1.0))):
        m = bpy.data.meshes.new(name)
        b = bmesh.new()
        fn(b)
        if name == "Rock_B":
            bmesh.ops.subdivide_edges(b, edges=b.edges[:], cuts=6, use_grid_fill=True)
        b.to_mesh(m)
        b.free()
        o = bpy.data.objects.new(name, m)
        assets.objects.link(o)
        o.location.x = 200

    cam_data = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cam_data)
    sc.collection.objects.link(cam)
    cam.location = (-38, -38, 10)
    cam.rotation_euler = (math.radians(80), 0, math.radians(-45))
    sc.camera = cam
    return sc, terrain, assets, cam


def icons_used():
    """Verifica che tutte le icone usate nel codice esistano in questa versione."""
    valid = set(bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys())
    bad = set()
    pkg = os.path.dirname(organic_scatter.__file__)
    for fn in os.listdir(pkg):
        if fn.endswith(".py"):
            src = open(os.path.join(pkg, fn), encoding="utf-8").read()
            for m in re.finditer(r"icon='([A-Z0-9_]+)'", src):
                if m.group(1) not in valid:
                    bad.add(m.group(1))
            for m in re.finditer(r"'([A-Z][A-Z0-9_]+)'\s*[,)]\s*(?:\d+\s*\)|\{)", src):
                pass
    # icone nelle tuple degli enum / preset
    from organic_scatter.props import DISPLAY_MODES
    cand = [m[3] for m in DISPLAY_MODES] + [v[2] for v in presets.TRANSFORM_PRESETS.values()]
    for L in (bpy.types.Object.bl_rna.properties["os_layer"].fixed_type.bl_rna.properties,):
        for p in L:
            if p.type == 'ENUM':
                cand += [e.icon for e in p.enum_items if e.icon != 'NONE']
    for c in cand:
        if c not in valid:
            bad.add(c)
    return bad


def main():
    print("Blender", bpy.app.version_string)
    organic_scatter.register()
    try:
        run()
    finally:
        organic_scatter.unregister()


def run():
    sc, terrain, assets, cam = build_scene()
    ctx = bpy.context

    bad = icons_used()
    check(not bad, "icone valide %s" % (sorted(bad) if bad else ""))
    check(len(presets.density_enum_items()) == len(presets.DENSITY_PRESETS), "enum preset densita'")
    if presets._pcoll is not None:
        pv = presets._pcoll.get("CLUMPED_FOREST")
        check(pv is not None and tuple(pv.image_size) == (presets.THUMB, presets.THUMB), "miniatura preset generata")

    obj = core.create_layer(ctx, terrain, assets)
    L = obj.os_layer
    check(len(L.items) == 3, "3 oggetti sincronizzati dalla collezione")
    tags = {it.obj.name: (it.align_normal, it.tilt) for it in L.items}
    check(tags["Rock_B"][0] == 1.0, "auto-preset 'Rocce' riconosciuto dal nome")
    with core.suspended():
        L.density = 0.5
        L.min_distance = 0.5
    core.update_layer(obj)
    c = counts(obj)
    total0 = sum(c.values())
    print("   default HYBRID senza LOD:", dict(c))
    check(total0 > 500, "istanze generate (%d)" % total0)

    # ---- LOD + proxy
    r = bpy.ops.oscatter.generate_lods(scope='ALL')
    check(r == {'FINISHED'}, "operatore genera LOD")
    for it in L.items:
        print("   ", it.obj.name, [getattr(it, "lod%d" % k).name if getattr(it, "lod%d" % k) else None for k in (1, 2, 3)],
              it.proxy.name if it.proxy else None,
              [len(getattr(it, "lod%d" % k).data.polygons) for k in (1, 2) if getattr(it, "lod%d" % k)],
              len(it.proxy.data.polygons) if it.proxy else None)
    tree_item = next(it for it in L.items if it.obj.name == "Tree_A")
    check(tree_item.lod1 is not None and len(tree_item.lod1.data.polygons) < len(tree_item.obj.data.polygons),
          "LOD1 decimato")
    check(tree_item.proxy is not None and len(tree_item.proxy.data.polygons) <= 40, "proxy low-poly")

    # ---- modalita' LOD (come render)
    L.display_mode = 'LOD'
    c = counts(obj)
    print("   LOD:", dict(c))
    check(c.get("Tree_A", 0) > 0 and c.get("Tree_A_LOD1", 0) > 0 and c.get("Tree_A_LOD2", 0) > 0,
          "LOD0/1/2 presenti in base alla distanza")
    check(sum(c.values()) == total0, "stesso numero di istanze in modalita' LOD")

    L.display_mode = 'PROXY'
    c = counts(obj)
    print("   PROXY:", dict(c))
    check(set(k for k in c) <= {"Tree_A_PROXY", "Rock_B_PROXY", "Grass_C_PROXY"} and sum(c.values()) == total0,
          "solo placeholder")

    L.display_mode = 'HYBRID'
    L.hybrid_range = 30
    c = counts(obj)
    print("   HYBRID:", dict(c))
    check(c.get("Tree_A_PROXY", 0) > 0 and c.get("Tree_A", 0) > 0, "ibrido: reali vicino + proxy lontano")

    L.display_mode = 'POINTS'
    c = counts(obj)
    print("   POINTS:", dict(c))
    check(c.get("<geom>", 0) <= 1 and sum(v for k, v in c.items() if k != "<geom>") == 0,
          "modalita' punti: solo nuvola di punti, nessuna istanza")
    L.display_mode = 'LOD'

    L.viewport_pct = 25
    c = counts(obj)
    check(0.15 * total0 < sum(c.values()) < 0.35 * total0, "viewport 25%% (%d/%d)" % (sum(c.values()), total0))
    L.viewport_pct = 100

    # ---- frustum culling (in viewport)
    L.frustum_cull = True
    L.frustum_viewport = True
    L.near_keep = 0
    L.frustum_pad = 0
    c = counts(obj)
    print("   frustum:", sum(c.values()))
    check(0 < sum(c.values()) < total0 * 0.8, "frustum culling riduce le istanze")
    cam.data.lens = 100  # driver focale
    c2 = counts(obj)
    check(sum(c2.values()) < sum(c.values()), "driver focale: zoom riduce il frustum (%d -> %d)" % (sum(c.values()), sum(c2.values())))
    cam.data.lens = 50
    L.frustum_cull = False
    L.use_far_cull = True
    L.far_distance = 40
    c = counts(obj)
    check(sum(c.values()) < total0, "culling per distanza")
    L.use_far_cull = False

    # ---- preset di densita' + maschere
    base = sum(counts(obj).values())
    cu = bpy.data.curves.new("River", 'CURVE')
    sp = cu.splines.new('POLY')
    sp.points.add(2)
    for i, p in enumerate(sp.points):
        p.co = (-40 + i * 40, 5 * i, 0, 1)
    river = bpy.data.objects.new("River", cu)
    sc.collection.objects.link(river)
    for pid, name, desc, vals in presets.DENSITY_PRESETS:
        try:
            L.density_preset = pid
            if pid in ("RIPARIAN", "PATH_CLEAR"):
                L.prox_object = river
            n = sum(counts(obj).values())
            print("   preset %-15s -> %6d" % (pid, n))
            check(n > 0, "preset %s produce istanze" % pid)
        except Exception:
            traceback.print_exc()
            check(False, "preset %s" % pid)
    L.prox_object = None
    L.density_preset = 'UNIFORM'
    L.attr_use = True
    L.attr_name = "paint"
    n = sum(counts(obj).values())
    check(0.3 * base < n < 0.7 * base, "maschera dipinta: meta' terreno (%d/%d)" % (n, base))
    L.attr_invert = True
    n2 = sum(counts(obj).values())
    check(abs(n + n2 - base) < base * 0.1, "maschera invertita complementare")
    L.attr_use = False

    # ---- pesi / disattivazione oggetti
    for it in L.items:
        it.weight = 0 if it.obj.name != "Rock_B" else 1
    c = counts(obj)
    check(all(k.startswith("Rock_B") for k in c), "pesi: solo Rock_B")
    for it in L.items:
        it.weight = 1

    # ---- push veloce: lo slider non ricostruisce l'albero
    tree = obj.modifiers[NB.MOD_INST].node_group
    n_nodes = len(tree.nodes)
    sig = tree["os_sig"]
    L.items[0].scale_max = 2.0
    check(tree["os_sig"] == sig and len(tree.nodes) == n_nodes, "update in-place senza rebuild")

    # ---- anteprima densita'
    L.preview_density = True
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    check(len(me.polygons) > 0 and "os_density" in me.attributes, "anteprima densita' sulla superficie")
    ev.to_mesh_clear()
    L.preview_density = False

    # ---- congela / sblocca
    before = sum(counts(obj).values())
    n = core.freeze(ctx, obj)
    check(n and n > 0 and L.frozen, "congela distribuzione (%s punti)" % n)
    check(sum(counts(obj).values()) == before, "istanze identiche dopo il congelamento")
    cam.location.x += 5
    check(sum(counts(obj).values()) == before, "camera mossa con distribuzione congelata")
    core.unfreeze(ctx, obj)
    check(not L.frozen and sum(counts(obj).values()) == before, "sblocca")

    # ---- collezione sorgente esclusa dal view layer
    lc = core.find_layer_collection(ctx.view_layer.layer_collection, assets)
    lc.exclude = True
    c = counts(obj)
    check(sum(c.values()) == before, "sorgenti escluse dal view layer ancora istanziate")

    # ---- duplicazione: alberi indipendenti
    r = bpy.ops.oscatter.layer_duplicate()
    S = sc.os_settings
    check(len(S.layer_refs) == 2, "layer duplicato")
    dup = S.layer_refs[S.layer_index].obj
    check(dup.modifiers[NB.MOD_INST].node_group != obj.modifiers[NB.MOD_INST].node_group, "alberi non condivisi")

    # ---- rimozione layer
    bpy.ops.oscatter.layer_remove()
    check(len(S.layer_refs) == 1, "layer rimosso")

    # ---- salvataggio / ricarica
    path = os.path.join(bpy.app.tempdir, "os_test.blend")
    name = obj.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    obj = bpy.data.objects[name]
    check(sum(counts(obj).values()) > 0, "file salvato e riaperto")

    print("\n==== %s (%d errori)" % ("SUCCESSO" if not FAIL else "ERRORI", len(FAIL)))
    for f in FAIL:
        print("   -", f)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        FAIL.append("eccezione")
    sys.stdout.flush()
    if FAIL:
        sys.exit(1)
