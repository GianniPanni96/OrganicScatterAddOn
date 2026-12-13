# SPDX-License-Identifier: GPL-3.0-or-later
"""Preset di distribuzione (mappe di densita' naturali) e di trasformazione,
con miniature generate proceduralmente per la galleria della UI."""

from math import radians

import bpy

from . import core

# Valori di default di tutte le maschere: un preset parte sempre da qui.
MASK_DEFAULTS = {
    "noise_use": False, "noise_strength": 1.0, "noise_size": 8.0, "noise_coverage": 0.5,
    "noise_softness": 0.5, "noise_detail": 3.0, "noise_invert": False,
    "clump_use": False, "clump_strength": 1.0, "clump_shape": 'BLOB', "clump_cell": 20.0,
    "clump_radius": 7.0, "clump_ring_width": 1.5, "clump_softness": 0.6, "clump_fill": 0.8,
    "clump_irregularity": 0.5, "clump_invert": False,
    "slope_use": False, "slope_strength": 1.0, "slope_min": 0.0, "slope_max": radians(35),
    "slope_falloff": radians(8),
    "alt_use": False, "alt_strength": 1.0, "alt_relative": True, "alt_min_rel": 0.0,
    "alt_max_rel": 0.7, "alt_falloff_rel": 0.1,
    "prox_use": False, "prox_strength": 1.0, "prox_mode": 'ATTRACT', "prox_distance": 2.0, "prox_falloff": 6.0,
    "scale_by_density": 0.3,
}

