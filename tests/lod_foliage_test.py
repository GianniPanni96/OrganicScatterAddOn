"""blender -b --factory-startup --python tests/lod_foliage_test.py

LOD di un albero sintetico: tronco + tanti rametti separati + card di foglie
con alpha. Le foglie non devono sparire, i rametti devono ridursi, la chioma
deve restare della stessa dimensione.
"""
import math
import os
import random
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, lods  # noqa: E402


def leaf_material():
    m = bpy.data.materials.new("leaf")
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    tex = nt.nodes.new('ShaderNodeTexImage')
    tex.image = bpy.data.images.new("leaf_img", 8, 8, alpha=True)
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    return m


def make_tree():
    rnd = random.Random(3)
    bm = bmesh.new()
    # tronco (materiale 0)
    bmesh.ops.create_cone(bm, cap_ends=False, segments=24, radius1=0.4, radius2=0.25, depth=6.0,
                          matrix=Matrix.Translation((0, 0, 3)))
    for f in bm.faces:
        f.material_index = 0
    n_trunk = len(bm.faces)
    # rametti separati (materiale 1): 600 tubi aperti da 8 facce
    for i in range(600):
        c = Vector((rnd.uniform(-2, 2), rnd.uniform(-2, 2), rnd.uniform(4, 8)))
        m = Matrix.Translation(c) @ Matrix.Rotation(rnd.uniform(0, 3), 4, 'X')
        res = bmesh.ops.create_cone(bm, cap_ends=False, segments=8, radius1=0.03, radius2=0.02, depth=0.6, matrix=m)
        for f in {f for v in res["verts"] for f in v.link_faces}:
            f.material_index = 1
    # card di foglie (materiale 2): 3000 quad separati
    for i in range(3000):
        c = Vector((rnd.uniform(-2.5, 2.5), rnd.uniform(-2.5, 2.5), rnd.uniform(4, 9)))
        r = Matrix.Rotation(rnd.uniform(0, 6.28), 3, 'Z') @ Matrix.Rotation(rnd.uniform(0, 6.28), 3, 'X')
        vs = [bm.verts.new(c + r @ Vector(p)) for p in ((-.1, 0, -.1), (.1, 0, -.1), (.1, 0, .1), (-.1, 0, .1))]
        f = bm.faces.new(vs)
        f.material_index = 2
    me = bpy.data.meshes.new("SynthTree")
    bm.to_mesh(me)
    bm.free()
    me.uv_layers.new(name="UVMap")
    for mat in (bpy.data.materials.new("bark"), bpy.data.materials.new("twig"), leaf_material()):
        me.materials.append(mat)
    return me, n_trunk


def per_mat(me):
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", mi)
    return np.bincount(mi, minlength=3)


def run():
    sc, terrain, assets, cam = smoke_test.build_scene()
    for o in list(assets.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    me, n_trunk = make_tree()
    tree = bpy.data.objects.new("SynthTree", me)
    assets.objects.link(tree)
    obj = core.create_layer(bpy.context, terrain, assets)
    L = obj.os_layer
    L.lod_count = 2
    L.lod_ratio1, L.lod_ratio2 = 40.0, 12.0
    it = L.items[0]

    check(lods.foliage_material_indices(me) == {2}, "materiale foglie riconosciuto (alpha da texture)")
    base = per_mat(me)
    print("   " + lods.generate_item(bpy.context, L, it))
    l1, l2 = per_mat(it.lod1.data), per_mat(it.lod2.data)
    print("   per materiale  orig %s  LOD1 %s  LOD2 %s" % (base.tolist(), l1.tolist(), l2.tolist()))
    check(l1[2] > 0 and l2[2] > 0, "le foglie restano nei LOD")
    check(l2[2] <= l1[2] <= base[2], "foglie sfoltite progressivamente")
    check(abs(l1[1] / base[1] - 0.40) < 0.08 and abs(l2[1] / base[1] - 0.12) < 0.05,
          "rametti ridotti secondo la percentuale (%.0f%%, %.0f%%)" % (100 * l1[1] / base[1], 100 * l2[1] / base[1]))
    check(it.proxy.data.materials[0].name == "leaf", "placeholder con il materiale prevalente (%s)" % it.proxy.data.materials[0].name)

    def bounds(m):
        co = np.empty(len(m.vertices) * 3, np.float32)
        m.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        return co.min(0), co.max(0)
    b0, b2 = bounds(me), bounds(it.lod2.data)
    check(np.abs(b0[0] - b2[0]).max() < 0.4 and np.abs(b0[1] - b2[1]).max() < 0.4, "chioma della stessa dimensione")
    check("UVMap" in it.lod2.data.uv_layers, "UV conservate")

    L.lod_foliage = False
    lods.generate_item(bpy.context, L, it)
    print("   senza opzione: LOD1 %s" % per_mat(it.lod1.data).tolist())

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
