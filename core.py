# SPDX-License-Identifier: GPL-3.0-or-later
"""Logica dei layer: creazione, calcolo parametri, sincronizzazione."""

import colorsys
import math
import random
import zlib

import bpy
from mathutils import Vector

from . import nodes_builder as NB
from .props import SOURCE_TYPES

SCATTER_COLLECTION = "OS Scatter"
SCATTER_MARK = "os_scatter"
LIBRARY_COLLECTION = "OS LOD Library"
PREVIEW_MATERIAL = "OS Density Preview"
BIG = 1.0e9
OPEN = 1.0e6

_suspend = 0
_stats_cache = {}


class suspended:
    """Sospende gli update delle proprieta' (modifiche in blocco)."""

    def __enter__(self):
        global _suspend
        _suspend += 1

    def __exit__(self, *a):
        global _suspend
        _suspend -= 1


def is_layer(obj):
    try:
        return obj is not None and obj.os_layer.is_scatter
    except ReferenceError:
        return False


def settings(scene=None):
    return (scene or bpy.context.scene).os_settings


def active_layer(context):
    S = context.scene.os_settings
    if 0 <= S.layer_index < len(S.layer_refs):
        obj = S.layer_refs[S.layer_index].obj
        if is_layer(obj):
            return obj
    return None


def scene_layers(scene):
    return [r.obj for r in scene.os_settings.layer_refs if is_layer(r.obj)]


def on_prop_update(obj, context):
    if _suspend or not is_layer(obj):
        return
    scene = context.scene if context and context.scene else bpy.context.scene
    if not scene.os_settings.auto_update:
        obj.os_layer.dirty = True
        return
    update_layer(obj, scene)


def item_color(name):
    h = (zlib.crc32(name.encode()) % 1000) / 1000.0
    r, g, b = colorsys.hsv_to_rgb(h, 0.45, 0.85)
    return (r, g, b, 1.0)


# ==========================================================================
# Statistiche superficie
# ==========================================================================

def surface_stats(surf):
    """(area in m2, z min, z max) in coordinate mondo. Con cache."""
    if surf is None or surf.type != 'MESH':
        return (0.0, 0.0, 1.0)
    me = surf.data
    mw = surf.matrix_world
    key = (me.as_pointer(), len(me.polygons), len(me.vertices),
           tuple(round(v, 4) for row in mw for v in row))
    hit = _stats_cache.get(surf.name)
    if hit and hit[0] == key:
        return hit[1]
    n = len(me.polygons)
    area = 0.0
    if n:
        try:
            import numpy as np
            a = np.empty(n, dtype=np.float32)
            me.polygons.foreach_get("area", a)
            area = float(a.sum())
        except Exception:
            area = sum(p.area for p in me.polygons)
    area *= abs(mw.to_3x3().determinant()) ** (2.0 / 3.0)
    zs = [(mw @ Vector(c)).z for c in surf.bound_box]
    res = (area, min(zs), max(zs))
    _stats_cache[surf.name] = (key, res)
    return res


def surface_objects(L):
    """Oggetti mesh che formano la superficie del layer."""
    if L.surface_mode == 'COLLECTION':
        c = L.surface_collection
        if c is None:
            return []
        return [o for o in c.all_objects if o.type == 'MESH' and not is_layer(o) and not o.get("os_generated")]
    s = L.surface
    return [s] if s is not None and s.type == 'MESH' else []


def surface_label(L):
    if L.surface_mode == 'COLLECTION':
        return L.surface_collection.name if L.surface_collection else ""
    return L.surface.name if L.surface else ""


def layer_surface_stats(L):
    """(area, z min, z max) sommando tutti gli oggetti della superficie."""
    objs = surface_objects(L)
    if not objs:
        return (0.0, 0.0, 1.0)
    st = [surface_stats(o) for o in objs]
    return (sum(s[0] for s in st), min(s[1] for s in st), max(s[2] for s in st))


def effective_density(L):
    area = layer_surface_stats(L)[0]
    d = L.density
    capped = False
    if L.use_limit and area > 0.0:
        cap = L.max_instances / area
        if d > cap:
            d, capped = cap, True
    return d, capped, area


def active_camera(L, scene):
    cam = L.camera or (scene.camera if scene else None)
    if cam is not None and cam.type == 'CAMERA':
        return cam
    return None


# ==========================================================================
# Parametri albero distribuzione
# ==========================================================================

def _strength(P, prefix, s):
    P[prefix + "_s"] = s
    P[prefix + "_s1"] = 1.0 - s


def _band(P, prefix, lo, hi, fall, lo_open, hi_open):
    # i socket sono float32: le soglie "aperte" devono restare distinguibili
    fall = max(fall, 1e-4)
    if lo_open:
        P[prefix + "_a0"], P[prefix + "_a1"] = -OPEN, -OPEN * 0.99
    else:
        P[prefix + "_a0"], P[prefix + "_a1"] = lo - fall, lo
    if hi_open:
        P[prefix + "_b0"], P[prefix + "_b1"] = OPEN * 0.99, OPEN
    else:
        P[prefix + "_b0"], P[prefix + "_b1"] = hi, hi + fall


def preview_material():
    mat = bpy.data.materials.get(PREVIEW_MATERIAL)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(PREVIEW_MATERIAL)
    try:
        mat.use_nodes = True
    except Exception:
        pass
    mat.diffuse_color = (0.2, 0.6, 0.25, 1.0)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    att = nt.nodes.new('ShaderNodeAttribute')
    att.attribute_type = 'GEOMETRY'
    att.attribute_name = "os_density"
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.0, (0.03, 0.02, 0.08, 1)
    els[1].position, els[1].color = 1.0, (0.95, 0.95, 0.35, 1)
    e = els.new(0.35)
    e.color = (0.15, 0.25, 0.6, 1)
    e = els.new(0.7)
    e.color = (0.2, 0.75, 0.35, 1)
    nt.links.new(att.outputs["Fac"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], em.inputs[0])
    nt.links.new(em.outputs[0], out.inputs[0])
    att.location, ramp.location, em.location, out.location = (-600, 0), (-380, 0), (-60, 0), (160, 0)
    return mat


def surface_params(L):
    if L.surface_mode == 'COLLECTION':
        return {"surface_coll": L.surface_collection}
    return {"surface": L.surface}