# (id, nome, descrizione, valori)
DENSITY_PRESETS = [
    ("UNIFORM", "Uniforme", "Distribuzione omogenea con distanza minima naturale. Base per prati curati, campi coltivati", {
        "method": 'POISSON', "scale_by_density": 0.0,
    }),
    ("MEADOW", "Prato naturale", "Densita' che varia dolcemente a grandi macchie, come un prato spontaneo", {
        "noise_use": True, "noise_size": 9.0, "noise_coverage": 0.75, "noise_softness": 0.85,
        "noise_detail": 3.0, "noise_strength": 0.8, "slope_use": True, "slope_max": radians(40),
        "slope_falloff": radians(12),
    }),
    ("CLUMPED_FOREST", "Bosco a nuclei", "Alberi raggruppati in nuclei irregolari con spazi aperti: tipico di boschi misti e rinnovazione naturale", {
        "clump_use": True, "clump_cell": 28.0, "clump_radius": 11.0, "clump_softness": 0.7, "clump_fill": 0.75,
        "clump_irregularity": 0.6, "noise_use": True, "noise_size": 18.0, "noise_coverage": 0.65,
        "noise_softness": 0.7, "noise_strength": 0.5, "slope_use": True, "slope_max": radians(42),
        "slope_falloff": radians(10), "scale_by_density": 0.45,
    }),
    ("CLEARINGS", "Radure", "Copertura continua interrotta da radure tondeggianti (sottobosco, prati alberati)", {
        "clump_use": True, "clump_invert": True, "clump_cell": 30.0, "clump_radius": 8.0, "clump_softness": 0.6,
        "clump_fill": 0.55, "clump_irregularity": 0.7, "noise_use": True, "noise_size": 6.0,
        "noise_coverage": 0.8, "noise_softness": 0.8, "noise_strength": 0.5,
    }),
    ("PATCHY_SCRUB", "Macchia a chiazze", "Chiazze nette e frastagliate, come macchia mediterranea o arbusti su suolo povero", {
        "noise_use": True, "noise_size": 5.0, "noise_coverage": 0.42, "noise_softness": 0.2, "noise_detail": 5.0,
        "scale_by_density": 0.5,
    }),
    ("COLONIES", "Colonie", "Piccoli gruppi fitti e separati, come felci, cespi d'erba o funghi", {
        "clump_use": True, "clump_cell": 3.5, "clump_radius": 1.2, "clump_softness": 0.8, "clump_fill": 0.7,
        "clump_irregularity": 0.8, "scale_by_density": 0.6,
    }),
    ("FAIRY_RING", "Anelli", "Crescita ad anello (cerchi delle streghe, crescita clonale centrifuga)", {
        "clump_use": True, "clump_shape": 'RING', "clump_cell": 14.0, "clump_radius": 3.5, "clump_ring_width": 1.2,
        "clump_softness": 0.5, "clump_fill": 0.6, "clump_irregularity": 0.3,
    }),
    ("SCREE", "Ghiaione", "Rocce e detriti che si accumulano sui pendii ripidi e al piede delle pareti", {
        "slope_use": True, "slope_min": radians(22), "slope_max": radians(75), "slope_falloff": radians(12),
        "noise_use": True, "noise_size": 4.0, "noise_coverage": 0.6, "noise_softness": 0.5, "noise_strength": 0.7,
        "scale_by_density": 0.2,
    }),
    ("FLAT_MOSS", "Pianori", "Solo sulle zone pianeggianti (muschio, acqua stagnante, erba fitta)", {
        "slope_use": True, "slope_max": radians(14), "slope_falloff": radians(8),
        "noise_use": True, "noise_size": 2.5, "noise_coverage": 0.7, "noise_softness": 0.6, "noise_strength": 0.5,
    }),
    ("TREELINE", "Limite del bosco", "Densita' che si dirada salendo di quota fino a sparire, con nuclei sparsi vicino al limite", {
        "alt_use": True, "alt_relative": True, "alt_min_rel": 0.0, "alt_max_rel": 0.55, "alt_falloff_rel": 0.2,
        "clump_use": True, "clump_cell": 25.0, "clump_radius": 12.0, "clump_softness": 0.8, "clump_fill": 0.85,
        "clump_strength": 0.6, "slope_use": True, "slope_max": radians(45), "scale_by_density": 0.6,
    }),
    ("VALLEY", "Fondovalle", "Concentrata nelle zone basse e umide, rada sui rilievi", {
        "alt_use": True, "alt_relative": True, "alt_min_rel": 0.0, "alt_max_rel": 0.3, "alt_falloff_rel": 0.25,
        "noise_use": True, "noise_size": 10.0, "noise_coverage": 0.7, "noise_softness": 0.7, "noise_strength": 0.5,
        "slope_use": True, "slope_max": radians(30),
    }),
    ("RIPARIAN", "Ripariale", "Si addensa vicino a un oggetto (fiume, lago, curva): imposta l'oggetto nella maschera Prossimita'", {
        "prox_use": True, "prox_mode": 'ATTRACT', "prox_distance": 1.5, "prox_falloff": 12.0,
        "noise_use": True, "noise_size": 5.0, "noise_coverage": 0.65, "noise_softness": 0.6, "noise_strength": 0.6,
    }),
    ("PATH_CLEAR", "Lungo i sentieri", "Lascia libera una fascia attorno a sentieri o edifici: imposta l'oggetto nella maschera Prossimita'", {
        "prox_use": True, "prox_mode": 'REPEL', "prox_distance": 1.0, "prox_falloff": 2.5,
        "noise_use": True, "noise_size": 7.0, "noise_coverage": 0.75, "noise_softness": 0.8, "noise_strength": 0.5,
    }),
    ("SPARSE_STEPPE", "Steppa rada", "Pochi elementi isolati in grandi macchie: ambienti aridi, steppa, alta quota", {
        "noise_use": True, "noise_size": 25.0, "noise_coverage": 0.35, "noise_softness": 0.9, "noise_detail": 2.0,
        "clump_use": True, "clump_cell": 6.0, "clump_radius": 2.0, "clump_softness": 1.0, "clump_fill": 0.5,
        "clump_strength": 0.7, "scale_by_density": 0.5,
    }),
]

PRESET_LOOKUP = {p[0]: p for p in DENSITY_PRESETS}

# Trasformazioni per tipologia di oggetto
TRANSFORM_PRESETS = {
    "TREES": ("Alberi", "Verticali, leggera inclinazione, grande variazione di scala", 'OUTLINER_OB_FORCE_FIELD', {
        "scale_min": 0.75, "scale_max": 1.3, "scale_jitter": 0.06, "align_normal": 0.0,
        "rot_z": radians(360), "tilt": radians(3), "sink": -0.05, "wind_response": 0.6, "leaves_emit": True}),
    "BUSHES": ("Cespugli", "Seguono un po' il terreno, forma variabile", 'MESH_ICOSPHERE', {
        "scale_min": 0.6, "scale_max": 1.4, "scale_jitter": 0.15, "align_normal": 0.3,
        "rot_z": radians(360), "tilt": radians(6), "sink": -0.03, "wind_response": 0.8, "leaves_emit": False}),
    "GRASS": ("Erba e piante", "Allineate parzialmente al terreno, inclinazioni casuali", 'STRANDS', {
        "scale_min": 0.6, "scale_max": 1.25, "scale_jitter": 0.18, "align_normal": 0.6,
        "rot_z": radians(360), "tilt": radians(12), "sink": 0.0, "wind_response": 1.2, "leaves_emit": False}),
    "ROCKS": ("Rocce", "Orientamento libero, parzialmente interrate, forme molto variate", 'MESH_ICOSPHERE', {
        "scale_min": 0.35, "scale_max": 1.6, "scale_jitter": 0.3, "align_normal": 1.0,
        "rot_z": radians(360), "tilt": radians(40), "sink": -0.15, "wind_response": 0.0, "leaves_emit": False}),
    "DEBRIS": ("Detriti e foglie", "Appoggiati sulla superficie, rotazione libera sul piano", 'FORCE_TURBULENCE', {
        "scale_min": 0.5, "scale_max": 1.5, "scale_jitter": 0.2, "align_normal": 1.0,
        "rot_z": radians(360), "tilt": radians(8), "sink": 0.0, "wind_response": 0.2, "leaves_emit": False}),
}


