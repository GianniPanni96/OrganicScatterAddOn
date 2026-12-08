# SPDX-License-Identifier: GPL-3.0-or-later
"""Generazione LOD (decimazione) e placeholder low-poly."""

import math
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


# --------------------------------------------------------------------------
# Fogliame: le card con alpha non si decimano, si sfoltiscono
# --------------------------------------------------------------------------

FOLIAGE_MAX_SCALE = 1.8


def foliage_material_indices(me):
    """Slot con materiali a ritaglio alpha (card di foglie, erba, fiori)."""
    out = set()
    for i, m in enumerate(me.materials):
        if m is None or not m.node_tree:
            continue
        links = m.node_tree.links
        if (any(n.type == 'BSDF_TRANSPARENT' for n in m.node_tree.nodes)
                or any(l.from_node.type == 'TEX_IMAGE' and l.from_socket.name == 'Alpha' for l in links)
                or any(l.to_node.type == 'BSDF_PRINCIPLED' and l.to_socket.name == 'Alpha' for l in links)):
            out.add(i)
    return out


def _arrays(me):
    import numpy as np
    nv, npl, nl = len(me.vertices), len(me.polygons), len(me.loops)
    A = {"co": np.empty(nv * 3, np.float32), "ls": np.empty(npl, np.int32), "lt": np.empty(npl, np.int32),
         "cv": np.empty(nl, np.int32), "mi": np.empty(npl, np.int32), "sm": np.empty(npl, bool), "uv": {}}
    me.vertices.foreach_get("co", A["co"])
    A["co"] = A["co"].reshape(-1, 3)
    me.polygons.foreach_get("loop_start", A["ls"])
    me.polygons.foreach_get("loop_total", A["lt"])
    me.loops.foreach_get("vertex_index", A["cv"])
    me.polygons.foreach_get("material_index", A["mi"])
    me.polygons.foreach_get("use_smooth", A["sm"])
    for uv in me.uv_layers:
        a = np.empty(nl * 2, np.float32)
        uv.data.foreach_get("uv", a)
        A["uv"][uv.name] = a.reshape(-1, 2)
    return A


def _corners(ls, lt):
    import numpy as np
    total = int(lt.sum())
    starts_c = np.repeat(np.cumsum(lt) - lt, lt)
    return np.repeat(ls, lt) + (np.arange(total) - starts_c)


def _subset(A, mask, co=None):
    """Poligoni selezionati come nuovo set di array (vertici rinumerati)."""
    import numpy as np
    idx = np.nonzero(mask)[0]
    lt = A["lt"][idx]
    cidx = _corners(A["ls"][idx], lt)
    cv = A["cv"][cidx]
    used, inv = np.unique(cv, return_inverse=True)
    src_co = A["co"] if co is None else co
    return {"co": src_co[used], "lt": lt, "cv": inv.astype(np.int32), "mi": A["mi"][idx], "sm": A["sm"][idx],
            "uv": {k: v[cidx] for k, v in A["uv"].items()}}


def _join(a, b):
    import numpy as np
    uv = {k: np.concatenate([a["uv"].get(k, np.zeros((len(a["cv"]), 2), np.float32)),
                             b["uv"].get(k, np.zeros((len(b["cv"]), 2), np.float32))])
          for k in set(a["uv"]) | set(b["uv"])}
    return {"co": np.concatenate([a["co"], b["co"]]), "lt": np.concatenate([a["lt"], b["lt"]]),
            "cv": np.concatenate([a["cv"], b["cv"] + len(a["co"])]), "mi": np.concatenate([a["mi"], b["mi"]]),
            "sm": np.concatenate([a["sm"], b["sm"]]), "uv": uv}


def _build(name, A, materials):
    import numpy as np
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(A["co"]))
    me.vertices.foreach_set("co", A["co"].astype(np.float32).ravel())
    me.loops.add(len(A["cv"]))
    me.loops.foreach_set("vertex_index", A["cv"].astype(np.int32))
    me.polygons.add(len(A["lt"]))
    me.polygons.foreach_set("loop_start", (np.cumsum(A["lt"]) - A["lt"]).astype(np.int32))
    me.polygons.foreach_set("material_index", A["mi"].astype(np.int32))
    me.polygons.foreach_set("use_smooth", A["sm"])
    for k, v in A["uv"].items():
        layer = me.uv_layers.new(name=k)
        layer.data.foreach_set("uv", v.astype(np.float32).ravel())
    for m in materials:
        me.materials.append(m)
    me.update(calc_edges=True)
    return me


def _card_islands(A, fol):
    """Etichetta di isola (componente connessa) per ogni poligono fogliame."""
    import numpy as np
    idx = np.nonzero(fol)[0]
    lt = A["lt"][idx]
    cv = A["cv"][_corners(A["ls"][idx], lt)]
    starts = np.cumsum(lt) - lt
    lab = np.arange(len(A["co"]), dtype=np.int64)
    for _ in range(2000):
        pl = np.minimum.reduceat(lab[cv], starts)
        rep = np.repeat(pl, lt)
        if (lab[cv] == rep).all():
            break
        np.minimum.at(lab, cv, rep)
    return idx, np.minimum.reduceat(lab[cv], starts), lab


TWIG_MAX_FACES = 64
TWIG_MIN_ISLANDS = 200


