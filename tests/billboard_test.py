"""blender -b --factory-startup --python tests/billboard_test.py -- [cartella_output]

Bake dei billboard con Cycles, verifica delle mappe e del comportamento in GN
(vista scelta, orientamento verso la camera, soglia di distanza). Salva due
render di confronto nella cartella indicata.
"""
import math
import os
import sys
import time

import bpy
import bmesh
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
from smoke_test import check, FAIL  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core  # noqa: E402

OUT = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else bpy.app.tempdir


def material(name, color, translucent=False):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs["Base Color"].default_value = color
    if translucent:
        out = next(n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL')
        tr = nt.nodes.new('ShaderNodeBsdfTranslucent')
        tr.inputs["Color"].default_value = color
        mix = nt.nodes.new('ShaderNodeMixShader')
        mix.inputs[0].default_value = 0.5
        nt.links.new(bsdf.outputs[0], mix.inputs[1])
        nt.links.new(tr.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs[0])
    return m


def pixels(img):
    import numpy as np
    w, h = img.size
    a = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(h, w, 4)[::-1]  # alto -> basso


def run():
    import numpy as np
    sc, terrain, assets, cam = smoke_test.build_scene()
    objs = {o.name: o for o in assets.objects}
    objs["Tree_A"].data.materials.append(material("red", (0.8, 0.05, 0.05, 1)))
    objs["Rock_B"].data.materials.append(material("grey", (0.4, 0.4, 0.4, 1)))
    objs["Grass_C"].data.materials.append(material("leaf", (0.1, 0.6, 0.1, 1), translucent=True))
    # foglia: piano verticale sottile e traslucido
    me = bpy.data.meshes.new("Leaf_D")
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=4, y_segments=4, size=0.5)
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=__import__("mathutils").Matrix.Rotation(math.radians(90), 3, 'X'))
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, 0.5))
    bm.to_mesh(me)
    bm.free()
    me.materials.append(material("leaf2", (0.15, 0.7, 0.1, 1), translucent=True))
    leaf = bpy.data.objects.new("Leaf_D", me)
    assets.objects.link(leaf)

    obj = core.create_layer(bpy.context, terrain, assets)
    L = obj.os_layer
    check(len(L.items) == 4, "4 oggetti")
    L.density = 0.3
    L.bb_resolution, L.bb_views, L.bb_samples = 96, 4, 8
    # file salvato: le mappe vanno su disco in //os_billboards
    blend = os.path.join(bpy.app.tempdir, "bb_test.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend)
    obj = bpy.data.objects[obj.name]
    L = obj.os_layer
    sc = bpy.context.scene
    terrain, cam = bpy.data.objects["Terrain"], bpy.data.objects["Cam"]
    t = time.perf_counter()
    r = bpy.ops.oscatter.generate_billboards('EXEC_DEFAULT', scope='ALL')
    dt = time.perf_counter() - t
    check(r == {'FINISHED'}, "operatore billboard (%.1f s per 4 oggetti x 4 viste)" % dt)
    items = {it.obj.name: it for it in L.items}
    disk = os.path.join(os.path.dirname(blend), "os_billboards", "Tree_A_BB_albedo.png")
    check(os.path.exists(disk), "mappe salvate su disco accanto al .blend")
    img = bpy.data.images["Tree_A_BB_normal"]
    check(img.filepath.startswith("//") and not img.packed_file, "percorso relativo, non impacchettata")
    img.reload()
    for name, it in items.items():
        check(it.billboard is not None and len(it.billboard.data.polygons) == 1, "billboard creato per %s" % name)

    def maps(it):
        mat = it.billboard.data.materials[0]
        imgs = {n.image.name.rsplit("_", 1)[-1]: n.image for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE'}
        return {k: pixels(v) for k, v in imgs.items()}, imgs

    # ---- sfera rossa
    m, imgs = maps(items["Tree_A"])
    for k, v in imgs.items():
        v.save_render(os.path.join(OUT, "bb_Tree_A_%s.png" % k))
    alb = m["albedo"]
    h, W = alb.shape[:2]
    cw = W // 4
    check(W == 4 * cw and h == 96, "atlas 4 viste (%dx%d)" % (W, h))
    op = alb[..., 3] > 0.5
    check(0.5 < op[:, :cw].mean() < 0.9, "alpha: silhouette della sfera (copertura %.2f)" % op[:, :cw].mean())
    mc = alb[op][:, :3].mean(0)
    check(mc[0] > 0.6 and mc[1] < 0.35 and mc[2] < 0.35, "albedo rossa senza ombreggiatura (%s)" % np.round(mc, 2))
    tn = m["normal"][..., :3] * 2 - 1
    c = tn[h // 2, cw // 2]
    check(c[2] > 0.95, "normale tangente al centro verso la camera (%s)" % np.round(c, 2))
    lft = tn[h // 2, int(cw * 0.15)]
    rgt = tn[h // 2, int(cw * 0.85)]
    check(lft[0] < -0.5 and rgt[0] > 0.5, "normale tangente: bordo sx -X, bordo dx +X")
    top = tn[int(h * 0.12), cw // 2]
    check(top[1] > 0.5, "normale tangente: in alto +Y (OpenGL)")
    gn = m["gnormal"][..., :3] * 2 - 1
    for k in range(4):
        phi = math.radians(-90 + k * 90)
        want = np.array((math.cos(phi), math.sin(phi), 0.0))
        got = gn[h // 2, k * cw + cw // 2]
        check(np.dot(got, want) > 0.95, "normale globale vista %d = direzione camera in spazio oggetto (%s)" % (k, np.round(got, 2)))
    trl_sphere = m["translucency"][..., 0][op].mean()

    # ---- traslucenza: foglia > 0, roccia/sfera opache ~0
    mf, _ = maps(items["Leaf_D"])
    opf = mf["albedo"][..., 3] > 0.5
    trl_leaf = mf["translucency"][..., 0][opf].mean() if opf.any() else 0
    mr, _ = maps(items["Rock_B"])
    opr = mr["albedo"][..., 3] > 0.5
    trl_rock = mr["translucency"][..., 0][opr].mean()
    check(trl_leaf > 0.3, "traslucenza foglia (%.2f)" % trl_leaf)
    check(trl_rock < 0.05 and trl_sphere < 0.05, "materiali opachi: traslucenza ~0 (roccia %.3f, sfera %.3f)" % (trl_rock, trl_sphere))

    # ---- GN: billboard oltre la distanza
    L.display_mode = 'LOD'
    L.lod_count = 0
    L.bb_distance = 40.0
    L.lod_dither = 0.0
    for it in L.items:
        it.rot_z = 0.0
        it.tilt = 0.0
        it.align_normal = 0.0
        it.sink = 0.0
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    camp = cam.matrix_world.translation
    bb, near, bad_dist, orient = 0, 0, 0, []
    for inst in dg.object_instances:
        if not (inst.is_instance and inst.parent and inst.parent.original == obj):
            continue
        mw = inst.matrix_world
        p = mw.translation
        d = (p - camp).length
        is_bb = inst.object.original.name.endswith("_BB")
        if is_bb:
            bb += 1
            if d <= 40.0:
                bad_dist += 1
            face = -(mw.to_3x3() @ Vector((0, 1, 0)))
            face.z = 0
            to_c = (camp - p)
            to_c.z = 0
            up = (mw.to_3x3() @ Vector((0, 0, 1))).normalized()
            orient.append((face.normalized().dot(to_c.normalized()), up.z))
        else:
            near += 1
            if d > 40.0:
                bad_dist += 1
    check(bb > 0 and near > 0, "billboard lontani (%d) e mesh vicine (%d)" % (bb, near))
    check(bad_dist == 0, "soglia di distanza rispettata (%d errori)" % bad_dist)
    check(min(o[0] for o in orient) > 0.999, "billboard rivolti verso la camera (dot min %.4f)" % min(o[0] for o in orient))
    check(min(o[1] for o in orient) > 0.999, "billboard verticali (ruotano solo su Z)")

    def by_zone():
        d = bpy.context.evaluated_depsgraph_get()
        d.update()
        far_names, near_names = set(), set()
        for inst in d.object_instances:
            if inst.is_instance and inst.parent and inst.parent.original == obj:
                o = inst.object.original
                name = o.name if o is not obj else "<geom>"
                (far_names if (inst.matrix_world.translation - camp).length > 40.0 else near_names).add(name)
        return far_names, near_names

    # placeholder: i billboard restano billboard oltre la distanza
    L.display_mode = 'PROXY'
    far_n, near_n = by_zone()
    check(far_n and all(n.endswith("_BB") for n in far_n), "modalita' Placeholder: oltre la distanza solo billboard %s" % sorted(far_n))
    check("<geom>" in near_n and not any(n.endswith("_BB") for n in near_n), "modalita' Placeholder: vicino placeholder")
    L.display_mode = 'LOD'
    # senza billboard: fallback all'ultimo LOD anche oltre la distanza
    items["Tree_A"].use_billboard = False
    far_n, _ = by_zone()
    check("Tree_A" in far_n and "Tree_A_BB" not in far_n, "senza billboard: oltre la distanza resta il LOD (Tree_A)")
    items["Tree_A"].use_billboard = True
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()

    # ---- indice vista per istanza (richiede l'API GeometrySet, Blender 4.3+)
    ev = obj.evaluated_get(dg)
    if hasattr(ev, "evaluated_geometry"):
        gs = ev.evaluated_geometry()
        pc = gs.instances_pointcloud()
        refs = gs.instance_references()
        names = [getattr(getattr(r, "original", r), "name", "") for r in refs]
        if pc is not None and "os_bb_view" in pc.attributes:
            # le istanze top-level sono i gruppi per oggetto: scendi di un livello
            pass
        # le istanze dei billboard sono annidate (Translate Instances del gruppo): verifica sui gruppi figli
        checked = 0
        wrong = 0
        stack = [gs]
        while stack:
            g = stack.pop()
            pcl = g.instances_pointcloud()
            if pcl is None:
                continue
            rf = g.instance_references()
            if "os_bb_view" in pcl.attributes and ".reference_index" in pcl.attributes:
                ri = [v.value for v in pcl.attributes[".reference_index"].data]
                vw = [v.value for v in pcl.attributes["os_bb_view"].data]
                tr = [v.value for v in pcl.attributes["instance_transform"].data] if "instance_transform" in pcl.attributes else None
                for idx, r_i in enumerate(ri):
                    ref = rf[r_i]
                    if getattr(ref, "name", "").endswith("_BB") and tr is not None:
                        pos = Vector((tr[idx][0][3], tr[idx][1][3], tr[idx][2][3]))
                        v = camp - pos
                        phi = math.atan2(v.y, v.x)
                        want = math.floor((phi + math.pi / 2) / (math.pi / 2) + 0.5) % 4
                        checked += 1
                        wrong += int(round(vw[idx]) != want)
            for r in rf:
                if isinstance(r, bpy.types.GeometrySet):
                    stack.append(r)
        if checked:
            check(wrong == 0, "vista dell'atlas corretta per %d billboard" % checked)
        else:
            print("   (indice vista non verificabile con questa API)")

    # ---- render di confronto
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = 24
    sc.render.resolution_x, sc.render.resolution_y = 640, 360
    sc.world = bpy.data.worlds.new("w")
    sc.world.color = (0.5, 0.6, 0.8)
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", 'SUN'))
    sun.data.energy = 3
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    sc.collection.objects.link(sun)
    L.bb_distance = 25.0
    for it in L.items:
        it.rot_z = math.radians(360)
    for flag, fn in ((True, "render_billboard.png"), (False, "render_mesh.png")):
        L.use_billboards = flag
        sc.render.filepath = os.path.join(OUT, fn)
        t = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        print("   render %s: %.1f s" % (fn, time.perf_counter() - t))

    # ---- rimozione
    bpy.ops.oscatter.clear_billboards('EXEC_DEFAULT')
    check(all(it.billboard is None for it in L.items), "billboard rimossi")
    check(not any(i.name.startswith("Tree_A_BB") for i in bpy.data.images), "immagini rimosse")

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