# Vento: intensita' (angolo), piega costante, frequenza (Hz), dimensione onde (m),
# raffiche, turbolenza, variazione; fremito chioma: ampiezza (% altezza), frequenza (Hz)
WIND_PRESETS = {
    "CALM": ("Aria calma", "Movimento appena percettibile, lento e irregolare", 'FORCE_HARMONIC', {
        "wind_strength": radians(2.0), "wind_lean": 0.0, "wind_frequency": 0.25, "wind_wavelength": 25.0,
        "wind_gust": 0.2, "wind_turbulence": 0.3, "wind_variation": 0.6,
        "flutter_amount": 1.1, "flutter_frequency": 0.7}),
    "BREEZE": ("Brezza", "Ondeggiamento leggero e regolare", 'FORCE_WIND', {
        "wind_strength": radians(5.0), "wind_lean": 0.2, "wind_frequency": 0.35, "wind_wavelength": 18.0,
        "wind_gust": 0.4, "wind_turbulence": 0.25, "wind_variation": 0.4,
        "flutter_amount": 2.2, "flutter_frequency": 0.9}),
    "MODERATE": ("Vento moderato", "Piega costante e onde ben visibili sul campo", 'FORCE_WIND', {
        "wind_strength": radians(10.0), "wind_lean": 0.4, "wind_frequency": 0.5, "wind_wavelength": 14.0,
        "wind_gust": 0.5, "wind_turbulence": 0.25, "wind_variation": 0.3,
        "flutter_amount": 3.5, "flutter_frequency": 1.1}),
    "GUSTY": ("Raffiche", "Calma alternata a colpi di vento che attraversano il campo", 'FORCE_TURBULENCE', {
        "wind_strength": radians(14.0), "wind_lean": 0.3, "wind_frequency": 0.6, "wind_wavelength": 10.0,
        "wind_gust": 0.9, "wind_turbulence": 0.35, "wind_variation": 0.3,
        "flutter_amount": 4.8, "flutter_frequency": 1.3}),
    "STORM": ("Tempesta", "Oggetti molto piegati, oscillazioni rapide e caotiche", 'FORCE_FORCE', {
        "wind_strength": radians(24.0), "wind_lean": 0.6, "wind_frequency": 0.9, "wind_wavelength": 8.0,
        "wind_gust": 0.8, "wind_turbulence": 0.5, "wind_variation": 0.2,
        "flutter_amount": 6.6, "flutter_frequency": 1.6}),
}


def apply_wind_preset(obj, key, update=True):
    p = WIND_PRESETS.get(key)
    if p is None or not core.is_layer(obj):
        return
    L = obj.os_layer
    with core.suspended():
        for k, v in p[3].items():
            setattr(L, k, v)
        L.wind_use = True
        if L.wind_preset != key:
            L.wind_preset = key
    if update:
        core.on_prop_update(obj, bpy.context)


def apply_transform_preset(item, key):
    vals = TRANSFORM_PRESETS[key][3]
    with core.suspended():
        for k, v in vals.items():
            setattr(item, k, v)


def apply_density_preset(obj, key, update=True):
    p = PRESET_LOOKUP.get(key)
    if p is None or not core.is_layer(obj):
        return
    L = obj.os_layer
    vals = dict(MASK_DEFAULTS)
    vals.update(p[3])
    with core.suspended():
        for k, v in vals.items():
            try:
                setattr(L, k, v)
            except (AttributeError, TypeError):
                pass
        if L.density_preset != key:
            L.density_preset = key
    if update:
        core.on_prop_update(obj, bpy.context)