def dist_params(obj, L, scene):
    has_prox_target = L.prox_object is not None or L.prox_collection is not None
    sig = {
        "v": NB.SIG_VERSION,
        "method": L.method,
        "preview": bool(L.preview_density),
        "noise": bool(L.noise_use),
        "clump": bool(L.clump_use),
        "ring": bool(L.clump_use and L.clump_shape == 'RING'),
        "slope": bool(L.slope_use),
        "alt": bool(L.alt_use),
        "attr": bool(L.attr_use and L.attr_name.strip()),
        "prox": bool(L.prox_use and has_prox_target),
        "surf": L.surface_mode,
    }
    P = surface_params(L)
    if sig["preview"]:
        P["prev_level"] = int(L.preview_subdiv)
        P["prev_mat"] = preview_material()
        P["prev_offset"] = 0.02
    else:
        density, _, _ = effective_density(L)
        P["seed"] = int(L.seed)
        P["seed_cull"] = int(L.seed) + 7
        P["density"] = float(density)
        if L.method == 'POISSON':
            P["min_dist"] = float(L.min_distance)

    if sig["noise"]:
        P["noise_scale"] = 1.0 / max(L.noise_size, 0.01)
        P["noise_detail"] = float(L.noise_detail)
        t = 0.72 - 0.44 * L.noise_coverage
        soft = 0.01 + 0.2 * L.noise_softness
        P["noise_lo"], P["noise_hi"] = t - soft, t + soft
        P["noise_t0"], P["noise_t1"] = (1.0, 0.0) if L.noise_invert else (0.0, 1.0)
        _strength(P, "noise", L.noise_strength)

    if sig["clump"]:
        S = max(L.clump_cell, 0.01)
        d = L.clump_irregularity * S * 0.7
        P["clump_dscale"] = 1.6 / S
        P["clump_dvec"] = (d, d, d)
        P["clump_dofs"] = (-d / 2.0,) * 3
        P["clump_scale"] = 1.0 / S
        P["clump_cell"] = S
        soft = L.clump_softness
        if sig["ring"]:
            w = max(L.clump_ring_width * 0.5, 0.01)
            P["ring_r"] = float(L.clump_radius)
            P["clump_in"], P["clump_out"] = w * (1.0 - 0.9 * soft), w + 1e-3
        else:
            R = max(L.clump_radius, 0.01)
            P["clump_in"], P["clump_out"] = R * (1.0 - 0.9 * soft), R * (1.0 + 0.1 * soft) + 1e-3
        P["clump_fill"] = float(L.clump_fill) + (0.001 if L.clump_fill >= 1.0 else 0.0)
        inv = 1.0 if L.clump_invert else 0.0
        P["clump_k"], P["clump_inv"] = 1.0 - 2.0 * inv, inv
        _strength(P, "clump", L.clump_strength)

    if sig["slope"]:
        lo, hi = sorted((L.slope_min, L.slope_max))
        _band(P, "slope", lo, hi, L.slope_falloff, lo <= 1e-4, hi >= math.pi - 1e-4)
        _strength(P, "slope", L.slope_strength)

    if sig["alt"]:
        if L.alt_relative:
            _, z0, z1 = layer_surface_stats(L)
            h = max(z1 - z0, 1e-3)
            lo, hi = sorted((L.alt_min_rel, L.alt_max_rel))
            _band(P, "alt", z0 + lo * h, z0 + hi * h, L.alt_falloff_rel * h, lo <= 1e-4, hi >= 1.0 - 1e-4)
        else:
            lo, hi = sorted((L.alt_min, L.alt_max))
            _band(P, "alt", lo, hi, L.alt_falloff, False, False)
        _strength(P, "alt", L.alt_strength)

    if sig["attr"]:
        P["attr_name"] = L.attr_name.strip()
        inv = 1.0 if L.attr_invert else 0.0
        P["attr_k"], P["attr_inv"] = 1.0 - 2.0 * inv, inv
        _strength(P, "attr", L.attr_strength)

    if sig["prox"]:
        P["prox_obj"] = L.prox_object
        P["prox_coll"] = L.prox_collection
        P["prox_d0"] = float(L.prox_distance)
        P["prox_d1"] = float(L.prox_distance) + max(L.prox_falloff, 1e-3)
        P["prox_t0"], P["prox_t1"] = (1.0, 0.0) if L.prox_mode == 'ATTRACT' else (0.0, 1.0)
        _strength(P, "prox", L.prox_strength)

    return sig, P


# ==========================================================================
# Parametri albero istanze
# ==========================================================================

def camera_frustum(cam, scene, margin):
    c = cam.data
    r = scene.render
    rx = r.resolution_x * r.pixel_aspect_x
    ry = r.resolution_y * r.pixel_aspect_y
    fit = c.sensor_fit
    if fit == 'AUTO':
        sensor = c.sensor_width
        fit = 'HORIZONTAL' if rx >= ry else 'VERTICAL'
    elif fit == 'HORIZONTAL':
        sensor = c.sensor_width
    else:
        sensor = c.sensor_height
    if fit == 'HORIZONTAL':
        ax, ay = 1.0, ry / max(rx, 1e-6)
    else:
        ax, ay = rx / max(ry, 1e-6), 1.0
    ax += 2.0 * abs(c.shift_x)
    ay += 2.0 * abs(c.shift_y)
    return sensor * 0.5 * (1.0 + margin), ax, ay


def line_height(obj):
    """Altezza della linea vento: cima dell'oggetto (rotazione e scala incluse) sopra l'origine."""
    m = obj.matrix_world.to_3x3()
    zs = [(m @ Vector(c)).z for c in obj.bound_box]
    top, ext = max(zs), max(zs) - min(zs)
    return float(top if top > ext * 0.25 else max(ext, 1e-3))


def is_following(L):
    """I punti congelati seguono la superficie animata?"""
    return bool(L.frozen and L.anchored and L.follow_surface and surface_objects(L))


def _valid_items(L):
    return [it for it in L.items if it.enabled and it.obj is not None and it.weight > 0.0]


