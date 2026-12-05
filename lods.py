# SPDX-License-Identifier: GPL-3.0-or-later
"""Generazione LOD (decimazione) e placeholder low-poly."""

import random
from math import radians

import bmesh
import bpy
from mathutils import Matrix, Vector

from . import core

MIN_TRIS_FOR_LOD = 60
MIN_TRIS_PER_LOD = 12


def tri_count(me):
    try:
        me.calc_loop_triangles()
        return len(me.loop_triangles)
    except Exception:
        return sum(max(len(p.vertices) - 2, 0) for p in me.polygons)


class _TempObject:
    """Oggetto temporaneo linkato alla scena per poter valutare i modificatori."""

    def __init__(self, context, data, src_obj=None):
        self.context = context
        if src_obj is not None:
            self.obj = src_obj.copy()
            self.obj.parent = None
            self.obj.animation_data_clear()
        else:
            self.obj = bpy.data.objects.new("_os_tmp", data)
        self.obj.name = "_os_tmp"
        self.obj.matrix_world = Matrix.Identity(4)
        context.scene.collection.objects.link(self.obj)

    def evaluate(self):
        dg = self.context.evaluated_depsgraph_get()
        dg.update()
        ev = self.obj.evaluated_get(dg)
        return bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)

    def dispose(self):
        bpy.data.objects.remove(self.obj, do_unlink=True)


def base_mesh(context, src):
    """Mesh valutata (con modificatori) dell'oggetto sorgente, in coordinate locali."""
    t = _TempObject(context, None, src_obj=src)
    try:
        return t.evaluate()
    finally:
        t.dispose()


def _decimate(context, me, steps):
    t = _TempObject(context, me)
    try:
        for kind, val in steps:
            m = t.obj.modifiers.new("dec", 'DECIMATE')
            m.decimate_type = kind
            if kind == 'COLLAPSE':
                m.ratio = max(min(val, 1.0), 0.0005)
                m.use_collapse_triangulate = False
            elif kind == 'DISSOLVE':
                m.angle_limit = val
                try:
                    m.delimit = {'NORMAL', 'MATERIAL', 'SEAM', 'UV'}
                except Exception:
                    pass
            elif kind == 'UNSUBDIV':
                m.iterations = int(val)
        return t.evaluate()
    finally:
        t.dispose()


def make_lod_mesh(context, base, base_tris, ratio, level, method):
    ratio = max(ratio, MIN_TRIS_PER_LOD / max(base_tris, 1))
    if method == 'UNSUBDIV':
        return _decimate(context, base, [('UNSUBDIV', level)])
    if method == 'PLANAR_COLLAPSE':
        planar = _decimate(context, base, [('DISSOLVE', radians(1.0 + 2.5 * level))])
        ptris = tri_count(planar)
        r2 = min(1.0, ratio * base_tris / max(ptris, 1))
        if r2 >= 0.999:
            return planar
        out = _decimate(context, planar, [('COLLAPSE', r2)])
        bpy.data.meshes.remove(planar)
        return out
    return _decimate(context, base, [('COLLAPSE', ratio)])


# --------------------------------------------------------------------------
# Placeholder
# --------------------------------------------------------------------------

def _bounds(me):
    if not me.vertices:
        return Vector((-.5, -.5, 0)), Vector((.5, .5, 1))
    xs = [v.co.x for v in me.vertices]
    ys = [v.co.y for v in me.vertices]
    zs = [v.co.z for v in me.vertices]
    return Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))


def proxy_box(name, base):
    lo, hi = _bounds(base)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    size = hi - lo
    center = (hi + lo) * 0.5
    for v in bm.verts:
        v.co = Vector((v.co.x * size.x, v.co.y * size.y, v.co.z * size.z)) + center
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


def proxy_cross(name, base):
    lo, hi = _bounds(base)
    c = (hi + lo) * 0.5
    verts = [
        (lo.x, c.y, lo.z), (hi.x, c.y, lo.z), (hi.x, c.y, hi.z), (lo.x, c.y, hi.z),
        (c.x, lo.y, lo.z), (c.x, hi.y, lo.z), (c.x, hi.y, hi.z), (c.x, lo.y, hi.z),
    ]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], [(0, 1, 2, 3), (4, 5, 6, 7)])
    me.update()
    return me