def small_islands(A, mask):
    """Poligoni di `mask` che appartengono a tanti piccoli pezzi separati (rametti,
    fili d'erba): la decimazione per collasso non riesce a ridurli."""
    import numpy as np
    out = np.zeros(len(A["lt"]), bool)
    if not mask.any():
        return out
    idx, isl, _ = _card_islands(A, mask)
    u, inv, cnt = np.unique(isl, return_inverse=True, return_counts=True)
    if len(u) < TWIG_MIN_ISLANDS:
        return out
    out[idx[cnt[inv] <= TWIG_MAX_FACES]] = True
    return out


def thin_foliage(A, fol, keep, enlarge=True):
    """Tiene una frazione `keep` delle isole (sottoinsiemi annidati al calare di keep);
    con `enlarge` ingrandisce quelle rimaste attorno al proprio centro per
    conservare la copertura (card delle foglie)."""
    import numpy as np
    idx, isl, vlab = _card_islands(A, fol)
    uniq, inv = np.unique(isl, return_inverse=True)
    rnd = ((uniq.astype(np.uint64) * np.uint64(2654435761)) % np.uint64(2 ** 32)).astype(np.float64) / 2 ** 32
    kept_isl = rnd < keep
    keep_poly = np.zeros(len(A["lt"]), bool)
    keep_poly[idx[kept_isl[inv]]] = True

    co = A["co"].copy()
    s = min(1.0 / math.sqrt(max(keep, 1e-3)), FOLIAGE_MAX_SCALE) if enlarge else 1.0
    if s > 1.0001:
        kidx = np.nonzero(keep_poly)[0]
        kv = np.unique(A["cv"][_corners(A["ls"][kidx], A["lt"][kidx])])
        solid_idx = np.nonzero(~fol)[0]
        if len(solid_idx):
            shared = np.unique(A["cv"][_corners(A["ls"][solid_idx], A["lt"][solid_idx])])
            kv = np.setdiff1d(kv, shared, assume_unique=True)
        g = np.unique(vlab[kv], return_inverse=True)[1]
        cnt = np.bincount(g).astype(np.float64)
        cen = np.stack([np.bincount(g, weights=co[kv, a]) / cnt for a in range(3)], -1)
        co[kv] = cen[g] + (co[kv] - cen[g]) * s
    return keep_poly, co


def _decimate_solid(context, base, base_tris, ratio, level, method):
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


def make_lod_mesh(context, base, base_tris, ratio, level, method, foliage=True):
    """LOD in tre parti:
    * card di fogliame (materiali con alpha): sfoltite e ingrandite, mai decimate;
    * tanti piccoli pezzi separati (rametti, fili d'erba): sfoltiti;
    * il resto (tronco, rami, rocce): decimato con l'algoritmo scelto.
    """
    import numpy as np
    if not foliage:
        return _decimate_solid(context, base, base_tris, ratio, level, method)
    A = _arrays(base)
    fidx = foliage_material_indices(base)
    fol = np.isin(A["mi"], list(fidx)) if fidx else np.zeros(len(A["lt"]), bool)
    twig = small_islands(A, ~fol)
    if not fol.any() and not twig.any():
        return _decimate_solid(context, base, base_tris, ratio, level, method)
    mats = list(base.materials)
    parts = []
    if fol.any():
        keep_poly, co = thin_foliage(A, fol, min(max(math.sqrt(ratio), 0.15), 1.0))
        parts.append(_subset(A, keep_poly, co))
    if twig.any():
        keep_poly, _ = thin_foliage(A, twig, min(max(ratio, 0.05), 1.0), enlarge=False)
        parts.append(_subset(A, keep_poly))
    big = ~fol & ~twig
    if big.any():
        solid = _build("_os_solid", _subset(A, big), mats)
        dec = _decimate_solid(context, solid, tri_count(solid), ratio, level, method)
        bpy.data.meshes.remove(solid)
        parts.append(_arrays(dec))
        bpy.data.meshes.remove(dec)
    merged = parts[0]
    for p in parts[1:]:
        merged = _join(merged, p)
    return _build("_os_lod", merged, mats)


def dominant_material(me):
    """Materiale con la superficie maggiore (per i placeholder)."""
    import numpy as np
    if not len(me.materials) or not len(me.polygons):
        return None
    area = np.empty(len(me.polygons), np.float32)
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("area", area)
    me.polygons.foreach_get("material_index", mi)
    tot = np.bincount(np.clip(mi, 0, len(me.materials) - 1), weights=area, minlength=len(me.materials))
    return me.materials[int(tot.argmax())]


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

def _store_generated(context, name, me, src, is_proxy=False, display='SOLID', proxy_mat=None):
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
        mat = proxy_mat or (src_mats[0] if src_mats else None)
        if mat is not None:
            me.materials.append(mat)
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
                me = make_lod_mesh(context, base, btris, ratio, lv, L.lod_method, L.lod_foliage)
                o = _store_generated(context, "%s_LOD%d" % (src.name, lv), me, src)
                setattr(item, "lod%d" % lv, o)
                got = tri_count(me)
                msg.append("LOD%d %d" % (lv, got))
                if got > btris * ratio * 2.0 and got > 1000:
                    msg.append("(decimazione ferma al %.0f%%)" % (100.0 * got / btris))
        if do_proxy:
            pname = "%s_PROXY" % src.name
            if L.proxy_type == 'BOX':
                me = proxy_box(pname, base)
            elif L.proxy_type == 'CROSS':
                me = proxy_cross(pname, base)
            else:
                me = proxy_hull(context, pname, base, L.proxy_faces)
            item.proxy = _store_generated(context, pname, me, src, True, L.proxy_display, dominant_material(base))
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
