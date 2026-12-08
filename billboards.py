# SPDX-License-Identifier: GPL-3.0-or-later
"""Billboard multi-vista renderizzati con Cycles.

Pipeline per ogni oggetto sorgente (N viste attorno all'asse Z, in un atlas
orizzontale):

* **albedo**      pass Diffuse Color, alpha dal Combined (un-premoltiplicato,
                  edge padding, sRGB)
* **normal**      normale in spazio tangente del piano del billboard (OpenGL,
                  +Y in alto: quella che si aspetta il nodo Normal Map)
* **gnormal**     normale globale in spazio oggetto (per motori esterni o
                  shading personalizzato)
* **translucency** render separato con una sola luce alle spalle dell'oggetto:
                  le facce visibili non sono illuminate direttamente, quindi la
                  luce che arriva in camera e' solo quella trasmessa
                  (traslucenza / subsurface). Normalizzata 0-1.

Convenzione viste: la vista k mostra l'oggetto visto dall'azimut locale
``-90deg + k * 360/N``. Il Geometry Nodes calcola per ogni istanza l'azimut
della camera nello spazio dell'istanza e salva l'indice nell'attributo
``os_bb_view``, letto dal materiale (Attribute > Instancer).
"""

import math
import os

import bpy
from mathutils import Matrix

from . import core, lods

VIEW_ATTR = "os_bb_view"
MAPS = ("albedo", "normal", "gnormal", "translucency")
TRANSLUCENCY_SUN = 4.0


# --------------------------------------------------------------------------
# Lettura EXR multipart (OpenImageIO e' incluso in Blender)
# --------------------------------------------------------------------------

def _read_exr(path):
    import numpy as np
    import OpenImageIO as oiio
    inp = oiio.ImageInput.open(path)
    if inp is None:
        raise RuntimeError("Impossibile leggere %s: %s" % (path, oiio.geterror()))
    passes = {}
    try:
        i = 0
        while inp.seek_subimage(i, 0):
            spec = inp.spec()
            px = inp.read_image(i, 0, 0, spec.nchannels, "float")
            if px is None:
                raise RuntimeError(inp.geterror())
            px = np.asarray(px).reshape(spec.height, spec.width, spec.nchannels)
            for ci, cn in enumerate(spec.channelnames):
                parts = cn.split(".")
                pname = parts[-2] if len(parts) >= 2 else "Combined"
                passes.setdefault(pname, []).append(px[..., ci])
            i += 1
    finally:
        inp.close()
    return {k: np.stack(v, -1) for k, v in passes.items()}


# --------------------------------------------------------------------------
# Elaborazione immagini
# --------------------------------------------------------------------------

def _linear_to_srgb(c):
    import numpy as np
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1.0 / 2.4) - 0.055)


def _dilate(rgb, alpha, iterations=12):
    """Edge padding: estende i colori nei pixel trasparenti (niente aloni scuri col mipmapping)."""
    import numpy as np
    rgb = rgb.copy()
    filled = alpha > 0.01
    for _ in range(iterations):
        if filled.all():
            break
        acc = np.zeros_like(rgb)
        cnt = np.zeros(filled.shape, dtype=np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            m = np.roll(np.roll(filled, dy, 0), dx, 1)
            c = np.roll(np.roll(rgb, dy, 0), dx, 1)
            acc += c * m[..., None]
            cnt += m
        new = (~filled) & (cnt > 0)
        rgb[new] = acc[new] / cnt[new][:, None]
        filled = filled | new
    return rgb


def _to_image(name, arr, non_color, alpha=True):
    """arr: (H, W, C) in alto->basso, valori nello spazio colore finale."""
    import numpy as np
    old = bpy.data.images.get(name)
    if old is not None:
        bpy.data.images.remove(old)
    h, w = arr.shape[:2]
    img = bpy.data.images.new(name, w, h, alpha=alpha)
    if non_color:
        img.colorspace_settings.name = 'Non-Color'
    rgba = np.ones((h, w, 4), dtype=np.float32)
    c = arr.shape[2]
    if c == 1:
        rgba[..., :3] = arr
    else:
        rgba[..., :min(c, 4)] = arr[..., :4]
    img.pixels.foreach_set(rgba[::-1].ravel())
    img.update()
    if bpy.data.is_saved:
        folder = bpy.path.abspath("//os_billboards")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name + ".png")
        img.filepath_raw = path
        img.file_format = 'PNG'
        img.save()
        try:
            img.filepath = bpy.path.relpath(path)
        except ValueError:
            pass
    else:
        img.pack()
    return img