def proxy_hull(context, name, base, max_faces):
    bm = bmesh.new()
    pts = [v.co.copy() for v in base.vertices]
    if len(pts) > 6000:
        rnd = random.Random(1)
        pts = rnd.sample(pts, 6000)
    for p in pts:
        bm.verts.new(p)
    bm.verts.ensure_lookup_table()
    if len(bm.verts) < 4:
        bm.free()
        return proxy_box(name, base)
    try:
        res = bmesh.ops.convex_hull(bm, input=bm.verts[:], use_existing_faces=False)
        junk = [g for g in res.get("geom_interior", []) + res.get("geom_unused", []) if isinstance(g, bmesh.types.BMVert)]
        if junk:
            bmesh.ops.delete(bm, geom=list(set(junk)), context='VERTS')
    except Exception:
        bm.free()
        return proxy_box(name, base)
    hull = bpy.data.meshes.new(name + "_hull")
    bm.to_mesh(hull)
    bm.free()
    if len(hull.polygons) < 4:
        bpy.data.meshes.remove(hull)
        return proxy_box(name, base)
    n = len(hull.polygons)
    if n > max_faces:
        out = _decimate(context, hull, [('COLLAPSE', max_faces / n)])
        bpy.data.meshes.remove(hull)
    else:
        out = hull
    out.name = name
    return out


# --------------------------------------------------------------------------
# Oggetti generati
# --------------------------------------------------------------------------

def _store_generated(context, name, me, src, is_proxy=False, display='SOLID'):
    lib = core.library_collection(context.scene)
    obj = bpy.data.objects.get(name)
    if obj is not None and not obj.get("os_generated"):
        name = name + "_os"
        obj = bpy.data.objects.get(name)
    if obj is None:
        obj = bpy.data.objects.new(name, me)
    else:
        old = obj.data
        obj.data = me
        if old is not None and old.users == 0:
            bpy.data.meshes.remove(old)
    me.name = name
    if obj.name not in lib.objects:
        lib.objects.link(obj)
    obj["os_generated"] = True
    obj["os_source"] = src.name
    obj.matrix_world = Matrix.Identity(4)
    if is_proxy:
        obj.color = core.item_color(src.name)
        obj.display_type = 'WIRE' if display == 'WIRE' else 'SOLID'
        src_mats = [s.material for s in src.material_slots if s.material]
        me.materials.clear()
        if src_mats:
            me.materials.append(src_mats[0])
    return obj


def generate_item(context, L, item, do_lods=True, do_proxy=True):
    src = item.obj
    if src is None:
        return "nessun oggetto"
    base = base_mesh(context, src)
    btris = tri_count(base)
    msg = ["%s: %d tris" % (src.name, btris)]
    try:
        if do_lods:
            for lv in (1, 2, 3):
                if lv > L.lod_count or btris < MIN_TRIS_FOR_LOD:
                    setattr(item, "lod%d" % lv, None)
                    continue
                ratio = getattr(L, "lod_ratio%d" % lv) / 100.0
                me = make_lod_mesh(context, base, btris, ratio, lv, L.lod_method)
                o = _store_generated(context, "%s_LOD%d" % (src.name, lv), me, src)
                setattr(item, "lod%d" % lv, o)
                msg.append("LOD%d %d" % (lv, tri_count(me)))
        if do_proxy:
            pname = "%s_PROXY" % src.name
            if L.proxy_type == 'BOX':
                me = proxy_box(pname, base)
            elif L.proxy_type == 'CROSS':
                me = proxy_cross(pname, base)
            else:
                me = proxy_hull(context, pname, base, L.proxy_faces)
            item.proxy = _store_generated(context, pname, me, src, True, L.proxy_display)
            msg.append("proxy %d" % tri_count(me))
    finally:
        bpy.data.meshes.remove(base)
    return ", ".join(msg)


def clear_item(item):
    for attr in ("lod1", "lod2", "lod3", "proxy"):
        o = getattr(item, attr)
        setattr(item, attr, None)
        if o is not None and o.get("os_generated") and o.users <= 1:
            me = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