def inst_params(obj, L, scene):
    cam = active_camera(L, scene)
    persp = cam is not None and cam.data.type != 'ORTHO'
    sig = {
        "v": NB.SIG_VERSION,
        "preview": bool(L.preview_density),
        "items": len(L.items),
        "frustum": bool(L.frustum_cull and persp),
        "far": bool(L.use_far_cull and cam is not None),
        "backface": bool(L.backface_cull and cam is not None),
        "occl": bool(L.occlusion_cull and cam is not None),
        "wind": bool(L.wind_use),
        "lines": L.display_mode == 'LINES',
        "flut": int(L.flutter_variants) if (L.wind_use and L.flutter_use) else 0,
        "leaves": bool(L.wind_use and L.leaves_use),
        "follow": is_following(L),
        "surf": L.surface_mode,
    }
    if sig["preview"]:
        return sig, {}

    seed = int(L.seed)
    P = {
        "seed_vp": seed + 3, "seed_dither": seed + 5, "seed_item": seed + 11,
        "seed_scale": seed + 21, "seed_jit": seed + 23, "seed_rot": seed + 31,
        "vp_frac": L.viewport_pct / 100.0 if L.viewport_pct < 100.0 else 1.01,
        "camera": cam,
        "dither": float(L.lod_dither), "dither_ofs": 1.0 - L.lod_dither * 0.5,
        "sbd": float(L.scale_by_density), "sbd1": 1.0 - L.scale_by_density,
    }

    lc = L.lod_count
    prev = 0.0
    for k in (1, 2, 3):
        if cam is not None and k <= lc:
            d = max(getattr(L, "lod_dist%d" % k), prev + 0.01)
            prev = d
        else:
            d = BIG
        P["d%d" % k] = d

    mode = L.display_mode
    P["vp_points"] = mode == 'POINTS'
    P["vp_proxy"] = mode == 'PROXY' or (mode == 'HYBRID' and cam is None)
    P["vp_hybrid"] = mode == 'HYBRID'
    P["hyb_r"] = float(L.hybrid_range)

    if sig["frustum"]:
        sh, ax, ay = camera_frustum(cam, scene, L.frustum_margin)
        P["sensor_half"], P["ax"], P["ay"] = sh, ax, ay
        P["pad"], P["neg_pad"] = float(L.frustum_pad), -float(L.frustum_pad)
        P["near_keep"] = float(L.near_keep)
        P["fr_vp"] = bool(L.frustum_viewport)
    if sig["far"]:
        P["far"] = float(L.far_distance)
    if sig["backface"]:
        P["bf_lim"] = -math.sin(float(L.backface_tolerance))
        P["bf_near"] = float(L.near_keep)
    if sig["occl"]:
        P["occ_surf"] = bool(L.occlusion_surface)
        P["occ_coll"] = L.occlusion_collection
        P["occ_vp"] = bool(L.occlusion_viewport)
        P["occ_margin"] = float(L.occlusion_margin)
        P["occ_near"] = float(L.near_keep)
    if sig["wind"]:
        P["seed_wind"] = seed + 41
        P.update(wind_consts(L))
    if sig["flut"] > 1:
        P["seed_flut"] = seed + 43
    if sig["leaves"]:
        P.update(leaf_params(L, seed))
    if sig["follow"] or sig["occl"]:
        P.update(surface_params(L))
    P["bb_dist"] = float(L.bb_distance) if cam is not None else BIG

    # livelli LOD con zona vuota (es. LOD1 da 0 m): niente varianti del fremito
    dz = [0.0, P["d1"], P["d2"], P["d3"], BIG]
    flut_skip = {key for i, key in enumerate(("src", "lod1", "lod2", "lod3")) if dz[i + 1] - dz[i] < 0.05}

    valid = _valid_items(L)
    total = sum(it.weight for it in valid)
    last_valid = valid[-1] if valid else None
    cum = 0.0
    for i, it in enumerate(L.items):
        k = "i%d_" % i
        ok = it.enabled and it.obj is not None and it.weight > 0.0 and total > 0.0
        if ok:
            # i punti rimasti hanno r >= cum precedente: basta la soglia superiore
            cum += it.weight / total
            hi = 1.01 if it == last_valid else cum
        else:
            hi = -1.0
        P[k + "hi"] = hi
        src = it.obj if ok else None
        P[k + "src"] = src
        P[k + "srcg"] = src
        last = src
        for lv in (1, 2, 3):
            o = getattr(it, "lod%d" % lv)
            if src is not None and o is not None and lv <= lc:
                last = o
            P[k + "lod%d" % lv] = last
        P[k + "proxy"] = it.proxy if src is not None else None
        P[k + "hasprx"] = bool(src is not None and it.proxy is not None)
        bbo = it.billboard if (src is not None and L.use_billboards and it.use_billboard) else None
        nv = max(int(bbo.get("os_bb_views", 1)), 1) if bbo is not None else 1
        P[k + "bb"] = bbo
        P[k + "bbon"] = bbo is not None
        P[k + "bbonly"] = bool(bbo is not None and it.billboard_only)
        P[k + "bbup"] = float(it.bb_up)
        # rotazione/scala da riapplicare: LOD e proxy generati hanno la mesh nello
        # spazio della sorgente; gli oggetti assegnati a mano (e i billboard) la propria
        for key in ("src", "lod1", "lod2", "lod3", "proxy"):
            o = P[k + key]
            P[k + key + "_xf"] = src if (o is None or o.get("os_generated")) else o
        P[k + "bb_xf"] = bbo
        P[k + "bbn"] = float(nv)
        P[k + "bbinv"] = nv / (2.0 * math.pi)
        P[k + "bbofs"] = nv / 4.0 + 0.5
        smin, smax = sorted((it.scale_min, it.scale_max))
        P[k + "smin"], P[k + "srange"] = smin, smax - smin
        j = float(it.scale_jitter)
        P[k + "jit"] = (j, j, j)
        P[k + "align"] = float(it.align_normal)
        P[k + "rot"] = (float(it.tilt), float(it.tilt), float(it.rot_z))
        P[k + "sink"] = (0.0, 0.0, float(it.sink))
        if sig["wind"]:
            P[k + "wresp"] = float(it.wind_response) if src is not None else 0.0
        if sig["lines"]:
            P[k + "lineh"] = line_height(src) if src is not None else 0.0
        if sig["occl"]:
            # altezza massima dell'istanza (per eccesso): punto di controllo in cima
            P[k + "occh"] = float(max(src.dimensions) * smax * (1.0 + j)) if src is not None else 0.0
        if sig["leaves"]:
            emits = src is not None and it.leaves_emit
            lo, hi, rad = crown_span(it, P[k + "lod3"], P[k + "lod3_xf"]) if emits else (0.0, 0.0, 0.0)
            P[k + "lf_lo"], P[k + "lf_hi"], P[k + "lf_r"] = lo, hi, rad
        if sig["flut"]:
            _flutter_item(obj, L, scene, it, k, P, sig["flut"], flut_skip)
    return sig, P


