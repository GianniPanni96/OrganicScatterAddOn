"""blender -b --factory-startup --python tests/surface_test.py

Superficie come collezione di oggetti, cambio superficie a posteriori,
congelamento con oggetti animati diversamente, separazione tra scene.
"""
import os
import sys

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, props  # noqa: E402


def plane(name, loc, size):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=10, y_segments=10, size=size / 2)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    o.location = loc
    bpy.context.scene.collection.objects.link(o)
    return o


def positions(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    return [i.matrix_world.translation.copy() for i in dg.object_instances
            if i.is_instance and i.parent and i.parent.original == obj]


def on(p, o, tol=0.05):
    lo = o.matrix_world @ Vector((-o.dimensions.x / 2, -o.dimensions.y / 2, 0))
    hi = o.matrix_world @ Vector((o.dimensions.x / 2, o.dimensions.y / 2, 0))
    return lo.x - tol <= p.x <= hi.x + tol and lo.y - tol <= p.y <= hi.y + tol


def run():
    sc, terrain, assets, cam = smoke_test.build_scene()
    bpy.data.objects.remove(terrain, do_unlink=True)
    A = plane("PianoA", (-30, 0, 0), 20)
    B = plane("PianoB", (0, 0, 0), 20)
    C = plane("PianoC", (30, 0, 0), 10)
    for it in assets.objects:
        it.location = (500, 0, 0)

    surf = core.surface_collection_from([A, B, C], "OS Superficie - test")
    check(not core.collection_scenes(surf) and surf.use_fake_user, "collezione superficie non collegata alla scena, con fake user")
    obj = core.create_layer(bpy.context, None, assets, surface_collection=surf)
    L = obj.os_layer
    L.density = 2.0
    L.min_distance = 0.2
    L.display_mode = 'LOD'
    L.lod_count = 0
    for it in L.items:
        it.sink = 0.0
    pts = positions(obj)
    na, nb, nc = (sum(on(p, o) for p in pts) for o in (A, B, C))
    print("   istanze A %d  B %d  C %d  (totale %d)" % (na, nb, nc, len(pts)))
    check(na + nb + nc == len(pts) > 0, "tutte le istanze sui tre piani")
    check(abs(na / nb - 1) < 0.25 and abs(nc / nb - 0.25) < 0.1, "densita' proporzionale all'area di ogni piano")
    area, z0, z1 = core.layer_surface_stats(L)
    check(abs(area - 900.0) < 1.0, "area totale della collezione (%.0f m2)" % area)

    # cambio superficie a posteriori
    L.surface_mode = 'OBJECT'
    L.surface = B
    pts = positions(obj)
    check(pts and all(on(p, B) for p in pts), "superficie cambiata: solo sul piano B (%d)" % len(pts))
    for o in bpy.context.selected_objects:
        o.select_set(False)
    A.select_set(True)
    C.select_set(True)
    r = bpy.ops.oscatter.surface_from_selected()
    pts = positions(obj)
    check(r == {'FINISHED'} and L.surface_mode == 'COLLECTION' and pts
          and all(on(p, A) or on(p, C) for p in pts) and any(on(p, A) for p in pts) and any(on(p, C) for p in pts),
          "'Usa selezionati' con due oggetti: collezione A+C")
    A.select_set(False)
    r = bpy.ops.oscatter.surface_from_selected()
    pts = positions(obj)
    check(L.surface_mode == 'OBJECT' and L.surface == C and pts and all(on(p, C) for p in pts),
          "'Usa selezionati' con un oggetto: superficie singola")

    check(not props._poll_surface_coll(None, core.scatter_collection(sc)), "collezione con layer di scatter esclusa")

    # congelamento con oggetti animati in modo diverso (stessa posizione di riposo!)
    L.surface_collection = surf
    L.surface_mode = 'COLLECTION'
    for o, h in ((A, 3.0), (B, -2.0), (C, 5.0)):
        d = o.modifiers.new("Disp", 'DISPLACE')
        d.direction = 'Z'
        d.mid_level = 0.0
        d.strength = 0.0
        d.keyframe_insert("strength", frame=1)
        d.strength = h
        d.keyframe_insert("strength", frame=20)
    sc.frame_set(1)
    before = positions(obj)
    n = core.freeze(bpy.context, obj)
    check(L.anchored and core.is_following(L), "congelato e agganciato su collezione (%d punti)" % n)
    sc.frame_set(20)
    after = positions(obj)
    want = {"A": 3.0, "B": -2.0, "C": 5.0}
    bad = 0
    for p0, p1 in zip(before, after):
        o = A if on(p0, A) else B if on(p0, B) else C
        bad += int(abs(p1.z - want[o.name[-1]]) > 1e-3 or (Vector((p1.x - p0.x, p1.y - p0.y))).length > 1e-3)
    check(len(before) == len(after) and bad == 0,
          "ogni istanza segue il proprio oggetto animato (%d errori su %d)" % (bad, len(after)))
    core.unfreeze(bpy.context, obj)

    # separazione tra scene
    col_a = core.scatter_collection(sc)
    sc2 = bpy.data.scenes.new("Scena2")
    sc2.collection.objects.link(B)
    sc2.collection.children.link(assets)
    obj2 = core.create_layer(bpy.context, B, assets, scene=sc2)
    col_b = core.scatter_collection(sc2)
    check(col_a != col_b and core.collection_scenes(col_a) == [sc] and core.collection_scenes(col_b) == [sc2],
          "una collezione di scatter per scena (%s / %s)" % (col_a.name, col_b.name))
    check(obj.name not in sc2.objects and obj2.name not in sc.objects, "gli scatter non passano da una scena all'altra")
    core.sync_refs(sc)
    core.sync_refs(sc2)
    check([r.obj for r in sc.os_settings.layer_refs] == [obj] and [r.obj for r in sc2.os_settings.layer_refs] == [obj2],
          "lista layer separata per scena")

    # layer disattivato in viewport: non va valutato (niente puntatori ID alla sua collezione)
    def in_dg(o):
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        return any(i.original == o for i in dg.ids if isinstance(i, bpy.types.Object))
    check(sc.os_settings.scatter_collection is None and col_a.get(core.SCATTER_MARK),
          "collezione riconosciuta da un marcatore, nessun puntatore nella scena")
    obj.hide_viewport = True
    core.rebuild_relations()
    check(not in_dg(obj), "layer disattivato in viewport: non valutato")
    sc.os_settings.scatter_collection = col_a       # file salvato con la 1.9
    core.rebuild_relations()
    leaked = in_dg(obj)
    from organic_scatter import handlers
    handlers.on_load()
    check(sc.os_settings.scatter_collection is None and core.scatter_collection(sc) == col_a and not in_dg(obj),
          "file vecchio: puntatore rimosso al caricamento (prima il layer disattivato %s valutato)"
          % ("era" if leaked else "non era"))
    obj.hide_viewport = False

    # salvataggio / riapertura
    path = os.path.join(bpy.app.tempdir, "os_surface.blend")
    names = (obj.name, obj2.name)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    o1 = bpy.data.objects[names[0]]
    check(o1.os_layer.surface_mode == 'COLLECTION' and len(core.surface_objects(o1.os_layer)) == 3 and positions(o1),
          "dopo la riapertura la superficie a collezione funziona")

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