# ==========================================================================
# Miniature procedurali
# ==========================================================================

_pcoll = None
_enum_cache = []
THUMB = 128
WORLD = 90.0  # metri rappresentati in una miniatura


def _hash(ix, iy, seed):
    import numpy as np
    n = (ix.astype(np.int64) * 374761393 + iy.astype(np.int64) * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    n = n ^ (n >> 16)
    return n.astype(np.float64) / 4294967295.0


def _vnoise(x, y, seed):
    import numpy as np
    xi, yi = np.floor(x), np.floor(y)
    xf, yf = x - xi, y - yi
    u = xf * xf * (3 - 2 * xf)
    v = yf * yf * (3 - 2 * yf)
    a = _hash(xi, yi, seed)
    b = _hash(xi + 1, yi, seed)
    c = _hash(xi, yi + 1, seed)
    d = _hash(xi + 1, yi + 1, seed)
    return (a + (b - a) * u) + ((c + (d - c) * u) - (a + (b - a) * u)) * v


def _fbm(x, y, scale, octaves, seed):
    total, amp, norm, f = 0.0, 1.0, 0.0, scale
    for o in range(max(int(octaves), 1)):
        total = total + amp * _vnoise(x * f, y * f, seed + o * 17)
        norm += amp
        amp *= 0.55
        f *= 2.0
    v = total / norm
    return (v - 0.5) * 1.9 + 0.5  # contrasto simile al Noise di Blender


def _smooth(e0, e1, x):
    import numpy as np
    t = np.clip((x - e0) / np.where(abs(e1 - e0) < 1e-9, 1e-9, e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def _voronoi(x, y, cell, seed):
    import numpy as np
    cx, cy = np.floor(x / cell), np.floor(y / cell)
    best = np.full(x.shape, 1e9)
    rnd = np.zeros(x.shape)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            gx, gy = cx + dx, cy + dy
            px = (gx + _hash(gx, gy, seed)) * cell
            py = (gy + _hash(gx, gy, seed + 1)) * cell
            d = np.hypot(x - px, y - py)
            m = d < best
            best = np.where(m, d, best)
            rnd = np.where(m, _hash(gx, gy, seed + 2), rnd)
    return best, rnd


def _density_map(vals, x, y, height, slope_deg):
    import numpy as np
    v = dict(MASK_DEFAULTS)
    v.update(vals)
    m = np.ones(x.shape)

    def strength(f, s):
        return f * s + (1 - s)

    if v["noise_use"]:
        n = _fbm(x, y, 1.0 / v["noise_size"], 1 + v["noise_detail"] * 0.6, 3)
        t = 0.72 - 0.44 * v["noise_coverage"]
        soft = 0.01 + 0.2 * v["noise_softness"]
        f = _smooth(t - soft, t + soft, n)
        if v["noise_invert"]:
            f = 1 - f
        m *= strength(f, v["noise_strength"])
    if v["clump_use"]:
        S = v["clump_cell"]
        dd = v["clump_irregularity"] * S * 0.7
        ox = (_fbm(x, y, 1.6 / S, 2, 11) - 0.5) * dd
        oy = (_fbm(x, y, 1.6 / S, 2, 12) - 0.5) * dd
        d, r = _voronoi(x + ox, y + oy, S, 5)
        soft = v["clump_softness"]
        if v["clump_shape"] == 'RING':
            w = v["clump_ring_width"] * 0.5
            d = np.abs(d - v["clump_radius"])
            f = 1 - _smooth(w * (1 - 0.9 * soft), w + 1e-3, d)
        else:
            R = v["clump_radius"]
            f = 1 - _smooth(R * (1 - 0.9 * soft), R * (1 + 0.1 * soft) + 1e-3, d)
        f = f * (r < v["clump_fill"])
        if v["clump_invert"]:
            f = 1 - f
        m *= strength(f, v["clump_strength"])
    if v["slope_use"]:
        lo, hi = np.degrees(v["slope_min"]), np.degrees(v["slope_max"])
        fa = max(np.degrees(v["slope_falloff"]), 1e-3)
        f = (_smooth(lo - fa, lo, slope_deg) if lo > 0.01 else 1.0) * (1 - _smooth(hi, hi + fa, slope_deg))
        m *= strength(f, v["slope_strength"])
    if v["alt_use"]:
        lo, hi, fa = v["alt_min_rel"], v["alt_max_rel"], max(v["alt_falloff_rel"], 1e-3)
        f = (_smooth(lo - fa, lo, height) if lo > 0.001 else 1.0) * (1 - _smooth(hi, hi + fa, height))
        m *= strength(f, v["alt_strength"])
    if v["prox_use"]:
        # "fiume" sinuoso sintetico
        cy = WORLD * 0.5 + np.sin(x / WORLD * 6.0) * WORLD * 0.12
        d = np.abs(y - cy)
        d0, d1 = v["prox_distance"], v["prox_distance"] + max(v["prox_falloff"], 1e-3)
        f = 1 - _smooth(d0, d1, d) if v["prox_mode"] == 'ATTRACT' else _smooth(d0, d1, d)
        m *= strength(f, v["prox_strength"])
    return m


def _thumbnail(vals):
    import numpy as np
    W = THUMB
    lin = (np.arange(W) + 0.5) / W * WORLD
    x, y = np.meshgrid(lin, lin)
    terrain = any(vals.get(k) for k in ("slope_use", "alt_use"))
    if terrain:
        h = _fbm(x, y, 1.0 / 55.0, 4, 99)
        h = np.clip((h - h.min()) / max(h.max() - h.min(), 1e-6), 0, 1)
        elev = h * WORLD * 0.45
        gy, gx = np.gradient(elev, WORLD / W)
        slope = np.degrees(np.arctan(np.hypot(gx, gy)))
        shade = np.clip(0.55 + (gx - gy) * 0.35, 0.25, 1.0)
    else:
        h = np.zeros(x.shape)
        slope = np.zeros(x.shape)
        shade = np.ones(x.shape) * 0.8
    dens = _density_map(vals, x, y, h, slope)

    # sfondo: terreno
    base = np.stack([0.16 + 0.10 * h, 0.13 + 0.06 * h, 0.09 + 0.03 * h], -1) * shade[..., None]
    if vals.get("prox_use"):
        cy = WORLD * 0.5 + np.sin(x / WORLD * 6.0) * WORLD * 0.12
        river = np.abs(y - cy) < 1.2
        base[river] = (0.15, 0.35, 0.6) if vals.get("prox_mode", 'ATTRACT') == 'ATTRACT' else (0.55, 0.45, 0.3)
    img = base.copy()

    # punti: jitter grid + rejection sulla densita'
    rng = np.random.default_rng(7)
    step = 3
    gx_, gy_ = np.meshgrid(np.arange(0, W, step), np.arange(0, W, step))
    px = np.clip((gx_ + rng.random(gx_.shape) * step).astype(int), 0, W - 2)
    py = np.clip((gy_ + rng.random(gy_.shape) * step).astype(int), 0, W - 2)
    keep = rng.random(px.shape) < dens[py, px]
    col = np.array((0.45, 0.85, 0.35))
    for ox in (0, 1):
        for oy in (0, 1):
            img[py[keep] + oy, px[keep] + ox] = col * (0.8 + 0.2 * ox)
    rgba = np.concatenate([img, np.ones((W, W, 1))], -1)
    rgba = rgba[::-1]  # Blender: origine in basso
    return rgba.astype(np.float32).ravel()


def _build_previews():
    global _pcoll
    import bpy.utils.previews
    _pcoll = bpy.utils.previews.new()
    for pid, name, desc, vals in DENSITY_PRESETS:
        try:
            pv = _pcoll.new(pid)
            px = _thumbnail(vals)
            pv.image_size = (THUMB, THUMB)
            pv.image_pixels_float = px
        except Exception as e:  # pragma: no cover - es. ambienti senza GPU
            print("[Organic Scatter] miniatura %s non generata: %s" % (pid, e))


def density_enum_items():
    global _enum_cache
    if _enum_cache:
        return _enum_cache
    items = []
    for i, (pid, name, desc, _) in enumerate(DENSITY_PRESETS):
        icon = 0
        if _pcoll is not None and pid in _pcoll:
            icon = _pcoll[pid].icon_id
        items.append((pid, name, desc, icon, i))
    _enum_cache = items
    return items


def register():
    try:
        _build_previews()
    except Exception as e:
        print("[Organic Scatter] anteprime non disponibili:", e)


def unregister():
    global _pcoll, _enum_cache
    _enum_cache = []
    if _pcoll is not None:
        import bpy.utils.previews
        bpy.utils.previews.remove(_pcoll)
        _pcoll = None