# --------------------------------------------------------------------------
# Scena di render temporanea
# --------------------------------------------------------------------------

class _BakeScene:
    def __init__(self, mesh, res_x, res_y, ortho, zc, dist, samples):
        self.scene = sc = bpy.data.scenes.new("OS_Billboard_Bake")
        r = sc.render
        r.engine = 'CYCLES'
        r.resolution_x, r.resolution_y, r.resolution_percentage = res_x, res_y, 100
        r.pixel_aspect_x = r.pixel_aspect_y = 1.0
        r.film_transparent = True
        r.use_compositing = False
        r.use_sequencer = False
        ims = r.image_settings
        if hasattr(ims, "media_type"):
            ims.media_type = 'MULTI_LAYER_IMAGE'
        else:
            ims.file_format = 'OPEN_EXR_MULTILAYER'
        ims.color_depth = '32'
        try:
            sc.view_settings.view_transform = 'Standard'
        except TypeError:
            pass
        cy = sc.cycles
        cy.samples = samples
        cy.use_adaptive_sampling = False
        cy.max_bounces = 8
        cy.transparent_max_bounces = 64
        cy.use_denoising = True
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            if prefs.has_active_device():
                cy.device = 'GPU'
        except Exception:
            pass
        vl = sc.view_layers[0]
        vl.use_pass_diffuse_color = True
        vl.use_pass_normal = True
        self.world = bpy.data.worlds.new("OS_BB_World")
        self.world.color = (0, 0, 0)
        if self.world.node_tree:
            for n in self.world.node_tree.nodes:
                if n.type == 'BACKGROUND':
                    n.inputs["Strength"].default_value = 0.0
        sc.world = self.world

        self.obj = bpy.data.objects.new("_os_bb_subject", mesh)
        sc.collection.objects.link(self.obj)
        cd = bpy.data.cameras.new("_os_bb_cam")
        cd.type = 'ORTHO'
        cd.ortho_scale = ortho
        cd.clip_start = 0.01
        cd.clip_end = dist * 4.0
        self.cam = bpy.data.objects.new("_os_bb_cam", cd)
        sc.collection.objects.link(self.cam)
        self.cam.location = (0.0, -dist, zc)
        self.cam.rotation_euler = (math.radians(90), 0.0, 0.0)  # guarda +Y, alto = +Z
        sc.camera = self.cam
        ld = bpy.data.lights.new("_os_bb_sun", 'SUN')
        ld.energy = TRANSLUCENCY_SUN
        ld.angle = math.radians(2.0)
        self.sun = bpy.data.objects.new("_os_bb_sun", ld)
        sc.collection.objects.link(self.sun)
        self.sun.rotation_euler = (math.radians(-90), 0.0, 0.0)  # luce verso la camera, da dietro

    def render(self, path, with_sun):
        self.sun.hide_render = not with_sun
        self.scene.render.filepath = path
        bpy.ops.render.render(write_still=True, scene=self.scene.name)
        return _read_exr(path)

    def dispose(self):
        for o in (self.obj, self.cam, self.sun):
            data = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if data is not None and data.users == 0 and not isinstance(data, bpy.types.Mesh):
                if isinstance(data, bpy.types.Camera):
                    bpy.data.cameras.remove(data)
                elif isinstance(data, bpy.types.Light):
                    bpy.data.lights.remove(data)
        bpy.data.scenes.remove(self.scene)
        bpy.data.worlds.remove(self.world)


