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
        a = float(L.wind_direction)
        tau = 2.0 * math.pi
        s, lean = float(L.wind_strength), float(L.wind_lean)
        om = tau * float(L.wind_frequency)
        kw = tau / max(float(L.wind_wavelength), 1e-3)
        g = float(L.wind_gust)
        P.update({
            "seed_wind": seed + 41,
            "w_dir": (math.cos(a), math.sin(a), 0.0), "w_perp": (-math.sin(a), math.cos(a), 0.0),
            "w_om": om, "w_k": kw, "w_jit": tau * float(L.wind_variation),
            # raffiche: inviluppo piu' lento e piu' largo che scorre nel verso del vento
            "w_om2": om * 0.31, "w_k2": kw * 0.37, "w_gh": g * 0.5, "w_g1": 1.0 - g * 0.5,
            "w_a": s * (1.0 - lean), "w_b": s * lean,
            "w_om3": om * 2.7, "w_c": s * float(L.wind_turbulence),
        })
    if sig["follow"] or sig["occl"]:
        P.update(surface_params(L))
    P["bb_dist"] = float(L.bb_distance) if cam is not None else BIG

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
    isig, iP = inst_params(obj, L, scene)
    NB.apply(mi.node_group, isig, iP, NB.build_inst, force)
    NB.ensure_lens_driver(mi.node_group, active_camera(L, scene))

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


def scatter_collection(scene):
    """Collezione dei layer di QUESTA scena. Mai condivisa tra scene: una
    collezione collegata a piu' scene porterebbe gli scatter di una nelle altre."""
    S = scene.os_settings

    def own(c):
        try:
            return c is not None and collection_scenes(c) == [scene]
        except ReferenceError:
            return False

    if own(S.scatter_collection):
        return S.scatter_collection
    legacy = bpy.data.collections.get(SCATTER_COLLECTION)
    if own(legacy):
        S.scatter_collection = legacy
        return legacy
    col = bpy.data.collections.new("%s [%s]" % (SCATTER_COLLECTION, scene.name))
    scene.collection.children.link(col)
    S.scatter_collection = col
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