# ==========================================================================
# Modificatori e aggiornamento
# ==========================================================================

def _ensure_mod(obj, name, tree_name):
    md = obj.modifiers.get(name)
    if md is None or md.type != 'NODES':
        md = obj.modifiers.new(name, 'NODES')
    ng = md.node_group
    if ng is None or ng.users > 1:
        ng = bpy.data.node_groups.new(tree_name, 'GeometryNodeTree')
        md.node_group = ng
    return md


def update_layer(obj, scene=None, force=False):
    if not is_layer(obj):
        return
    scene = scene or bpy.context.scene
    L = obj.os_layer
    md = _ensure_mod(obj, NB.MOD_DIST, "OS_Dist_" + obj.name)
    mi = _ensure_mod(obj, NB.MOD_INST, "OS_Inst_" + obj.name)
    if obj.modifiers[0] != md:
        try:
            obj.modifiers.move(list(obj.modifiers).index(md), 0)
        except Exception:
            pass

    has_surface = bool(surface_objects(L))
    if has_surface:
        dsig, dP = dist_params(obj, L, scene)
        NB.apply(md.node_group, dsig, dP, NB.build_dist, force)
    _flut_keep[_layer_uid(obj)] = set()
    isig, iP = inst_params(obj, L, scene)
    NB.apply(mi.node_group, isig, iP, NB.build_inst, force)
    NB.ensure_lens_driver(mi.node_group, active_camera(L, scene))
    flutter_cleanup(obj)

    want = not L.frozen and has_surface
    if md.show_viewport != want:
        md.show_viewport = want
    if md.show_render != want:
        md.show_render = want
    if L.dirty:
        L.dirty = False


def update_all(scene, force=False):
    for obj in scene_layers(scene):
        update_layer(obj, scene, force)


# ==========================================================================
# Creazione layer / oggetti
# ==========================================================================

def _child_collection(scene, name, hide=False):
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    if col.name not in scene.collection.children:
        try:
            scene.collection.children.link(col)
        except RuntimeError:
            pass
    if hide:
        col.hide_viewport = True
        col.hide_render = True
    return col


def library_collection(scene):
    return _child_collection(scene, LIBRARY_COLLECTION, hide=True)


def collection_scenes(col):
    """Scene in cui la collezione e' collegata (a qualsiasi profondita')."""
    return [s for s in bpy.data.scenes if col in s.collection.children_recursive]


def _own_collection(c, scene):
    try:
        return c is not None and collection_scenes(c) == [scene]
    except ReferenceError:
        return False


def migrate_scatter_pointer(scene):
    """Fino alla 1.9 la collezione dei layer era un puntatore nelle proprieta' della
    scena: Blender valuta a ogni frame tutto cio' che un puntatore ID raggiunge, anche
    gli oggetti disattivati in viewport. Si marca la collezione e si azzera il puntatore."""
    S = scene.os_settings
    old = S.scatter_collection
    if old is None:
        return False
    if _own_collection(old, scene):
        old[SCATTER_MARK] = True
    S.scatter_collection = None
    return True


def rebuild_relations():
    """Forza la ricostruzione delle relazioni del depsgraph (togliere un puntatore da una
    proprieta' non lo fa): collegare e scollegare una collezione vuota la richiede."""
    sc = bpy.context.scene
    if sc is None:
        return
    tmp = bpy.data.collections.new("OS tmp")
    try:
        sc.collection.children.link(tmp)
        sc.collection.children.unlink(tmp)
    finally:
        bpy.data.collections.remove(tmp)


def scatter_collection(scene):
    """Collezione dei layer di QUESTA scena. Mai condivisa tra scene: una
    collezione collegata a piu' scene porterebbe gli scatter di una nelle altre.
    Riconosciuta da un marcatore sulla collezione (non da un puntatore, vedi sopra)."""
    migrate_scatter_pointer(scene)
    for c in scene.collection.children_recursive:
        if c.get(SCATTER_MARK) and _own_collection(c, scene):
            return c
    legacy = bpy.data.collections.get(SCATTER_COLLECTION)
    if _own_collection(legacy, scene):
        legacy[SCATTER_MARK] = True
        return legacy
    col = bpy.data.collections.new("%s [%s]" % (SCATTER_COLLECTION, scene.name))
    scene.collection.children.link(col)
    col[SCATTER_MARK] = True
    return col


def surface_collection_from(objs, name):
    """Collezione (con fake user, non collegata alla scena) che raggruppa gli
    oggetti scelti come superficie: restano nelle loro collezioni."""
    col = bpy.data.collections.get(name)
    if col is None or not col.get("os_surface"):
        col = bpy.data.collections.new(name)
        col["os_surface"] = True
        col.use_fake_user = True
    for o in list(col.objects):
        if o not in objs:
            col.objects.unlink(o)
    for o in objs:
        if o.name not in col.objects:
            col.objects.link(o)
    return col


def guess_transform_preset(name):
    n = name.lower()
    table = (
        ("ROCKS", ("rock", "stone", "boulder", "sass", "pietr", "rocc", "cliff", "pebble", "ciottol")),
        ("GRASS", ("grass", "erba", "fern", "felce", "flower", "fiore", "weed", "clover", "trifog", "plant")),
        ("BUSHES", ("bush", "shrub", "cespugl", "arbust", "hedge", "siep")),
        ("DEBRIS", ("leaf", "leaves", "foglia", "foglie", "twig", "branch", "ramo", "rametto", "debris", "detrit", "pine_cone", "pigna", "moss", "musch")),
        ("TREES", ("tree", "alber", "pine", "pino", "oak", "querc", "birch", "betull", "fir", "abete", "spruce", "larch", "larice", "beech", "faggio", "palm")),
    )
    for key, words in table:
        if any(w in n for w in words):
            return key
    return None


def sync_items(obj, collection=None):
    """Allinea la lista oggetti alla collezione sorgente, preservando le impostazioni."""
    from . import presets
    L = obj.os_layer
    col = collection or L.source_collection
    if col is None:
        return 0
    wanted = [o for o in col.all_objects
              if o.type in SOURCE_TYPES and not o.os_layer.is_scatter and not o.get("os_generated")]
    existing = {it.obj: idx for idx, it in enumerate(L.items) if it.obj is not None}
    added = 0
    with suspended():
        # rimuovi gli oggetti di collezione non piu' presenti
        for idx in reversed(range(len(L.items))):
            it = L.items[idx]
            if it.obj is None or (it.from_collection and it.obj not in wanted):
                L.items.remove(idx)
        existing = {it.obj for it in L.items}
        for o in wanted:
            if o in existing:
                continue
            it = L.items.add()
            it.obj = o
            it.from_collection = True
            p = guess_transform_preset(o.name)
            if p:
                presets.apply_transform_preset(it, p)
            added += 1
        L.item_index = min(L.item_index, max(len(L.items) - 1, 0))
    return added