# --------------------------------------------------------------------------
# Bake
# --------------------------------------------------------------------------

def _frame(me, margin):
    import numpy as np
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    rmax = float(np.sqrt((co[:, :2] ** 2).sum(1)).max()) if n else 0.5
    z0, z1 = (float(co[:, 2].min()), float(co[:, 2].max())) if n else (0.0, 1.0)
    rmax = max(rmax, 1e-3)
    if z1 - z0 < 1e-3:
        z1 = z0 + 1e-3
    w = 2.0 * rmax * (1.0 + margin)
    h = (z1 - z0) * (1.0 + margin)
    return w, h, (z0 + z1) * 0.5, rmax


def bake(context, src, res=512, views=8, samples=48, margin=0.04, translucency=0.6):
    """Renderizza le mappe e restituisce l'oggetto billboard (piano + materiale)."""
    import numpy as np
    views = max(1, int(views))
    base = lods.base_mesh(context, src)
    if not len(base.polygons):
        bpy.data.meshes.remove(base)
        raise RuntimeError("Oggetto senza superfici")
    # l'oggetto va ripreso come appare in scena: rotazione e scala incluse
    # (il billboard generato ha trasformazione identita')
    base.transform(src.matrix_world.to_3x3().to_4x4())
    # materiali collegati all'oggetto (non alla mesh)
    for i, slot in enumerate(src.material_slots):
        if slot.link == 'OBJECT' and slot.material and i < len(base.materials):
            base.materials[i] = slot.material

    w, h, zc, rmax = _frame(base, margin)
    if h >= w:
        ry, rx = res, max(8, int(round(res * w / h)))
    else:
        rx, ry = res, max(8, int(round(res * h / w)))
    ortho = max(w, h)
    # dimensioni reali inquadrate (dopo l'arrotondamento dei pixel)
    if rx >= ry:
        cw, ch = ortho, ortho * ry / rx
    else:
        cw, ch = ortho * rx / ry, ortho

    dist = rmax * 4.0 + h + 10.0
    bs = _BakeScene(base, rx, ry, ortho, zc, dist, samples)
    alb = np.zeros((ry, rx * views, 4), np.float32)
    tnr = np.zeros((ry, rx * views, 3), np.float32)
    gnr = np.zeros((ry, rx * views, 3), np.float32)
    trl = np.zeros((ry, rx * views), np.float32)
    tmp = bpy.app.tempdir or os.path.dirname(bpy.data.filepath) or "."
    try:
        for k in range(views):
            theta = -k * 2.0 * math.pi / views
            bs.obj.rotation_euler = (0.0, 0.0, theta)
            A = bs.render(os.path.join(tmp, "os_bb_a_%d.exr" % k), with_sun=False)
            B = bs.render(os.path.join(tmp, "os_bb_b_%d.exr" % k), with_sun=True)
            a = A["Combined"][..., 3]
            inv = np.where(a > 1e-4, 1.0 / np.maximum(a, 1e-4), 0.0)[..., None]
            col = A.get("Diffuse Color", A["Combined"][..., :3])[..., :3] * inv
            nw = A["Normal"][..., :3] * inv
            ln = np.linalg.norm(nw, axis=-1, keepdims=True)
            nw = np.where(ln > 1e-6, nw / np.maximum(ln, 1e-6), np.array((0.0, -1.0, 0.0)))
            # spazio tangente del piano (destra +X, alto +Z, verso camera -Y)
            tn = np.stack([nw[..., 0], nw[..., 2], -nw[..., 1]], -1)
            # spazio oggetto: annulla la rotazione applicata per questa vista
            c, s = math.cos(-theta), math.sin(-theta)
            go = np.stack([c * nw[..., 0] - s * nw[..., 1], s * nw[..., 0] + c * nw[..., 1], nw[..., 2]], -1)
            bl = B["Combined"][..., :3] * inv
            lum = bl[..., 0] * 0.2126 + bl[..., 1] * 0.7152 + bl[..., 2] * 0.0722

            sl = slice(k * rx, (k + 1) * rx)
            alb[:, sl, :3] = _dilate(col, a)
            alb[:, sl, 3] = a
            flat = np.array((0.0, 0.0, 1.0))
            tnr[:, sl] = _dilate(np.where(a[..., None] > 0.01, tn, flat), a)
            gnr[:, sl] = _dilate(go, a)
            trl[:, sl] = np.where(a > 0.01, lum, 0.0)
            for p in ("a", "b"):
                try:
                    os.remove(os.path.join(tmp, "os_bb_%s_%d.exr" % (p, k)))
                except OSError:
                    pass
    finally:
        bs.dispose()
        bpy.data.meshes.remove(base)

    # traslucenza relativa: 1 = la parte piu' trasmissiva dell'oggetto
    vis = alb[..., 3] > 0.5
    ref = float(np.percentile(trl[vis], 99)) if vis.any() else 0.0
    trl = np.clip(trl / ref, 0.0, 1.0) if ref > 0.01 else np.zeros_like(trl)
    trl = _dilate(trl[..., None].repeat(3, -1), alb[..., 3])

    alb[..., :3] = _linear_to_srgb(alb[..., :3])
    name = src.name + "_BB"
    imgs = {
        "albedo": _to_image(name + "_albedo", alb, non_color=False),
        "normal": _to_image(name + "_normal", tnr * 0.5 + 0.5, non_color=True),
        "gnormal": _to_image(name + "_gnormal", gnr * 0.5 + 0.5, non_color=True),
        "translucency": _to_image(name + "_translucency", trl, non_color=True),
    }
    mat = build_material(name + "_mat", imgs, views, translucency)
    me = billboard_mesh(name, cw, ch, zc, mat)
    obj = lods._store_generated(context, name, me, src)
    obj["os_bb_views"] = views
    obj["os_bb_size"] = (cw, ch)
    return obj


