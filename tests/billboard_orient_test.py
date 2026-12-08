"""blender -b --factory-startup --python tests/billboard_orient_test.py

Orientamento dei billboard (Z del mondo / normale, faccia verso la camera),
billboard assegnati a mano con rotazione d'oggetto, "Solo billboard" e LOD
generati da una sorgente ruotata.
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, lods  # noqa: E402


def instances(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    return [(i.object.original.name, i.matrix_world.copy()) for i in dg.object_instances
            if i.is_instance and i.parent and i.parent.original == obj]


def axis(m, v):
    return (m.to_3x3() @ Vector(v)).normalized()


def run():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    # pendio inclinato di 35 gradi
    me = bpy.data.meshes.new("Slope")
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=8, y_segments=8, size=10)
    bm.to_mesh(me)
    bm.free()
    slope = bpy.data.objects.new("Slope", me)
    slope.rotation_euler = (math.radians(35), 0, 0)
    sc.collection.objects.link(slope)
    bpy.context.view_layer.update()
    normal = axis(slope.matrix_world, (0, 0, 1))

    assets = bpy.data.collections.new("Assets")
    sc.collection.children.link(assets)
    # piano d'erba come quello dell'utente: mesh distesa in XY, oggetto ruotato 90 gradi su X
    gm = bpy.data.meshes.new("GrassCard")
    gm.from_pydata([(-.5, -.5, 0), (.5, -.5, 0), (.5, .5, 0), (-.5, .5, 0)], [], [(0, 1, 2, 3)])
    grass = bpy.data.objects.new("GrassCard", gm)
    grass.rotation_euler = (math.radians(90), 0, 0)
    assets.objects.link(grass)
    grass.location = (500, 0, 0)

    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    cam.location = (0, -40, 25)
    cam.rotation_euler = (math.radians(60), 0, 0)
    sc.collection.objects.link(cam)
    sc.camera = cam
    camp = cam.location

    obj = core.create_layer(bpy.context, slope, assets)
    L = obj.os_layer
    L.density = 1.0
    L.display_mode = 'LOD'
    L.lod_count = 0
    it = L.items[0]
    it.align_normal, it.tilt, it.rot_z, it.sink = 0.0, 0.0, 0.0, 0.0
    it.billboard = grass
    it.billboard_only = True

    # --- asse = Z del mondo
    it.bb_up = 0.0
    inst = instances(obj)
    check(len(inst) > 20, "istanze billboard (%d)" % len(inst))
    face = [axis(m, (0, 0, 1)) for _, m in inst]   # normale della mesh -> faccia del piano
    up = [axis(m, (0, 1, 0)) for _, m in inst]     # alto della texture
    tc = [Vector(((camp - m.translation).x, (camp - m.translation).y, 0)).normalized() for _, m in inst]
    check(min(u.z for u in up) > 0.999, "Z del mondo: billboard verticali (min %.4f)" % min(u.z for u in up))
    check(min(f.dot(t) for f, t in zip(face, tc)) > 0.999, "faccia verso la camera (dot min %.4f)" % min(f.dot(t) for f, t in zip(face, tc)))

    # --- asse = normale della superficie
    it.bb_up = 1.0
    inst = instances(obj)
    up = [axis(m, (0, 1, 0)) for _, m in inst]
    face = [axis(m, (0, 0, 1)) for _, m in inst]
    check(min(u.dot(normal) for u in up) > 0.999, "asse = normale del pendio (min %.4f)" % min(u.dot(normal) for u in up))
    best = []
    for (_, m), f in zip(inst, face):
        v = camp - m.translation
        v = (v - normal * v.dot(normal)).normalized()
        best.append(f.dot(v))
    check(min(best) > 0.999, "ruota attorno alla normale verso la camera (dot min %.4f)" % min(best))

    # --- senza "Solo billboard", vicino alla camera: LOD0 con la rotazione dell'oggetto
    it.bb_up = 0.0
    it.billboard_only = False
    L.bb_distance = 1000.0
    inst = instances(obj)
    up = [axis(m, (0, 1, 0)) for _, m in inst]
    check(inst and min(u.z for u in up) > 0.999, "LOD0 rispetta la rotazione dell'oggetto: piano in piedi")
    it.billboard_only = True

    # --- LOD generati da una sorgente ruotata seguono la sorgente
    cm = bpy.data.meshes.new("Tall")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=0.5, radius2=0.1, depth=3.0,
                          matrix=Matrix.Translation((0, 0, 1.5)) @ Matrix.Rotation(math.radians(-90), 4, 'X'))
    bm.to_mesh(cm)
    bm.free()
    tall = bpy.data.objects.new("Tall", cm)   # mesh distesa lungo Y, oggetto ruotato per metterla in piedi
    tall.rotation_euler = (math.radians(90), 0, 0)
    assets.objects.link(tall)
    core.sync_items(obj)
    t_it = next(i for i in L.items if i.obj == tall)
    t_it.align_normal, t_it.tilt, t_it.rot_z, t_it.sink = 0.0, 0.0, 0.0, 0.0
    L.lod_count = 1
    L.lod_dist1 = 46.0
    lods.generate_item(bpy.context, L, t_it)
    core.update_layer(obj)
    inst = [(n, m) for n, m in instances(obj) if n.startswith("Tall")]
    names = {n for n, _ in inst}
    zs = [axis(m, (0, 1, 0)).z for _, m in inst]  # asse lungo del cono nella mesh: +Y
    check({"Tall", "Tall_LOD1"} <= names, "LOD0 e LOD1 presenti %s" % sorted(names))
    check(min(zs) > 0.999, "LOD generati orientati come la sorgente ruotata (min %.4f)" % min(zs))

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