def sync_refs(scene):
    """Mantiene la lista dei layer della scena coerente con gli oggetti presenti."""
    S = scene.os_settings
    changed = False
    present = set()
    for idx in reversed(range(len(S.layer_refs))):
        o = S.layer_refs[idx].obj
        try:
            ok = is_layer(o) and o.name in scene.objects
        except ReferenceError:
            ok = False
        if not ok or o in present:
            S.layer_refs.remove(idx)
            changed = True
        else:
            present.add(o)
    new_objs = []
    for o in scene.objects:
        if is_layer(o) and o not in present:
            r = S.layer_refs.add()
            r.obj = o
            present.add(o)
            new_objs.append(o)
            changed = True
    if S.layer_index >= len(S.layer_refs):
        S.layer_index = max(len(S.layer_refs) - 1, 0)
    return changed, new_objs


def create_layer(context, surface, collection, name=None, surface_collection=None, scene=None):
    scene = scene or context.scene
    sname = surface_collection.name if surface_collection is not None else surface.name
    name = name or "Scatter_%s_%s" % (sname, collection.name if collection else "")
    me = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, me)
    scatter_collection(scene).objects.link(obj)
    obj.lock_location = obj.lock_rotation = obj.lock_scale = (True, True, True)
    with suspended():
        L = obj.os_layer
        L.is_scatter = True
        if surface_collection is not None:
            L.surface_mode = 'COLLECTION'
            L.surface_collection = surface_collection
        else:
            L.surface = surface
        L.source_collection = collection
        L.seed = random.randint(0, 9999)
    sync_items(obj)
    S = scene.os_settings
    r = S.layer_refs.add()
    r.obj = obj
    S.layer_index = len(S.layer_refs) - 1
    update_layer(obj, scene, force=True)
    return obj


def remove_layer(context, obj):
    scene = context.scene
    _flut_keep[_layer_uid(obj)] = set()
    flutter_cleanup(obj)
    trees = [m.node_group for m in obj.modifiers if m.type == 'NODES' and m.node_group]
    me = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    for t in trees:
        if t.users == 0:
            bpy.data.node_groups.remove(t)
    if me is not None and me.users == 0:
        bpy.data.meshes.remove(me)
    sync_refs(scene)


def find_layer_collection(layer_coll, col):
    if layer_coll.collection == col:
        return layer_coll
    for ch in layer_coll.children:
        r = find_layer_collection(ch, col)
        if r:
            return r
    return None


# ==========================================================================
# Congela distribuzione
# ==========================================================================

def ensure_rest_position(surf):
    """Attiva l'attributo 'rest_position' sulla superficie. True se e' stato attivato ora."""
    if surf is None or not hasattr(surf, "add_rest_position_attribute"):
        return False
    if surf.add_rest_position_attribute:
        return False
    surf.add_rest_position_attribute = True
    return True


def freeze(context, obj):
    L = obj.os_layer
    if L.frozen or L.preview_density:
        return False
    md = obj.modifiers.get(NB.MOD_DIST)
    mi = obj.modifiers.get(NB.MOD_INST)
    if md is None or mi is None:
        return False
    if L.follow_surface:
        for s in surface_objects(L):
            ensure_rest_position(s)
    mi.show_viewport = False
    dg = context.evaluated_depsgraph_get()
    dg.update()
    ev = obj.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
    me.name = obj.name + "_frozen"
    old = obj.data
    obj.data = me
    if old is not None and old.users == 0:
        bpy.data.meshes.remove(old)
    mi.show_viewport = True
    with suspended():
        L.frozen = True
        # ancorabile solo se la superficie aveva la posizione di riposo
        L.anchored = "os_rest" in me.attributes and "rest_position" in me.attributes
    update_layer(obj, context.scene)
    return len(me.vertices)


def unfreeze(context, obj):
    L = obj.os_layer
    if not L.frozen:
        return
    old = obj.data
    obj.data = bpy.data.meshes.new(obj.name)
    if old is not None and old.users == 0:
        bpy.data.meshes.remove(old)
    with suspended():
        L.frozen = False
        L.anchored = False
    update_layer(obj, context.scene)


# ==========================================================================
# Vento: fremito della chioma (varianti delle mesh LOD)
# ==========================================================================
#
# Le istanze restano istanze: il fremito deforma le mesh sorgente, condivise da
# tutti gli oggetti dello stesso tipo. Per non toccare gli originali (e per
# avere piu' fasi) ogni LOD usato dal layer ha K copie collegate (stessa mesh)
# con il modificatore "OS Flutter"; l'albero delle istanze ne sceglie una a caso
# per punto. Le copie appartengono al layer (os_flut_layer = uid del layer).

FLUTTER_COLLECTION = "OS Flutter Library"
FLUTTER_MOD = "OS Flutter"
_flut_keep = {}


def _layer_uid(obj):
    L = obj.os_layer
    taken = {o.os_layer.flutter_uid for o in bpy.data.objects if o != obj and is_layer(o)}
    uid = int(L.flutter_uid)
    if uid == 0 or uid in taken:
        rng = random.Random(zlib.crc32(obj.name.encode()))
        uid = rng.randint(1, 2 ** 30)
        while uid in taken:
            uid = rng.randint(1, 2 ** 30)
        L.flutter_uid = uid
    return uid


def _set_mod_input(md, ident, val):
    """Input del modificatore Geometry Nodes: IDProperty fino a 4.x, properties.inputs in 5.x."""
    try:
        cur = md[ident]
    except KeyError:
        md[ident] = val
        md.id_data.update_tag()
        return
    except TypeError:
        sock = getattr(md.properties.inputs, ident)
        cur = sock.value
        if not NB._same(tuple(cur) if hasattr(cur, "__len__") else cur, val):
            sock.value = val
        return
    if not NB._same(tuple(cur) if hasattr(cur, "__len__") else cur, val):
        # la scrittura dell'IDProperty non avvisa il depsgraph
        md[ident] = val
        md.id_data.update_tag()