# --------------------------------------------------------------------------
# Geometria e materiale
# --------------------------------------------------------------------------

def billboard_mesh(name, w, h, zc, mat):
    old = bpy.data.meshes.get(name)
    me = bpy.data.meshes.new(name)
    x0, x1 = -w * 0.5, w * 0.5
    z0, z1 = zc - h * 0.5, zc + h * 0.5
    # piano XZ con normale verso -Y (verso la camera di bake)
    me.from_pydata([(x0, 0, z0), (x1, 0, z0), (x1, 0, z1), (x0, 0, z1)], [], [(0, 1, 2, 3)])
    uv = me.uv_layers.new(name="UVMap")
    for i, c in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
        uv.data[i].uv = c
    me.materials.append(mat)
    me.update()
    if old is not None and old.users == 0:
        bpy.data.meshes.remove(old)
    return me


def build_material(name, imgs, views, translucency):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except Exception:
        pass
    for attr, val in (("blend_method", 'HASHED'), ("surface_render_method", 'DITHERED'),
                      ("use_transparent_shadow", True), ("shadow_method", 'HASHED')):
        try:
            setattr(mat, attr, val)
        except (AttributeError, TypeError):
            pass
    mat.use_backface_culling = False
    nt = mat.node_tree
    nt.nodes.clear()
    N, L = nt.nodes, nt.links

    def node(t, x, y, **kw):
        n = N.new(t)
        n.location = (x, y)
        for k, v in kw.items():
            setattr(n, k, v)
        return n

    uvn = node('ShaderNodeUVMap', -1500, 0, uv_map="UVMap")
    sep = node('ShaderNodeSeparateXYZ', -1300, 0)
    L.new(uvn.outputs[0], sep.inputs[0])
    att = node('ShaderNodeAttribute', -1500, -250, attribute_type='INSTANCER', attribute_name=VIEW_ATTR)
    att.label = "Vista (da Geometry Nodes)"
    views_n = node('ShaderNodeValue', -1500, -420)
    views_n.label = "Numero viste"
    views_n.outputs[0].default_value = float(views)
    add = node('ShaderNodeMath', -1100, 0, operation='ADD')
    L.new(sep.outputs[0], add.inputs[0])
    L.new(att.outputs["Fac"], add.inputs[1])
    div = node('ShaderNodeMath', -920, 0, operation='DIVIDE')
    L.new(add.outputs[0], div.inputs[0])
    L.new(views_n.outputs[0], div.inputs[1])
    comb = node('ShaderNodeCombineXYZ', -740, 0)
    L.new(div.outputs[0], comb.inputs[0])
    L.new(sep.outputs[1], comb.inputs[1])

    def tex(key, y, label):
        t = node('ShaderNodeTexImage', -520, y, image=imgs[key], extension='EXTEND', interpolation='Linear')
        t.label = label
        L.new(comb.outputs[0], t.inputs[0])
        return t

    t_alb = tex("albedo", 300, "Albedo")
    t_nrm = tex("normal", 0, "Normale (tangente)")
    t_trl = tex("translucency", -300, "Traslucenza")
    t_gn = tex("gnormal", -600, "Normale globale (spazio oggetto)")
    t_gn.label = "Normale globale (spazio oggetto, non collegata)"

    nmap = node('ShaderNodeNormalMap', -220, 0, space='TANGENT', uv_map="UVMap")
    L.new(t_nrm.outputs[0], nmap.inputs["Color"])
    bsdf = node('ShaderNodeBsdfPrincipled', 50, 250)
    L.new(t_alb.outputs[0], bsdf.inputs["Base Color"])
    L.new(nmap.outputs[0], bsdf.inputs["Normal"])
    bsdf.inputs["Roughness"].default_value = 0.65
    trans = node('ShaderNodeBsdfTranslucent', 50, -150)
    L.new(t_alb.outputs[0], trans.inputs["Color"])
    L.new(nmap.outputs[0], trans.inputs["Normal"])
    k = node('ShaderNodeValue', -220, -420)
    k.label = "Intensita' traslucenza"
    k.name = "OS_translucency"
    k.outputs[0].default_value = translucency
    mul = node('ShaderNodeMath', 50, -420, operation='MULTIPLY', use_clamp=True)
    L.new(t_trl.outputs[0], mul.inputs[0])
    L.new(k.outputs[0], mul.inputs[1])
    mix = node('ShaderNodeMixShader', 350, 100)
    L.new(mul.outputs[0], mix.inputs[0])
    L.new(bsdf.outputs[0], mix.inputs[1])
    L.new(trans.outputs[0], mix.inputs[2])
    transp = node('ShaderNodeBsdfTransparent', 350, -150)
    cut = node('ShaderNodeMixShader', 600, 0)
    L.new(t_alb.outputs["Alpha"], cut.inputs[0])
    L.new(transp.outputs[0], cut.inputs[1])
    L.new(mix.outputs[0], cut.inputs[2])
    out = node('ShaderNodeOutputMaterial', 820, 0)
    L.new(cut.outputs[0], out.inputs[0])
    return mat


def set_translucency(obj, value):
    for slot in obj.material_slots:
        m = slot.material
        if m and m.node_tree and "OS_translucency" in m.node_tree.nodes:
            m.node_tree.nodes["OS_translucency"].outputs[0].default_value = value


def clear_item(item):
    o = item.billboard
    item.billboard = None
    if o is not None and o.get("os_generated") and o.users <= 1:
        me = o.data
        mats = list(me.materials) if me else []
        bpy.data.objects.remove(o, do_unlink=True)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
        for m in mats:
            if m is not None and m.users == 0:
                imgs = [n.image for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image] if m.node_tree else []
                bpy.data.materials.remove(m)
                for im in imgs:
                    if im.users == 0:
                        bpy.data.images.remove(im)