def _base_mods(o):
    return [(m.name, m.type) for m in o.modifiers if m.name != FLUTTER_MOD]


def _flutter_variant(base, uid, j, scene):
    for o in bpy.data.objects:
        if o.get("os_flut_layer") == uid and o.get("os_flut_src") == base.name and o.get("os_flut_idx") == j:
            if o.type == base.type and _base_mods(o) == _base_mods(base):
                if o.data != base.data:
                    o.data = base.data
                return o
            bpy.data.objects.remove(o, do_unlink=True)
            break
    o = base.copy()
    o.name = "%s~fl%d" % (base.name, j)
    o.parent = None
    for m in [m for m in o.modifiers if m.name == FLUTTER_MOD]:
        o.modifiers.remove(m)
    for key in ("os_generated",):
        if key in o:
            del o[key]
    o["os_flut_layer"], o["os_flut_src"], o["os_flut_idx"] = uid, base.name, j
    _child_collection(scene, FLUTTER_COLLECTION, hide=True).objects.link(o)
    return o


def _flutter_geometry(base, xf):
    """Asse del tronco nello spazio della mesh (la Z del mondo riportata indietro dalla
    rotazione della sorgente), base, altezza e raggio della chioma lungo quell'asse."""
    q = (xf or base).matrix_world.to_quaternion()
    up = (q.inverted() @ Vector((0.0, 0.0, 1.0))).normalized()
    e1 = up.orthogonal().normalized()
    e2 = up.cross(e1).normalized()
    cs = [Vector(c) for c in base.bound_box]
    hs = [c.dot(up) for c in cs]
    rad = max((c - up * c.dot(up)).length for c in cs) * 0.75
    return up, e1, e2, min(hs), max(max(hs) - min(hs), 1e-4), max(rad, 1e-4)


def _flutter_item(obj, L, scene, it, k, P, nv, skip=()):
    """Sostituisce gli oggetti LOD dell'item con le varianti del fremito e ne aggiorna gli input."""
    resp = float(it.wind_response)
    uid = _layer_uid(obj)
    keep = _flut_keep.setdefault(uid, set())
    ng = NB.flutter_group()
    ids = {i.name: i.identifier for i in ng.interface.items_tree if getattr(i, "in_out", None) == 'INPUT'}
    smin, smax = sorted((it.scale_min, it.scale_max))
    done = {}
    for key in ("src", "lod1", "lod2", "lod3"):
        base = P[k + key]
        ok = base is not None and base.type == 'MESH' and resp > 0.0 and key not in skip
        if not ok:
            for j in range(1, nv):
                P[k + key + "_f%d" % j] = base
            continue
        if base.name not in done:
            xf = P[k + key + "_xf"]
            up, e1, e2, b0, h, rad = _flutter_geometry(base, xf)
            sc = max((xf or base).matrix_world.to_scale()) * (smin + smax) * 0.5
            variants = []
            for j in range(nv):
                o = _flutter_variant(base, uid, j, scene)
                keep.add(o.name)
                md = o.modifiers.get(FLUTTER_MOD)
                if md is None or md.type != 'NODES':
                    md = o.modifiers.new(FLUTTER_MOD, 'NODES')
                if md.node_group != ng:
                    md.node_group = ng
                vals = {
                    "Fase": j * 2.0 * math.pi / nv + 0.37 * j,
                    "Ampiezza": float(L.flutter_amount) / 100.0 * h * resp,
                    "Base": b0, "Altezza": h, "Raggio": rad,
                    "Lunghezza onda": float(L.flutter_size) / max(sc, 1e-4),
                    "Frequenza": float(L.flutter_frequency),
                    "Solo render": bool(L.flutter_render_only),
                    "Asse": tuple(up), "Asse X": tuple(e1), "Asse Y": tuple(e2),
                }
                for name, v in vals.items():
                    _set_mod_input(md, ids[name], v)
                variants.append(o)
            done[base.name] = variants
        variants = done[base.name]
        P[k + key] = variants[0]
        for j in range(1, nv):
            P[k + key + "_f%d" % j] = variants[j]


def flutter_cleanup(obj):
    """Elimina le varianti del layer non piu' usate dall'ultimo aggiornamento."""
    uid = obj.os_layer.flutter_uid
    if not uid:
        return
    keep = _flut_keep.get(uid, set())
    for o in [o for o in bpy.data.objects if o.get("os_flut_layer") == uid and o.name not in keep]:
        bpy.data.objects.remove(o, do_unlink=True)


# ==========================================================================
# Vento: foglie in volo
# ==========================================================================

LEAF_MATERIAL = "OS Leaf"
LEAF_MAX = 100000
_LEAF_WORDS = ("leaf", "leave", "foglia", "foglie", "foliage", "blatt", "laub", "feuill", "hoja", "needle",
               "aghi", "canopy", "chioma")
_NOT_COLOR = ("normal", "nrm", "nor_", "_nor", "rough", "spec", "disp", "height", "bump", "opac", "alpha",
              "mask", "_ao", "ao_", "occlu", "metal", "gloss", "transl", "trans_")
_crown_cache = {}


def leaf_material():
    mat = bpy.data.materials.get(LEAF_MATERIAL)
    if mat is not None:
        # fino alla 1.8.0 di sviluppo le foglie erano istanze: colore dall'istanziatore
        for n in (mat.node_tree.nodes if mat.node_tree else ()):
            if n.type == 'ATTRIBUTE' and n.attribute_name == "os_leaf_col" and n.attribute_type != 'GEOMETRY':
                n.attribute_type = 'GEOMETRY'
        return mat
    mat = bpy.data.materials.new(LEAF_MATERIAL)
    try:
        mat.use_nodes = True
    except Exception:
        pass
    mat.diffuse_color = (0.45, 0.3, 0.05, 1.0)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    att = nt.nodes.new('ShaderNodeAttribute')
    att.attribute_type = 'GEOMETRY'
    att.attribute_name = "os_leaf_col"
    dif = nt.nodes.new('ShaderNodeBsdfDiffuse')
    tra = nt.nodes.new('ShaderNodeBsdfTranslucent')
    mix = nt.nodes.new('ShaderNodeMixShader')
    mix.inputs[0].default_value = 0.35
    nt.links.new(att.outputs["Color"], dif.inputs["Color"])
    nt.links.new(att.outputs["Color"], tra.inputs["Color"])
    nt.links.new(dif.outputs[0], mix.inputs[1])
    nt.links.new(tra.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    att.location, dif.location, tra.location, mix.location, out.location = \
        (-500, 0), (-250, 80), (-250, -80), (-40, 0), (160, 0)
    return mat


def _is_leaf_material(mat):
    if mat is None:
        return False
    name = mat.name.lower()
    if any(w in name for w in _LEAF_WORDS):
        return True
    nt = mat.node_tree if getattr(mat, "use_nodes", True) else None
    if nt is None:
        return False
    for n in nt.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            a = n.inputs.get("Alpha")
            if a is not None and a.is_linked:
                return True
    return False


def _leaf_slots(obj):
    return [i for i, ms in enumerate(obj.material_slots) if _is_leaf_material(ms.material)]


def crown_span(it, low_obj, xf):
    """(quota minima, quota massima, raggio) della chioma a scala 1, nello spazio del mondo
    dell'oggetto non ruotato: facce con materiale foglia se ci sono, altrimenti la parte
    alta della mesh. Usa il LOD piu' leggero."""
    import numpy as np
    o = low_obj if (low_obj is not None and low_obj.type == 'MESH') else it.obj
    if o is None or o.type != 'MESH' or not o.data.vertices:
        return 0.0, 0.0, 0.0
    if float(it.wind_response) <= 0.0:
        return 0.0, 0.0, 0.0
    me = o.data
    m = (xf or o).matrix_world.to_3x3()
    key = (me.name, len(me.vertices), tuple(round(x, 5) for r in m for x in r))
    if key in _crown_cache:
        return _crown_cache[key]
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    leaf = _leaf_slots(o)
    sel = None
    if leaf and len(me.polygons):
        mi = np.empty(len(me.polygons), dtype=np.int32)
        me.polygons.foreach_get("material_index", mi)
        lp = np.isin(mi, leaf)
        if lp.any():
            lt = np.empty(len(me.polygons), dtype=np.int32)
            me.polygons.foreach_get("loop_total", lt)
            lv = np.empty(len(me.loops), dtype=np.int32)
            me.loops.foreach_get("vertex_index", lv)
            mask = np.repeat(lp, lt)
            sel = np.unique(lv[mask])
    pts = co if sel is None else co[sel]
    if len(pts) > 20000:
        pts = pts[np.random.default_rng(1).choice(len(pts), 20000, replace=False)]
    w = pts @ np.array(m, dtype=np.float32).T
    z = w[:, 2]
    if sel is None:
        zmin, zmax = float(np.min(co @ np.array(m, dtype=np.float32).T, axis=0)[2]), float(z.max())
        lo, hi = zmin + 0.45 * (zmax - zmin), zmin + 0.95 * (zmax - zmin)
    else:
        lo, hi = float(np.percentile(z, 10)), float(np.percentile(z, 95))
    rad = float(np.percentile(np.hypot(w[:, 0], w[:, 1]), 80)) * 0.8
    res = (lo, max(hi, lo + 1e-3), rad)
    _crown_cache[key] = res
    return res


def wind_consts(L):
    """Costanti della formula del vento (nodes_builder._wind_tilt)."""
    a = float(L.wind_direction)
    tau = 2.0 * math.pi
    s, lean = float(L.wind_strength), float(L.wind_lean)
    om = tau * float(L.wind_frequency)
    kw = tau / max(float(L.wind_wavelength), 1e-3)
    g = float(L.wind_gust)
    return {
        "w_dir": (math.cos(a), math.sin(a), 0.0), "w_perp": (-math.sin(a), math.cos(a), 0.0),
        "w_om": om, "w_k": kw, "w_jit": tau * float(L.wind_variation),
        # raffiche: inviluppo piu' lento e piu' largo che scorre nel verso del vento
        "w_om2": om * 0.31, "w_k2": kw * 0.37, "w_gh": g * 0.5, "w_g1": 1.0 - g * 0.5,
        "w_a": s * (1.0 - lean), "w_b": s * lean,
        "w_om3": om * 2.7, "w_c": s * float(L.wind_turbulence),
    }


# frazione dei campioni di frenata sopra la quale il distacco e' certo (curva normalizzata)
LEAF_RELEASE_PCT = 90.0
_release_cache = {}


def leaf_release(W, sync):
    """Distacco delle foglie: (1/frenata di riferimento, probabilita' media di nascita).

    Replica in numpy la formula del vento dei nodi (_wind_tilt) e la frenata calcolata
    alla nascita di una foglia (differenze finite di passo LEAF_DT) su molti istanti,
    posizioni e alberi a caso. La frenata di riferimento e' il percentile
    LEAF_RELEASE_PCT; la probabilita' media serve a tenere il numero di foglie emesse
    al secondo uguale a quello richiesto qualunque sia la sincronizzazione.
    """
    import numpy as np
    from . import nodes_builder as NB
    key = (tuple(round(float(W[k]), 6) for k in ("w_om", "w_k", "w_jit", "w_om2", "w_k2", "w_gh", "w_g1",
                                                   "w_a", "w_b", "w_om3", "w_c")), round(float(sync), 4))
    if key in _release_cache:
        return _release_cache[key]
    om, k, jit, om2, k2, gh, g1, wa, wb, om3, wc = key[0]
    rng = np.random.default_rng(7)
    n = 40000
    t = rng.uniform(0.0, 600.0, n)
    x = rng.uniform(-500.0, 500.0, n)
    rw = rng.uniform(0.0, 1.0, n)
    sc = rw * 0.4 + 0.8

    def tilt(tt):
        env = np.sin(tt * om2 - x * k2) * gh + g1
        along = env * (np.sin(tt * om + rw * jit - x * k) * wa + wb)
        cross = np.sin(tt * om3 + rw * 45.9) * wc
        return np.stack((along, cross), 1) * sc[:, None]

    dt = NB.LEAF_DT
    tm, t0, tp = tilt(t - dt), tilt(t), tilt(t + dt)
    w = (tp - tm) * (0.5 / dt)
    acc = (tp + tm - 2.0 * t0) / (dt * dt)
    wn = np.maximum(np.linalg.norm(w, axis=1), 1e-6)
    brake = np.maximum(-(acc * w).sum(1) / wn, 0.0)
    d = brake * (w[:, 0] / wn * 0.5 + 0.5)
    ref = float(np.percentile(d, LEAF_RELEASE_PCT))
    if ref < 1e-9:
        inv, shape = 0.0, np.zeros(n)
    else:
        inv = 1.0 / ref
        shape = np.minimum(d * inv, 1.0) ** NB.LEAF_PEAK_EXP
    mean = float(np.mean(1.0 + (shape - 1.0) * float(sync)))
    res = (inv, max(mean, 0.02))
    if len(_release_cache) > 64:
        _release_cache.clear()
    _release_cache[key] = res
    return res


def leaf_budget(L):
    """(particelle, foglie emesse al secondo davvero, probabilita' media di distacco)."""
    _inv, mean = leaf_release(wind_consts(L), L.leaves_sync)
    want = max(L.leaves_rate, 0.0) * L.leaves_lifetime / mean
    n = int(min(math.ceil(want), LEAF_MAX))
    life = max(float(L.leaves_lifetime), 0.1)
    return n, n * mean / life, mean


def leaf_params(L, seed):
    W = wind_consts(L)
    inv, _mean = leaf_release(W, L.leaves_sync)
    n, _rate, _m = leaf_budget(L)
    a = float(L.wind_direction)
    ncol = max(1, min(int(L.leaf_ncol) or 6, 6))
    P = {
        "lf_n": n, "lf_life": max(float(L.leaves_lifetime), 0.1), "lf_size": float(L.leaves_size),
        "lf_sync": float(L.leaves_sync), "lf_decinv": inv, "lf_tau": max(float(L.leaves_inertia), 0.05),
        "lf_thick": float(L.leaves_spread),
        "lf_chaos": float(L.leaves_chaos), "lf_fall": tuple(L.leaves_velocity), "lf_solo": bool(L.leaves_solo),
        # deriva orizzontale: ~2.4 m/s a 8 gradi di intensita', ~6 m/s a 24
        "lf_vw": (0.6 + 0.22 * math.degrees(L.wind_strength)) * float(L.leaves_drift),
        "lf_ncol": float(ncol), "lf_mat": leaf_material(),
        "w_dir": (math.cos(a), math.sin(a), 0.0), "w_perp": (-math.sin(a), math.cos(a), 0.0),
    }
    for j in range(6):
        P["lf_c%d" % j] = tuple(getattr(L, "leaf_col%d" % min(j, ncol - 1)))
    P.update(W)
    for i, key in enumerate(("seed_lfu", "seed_lfa", "seed_lfb", "seed_lfc", "seed_lfs", "seed_lfspin",
                             "seed_lfrot", "seed_lfd")):
        P[key] = seed + 51 + i
    return P


def _srgb_to_linear(c):
    import numpy as np
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _material_colors(mat):
    """Pixel (lineari) delle texture colore del materiale foglia, o il Base Color."""
    import numpy as np
    out = []
    nt = mat.node_tree if mat and getattr(mat, "use_nodes", True) else None
    if nt is None:
        return out
    for n in nt.nodes:
        if n.type != 'TEX_IMAGE' or n.image is None:
            continue
        img = n.image
        if any(w in (img.name + " " + img.filepath).lower() for w in _NOT_COLOR):
            continue
        if img.colorspace_settings.name.lower() in ("non-color", "raw", "linear"):
            continue
        try:
            if not img.has_data:
                img.reload()
            tmp = img.copy()
            try:
                tmp.scale(48, 48)
                px = np.empty(48 * 48 * 4, dtype=np.float32)
                tmp.pixels.foreach_get(px)
            finally:
                bpy.data.images.remove(tmp)
        except Exception:
            continue
        px = px.reshape(-1, 4)
        px = px[(px[:, 3] > 0.5) & (px[:, :3].max(axis=1) > 0.04)]
        if len(px):
            rgb = px[:, :3]
            if not img.is_float:
                rgb = _srgb_to_linear(rgb)
            out.append(rgb)
    if not out:
        for n in nt.nodes:
            if n.type == 'BSDF_PRINCIPLED':
                bc = n.inputs.get("Base Color")
                if bc is not None and not bc.is_linked:
                    out.append(np.array([bc.default_value[:3]], dtype=np.float32))
    return out


def sample_leaf_colors(obj):
    """Palette di 6 colori (k-means) dai materiali foglia degli oggetti del layer.
    Ritorna il numero di colori trovati (0 = palette di default invariata)."""
    import numpy as np
    L = obj.os_layer
    mats = set()
    for it in L.items:
        if it.obj is None or not it.enabled or it.wind_response <= 0.0:
            continue
        for ms in it.obj.material_slots:
            if _is_leaf_material(ms.material):
                mats.add(ms.material)
    data = []
    for m in sorted(mats, key=lambda m: m.name):
        data.extend(_material_colors(m))
    if not data:
        return 0
    x = np.concatenate(data).astype(np.float32)
    rng = np.random.default_rng(7)
    if len(x) > 6000:
        x = x[rng.choice(len(x), 6000, replace=False)]
    k = min(6, len(x))
    cen = x[rng.choice(len(x), k, replace=False)]
    for _ in range(12):
        lab = np.argmin(((x[:, None, :] - cen[None, :, :]) ** 2).sum(-1), axis=1)
        for j in range(k):
            if (lab == j).any():
                cen[j] = x[lab == j].mean(axis=0)
    cnt = np.bincount(lab, minlength=k).astype(np.float64)
    # centri quasi uguali fusi, colori rari (bordi sfumati della texture) scartati
    groups = []
    for j in np.argsort(-cnt):
        for g in groups:
            if np.abs(cen[g[0]] - cen[j]).max() < 0.03:
                g.append(j)
                break
        else:
            groups.append([j])
    cols = [(cnt[g].sum(), (cen[g] * cnt[g, None]).sum(0) / max(cnt[g].sum(), 1.0)) for g in groups]
    cols = [c for c in cols if c[0] >= 0.05 * len(x)] or cols[:1]
    # i 6 posti della palette divisi in proporzione all'area di ogni colore:
    # le foglie scelgono un posto a caso, quindi i colori escono con la stessa frequenza
    tot = sum(c[0] for c in cols)
    slots = [max(1, int(round(6 * c[0] / tot))) for c in cols] if len(cols) > 1 else [1]
    while sum(slots) > 6:
        slots[slots.index(max(slots))] -= 1
    pal = [c[1] for c, s in zip(cols, slots) for _ in range(s)]
    with suspended():
        for j in range(6):
            setattr(L, "leaf_col%d" % j, tuple(float(min(max(v, 0.0), 1.0)) for v in pal[j % len(pal)]))
        L.leaf_ncol = len(pal)
    return len(cols)
