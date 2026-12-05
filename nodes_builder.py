# SPDX-License-Identifier: GPL-3.0-or-later
"""Generazione procedurale degli alberi Geometry Nodes.

Ogni layer di scatter usa due modificatori Geometry Nodes sul proprio oggetto:

* ``OS Distribuzione``: superficie -> punti (vertici sciolti) con attributi
  ``os_n`` (normale), ``os_mask`` (densita' locale) e ``id``.
* ``OS Istanze``: punti -> istanze con LOD camera-dipendenti, placeholder,
  culling e randomizzazione per oggetto.

Gli alberi vengono *compilati* dalle proprieta' Python: la struttura dipende
solo da pochi flag (firma). Tutti i valori numerici sono "parametri" legati a
nodi con nome, aggiornati in-place senza ricostruire il grafo (veloce mentre
si trascinano gli slider).
"""

import json

import bpy

SIG_VERSION = 6
MOD_DIST = "OS Distribuzione"
MOD_INST = "OS Istanze"
LENS_NODE = "D:lens"


# --------------------------------------------------------------------------
# Socket helpers (robusti tra 4.2 -> 5.x, dove alcuni nodi hanno socket
# dinamici e altri hanno socket duplicati disabilitati)
# --------------------------------------------------------------------------

def _enabled(socks):
    return [s for s in socks if getattr(s, "enabled", True)]


def _find(socks, key):
    if isinstance(key, int):
        return _enabled(socks)[key]
    for s in socks:
        if s.name == key and getattr(s, "enabled", True):
            return s
    for s in socks:
        if s.identifier == key:
            return s
    raise KeyError(key)


def sin(node, key):
    return _find(node.inputs, key)


def sout(node, key=0):
    return _find(node.outputs, key)


class Builder:
    def __init__(self, tree, params):
        self.tree = tree
        self.nodes = tree.nodes
        self.links = tree.links
        self.P = params
        self.bind = {}
        self._pcache = {}

    # ------------------------------------------------------------ setup
    def reset(self):
        ad = self.tree.animation_data
        if ad:
            for fc in list(ad.drivers):
                ad.drivers.remove(fc)
        self.nodes.clear()
        iface = self.tree.interface
        iface.clear()
        iface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
        iface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
        try:
            self.tree.is_modifier = True
        except Exception:
            pass
        self.gi = self.nodes.new('NodeGroupInput')
        self.go = self.nodes.new('NodeGroupOutput')

    def finish(self, out_socket):
        self.link(out_socket, self.go.inputs[0])
        self.tree["os_bind"] = json.dumps(self.bind)
        _auto_layout(self.tree)

    # ------------------------------------------------------------ basics
    def new(self, type_, **props):
        n = self.nodes.new(type_)
        for k, v in props.items():
            try:
                setattr(n, k, v)
            except (AttributeError, TypeError):
                pass
        n.hide = False
        return n

    def link(self, a, b):
        self.links.new(a, b)

    def feed(self, node, key, val):
        if val is None:
            return
        s = sin(node, key)
        if isinstance(val, bpy.types.NodeSocket):
            self.links.new(val, s)
        else:
            s.default_value = val

    # ------------------------------------------------------------ params
    def _param_node(self, key, type_, attr, label):
        if key in self._pcache:
            return self._pcache[key]
        n = self.new(type_)
        n.name = "P:" + key
        n.label = key
        val = self.P[key]
        if attr == "out":
            n.outputs[0].default_value = val
            self.bind[key] = [n.name, "out", 0]
        else:
            setattr(n, attr, val)
            self.bind[key] = [n.name, "attr", attr]
        sock = n.outputs[0]
        self._pcache[key] = sock
        return sock

    def pf(self, key):
        return self._param_node(key, 'ShaderNodeValue', "out", key)

    def pi(self, key):
        return self._param_node(key, 'FunctionNodeInputInt', "integer", key)

    def pb(self, key):
        return self._param_node(key, 'FunctionNodeInputBool', "boolean", key)

    def pv(self, key):
        return self._param_node(key, 'FunctionNodeInputVector', "vector", key)

    def ps(self, key):
        return self._param_node(key, 'FunctionNodeInputString', "string", key)

    def bind_input(self, key, node, sock_key):
        s = sin(node, sock_key)
        val = self.P[key]
        s.default_value = val
        self.bind[key] = [node.name, "in", s.identifier]
        return s

    # ------------------------------------------------------------ ops
    def math(self, op, a, b=None, c=None):
        n = self.new('ShaderNodeMath', operation=op)
        for i, v in enumerate((a, b, c)):
            if v is not None:
                self.feed(n, i, v)
        return n.outputs[0]

    def vmath(self, op, a, b=None, c=None, scale=None):
        n = self.new('ShaderNodeVectorMath', operation=op)
        for i, v in enumerate((a, b, c)):
            if v is not None:
                self.feed(n, i, v)
        if scale is not None:
            self.feed(n, "Scale", scale)
        if op in {'LENGTH', 'DOT_PRODUCT', 'DISTANCE'}:
            return sout(n, "Value")
        return sout(n, "Vector")

    def compare(self, op, a, b, dtype='FLOAT'):
        n = self.new('FunctionNodeCompare')
        n.data_type = dtype
        n.operation = op
        self.feed(n, "A", a)
        self.feed(n, "B", b)
        return sout(n, "Result")

    def boolean(self, op, a, b=None):
        n = self.new('FunctionNodeBooleanMath', operation=op)
        self.feed(n, 0, a)
        if b is not None:
            self.feed(n, 1, b)
        return n.outputs[0]

    def any_of(self, socks):
        socks = [s for s in socks if s is not None]
        if not socks:
            return None
        out = socks[0]
        for s in socks[1:]:
            out = self.boolean('OR', out, s)
        return out

    def maprange(self, v, fmin, fmax, tmin, tmax, interp='LINEAR'):
        n = self.new('ShaderNodeMapRange')
        n.data_type = 'FLOAT'
        n.interpolation_type = interp
        n.clamp = True
        self.feed(n, "Value", v)
        self.feed(n, "From Min", fmin)
        self.feed(n, "From Max", fmax)
        self.feed(n, "To Min", tmin)
        self.feed(n, "To Max", tmax)
        return sout(n, "Result")

    def switch(self, type_, cond, false, true):
        n = self.new('GeometryNodeSwitch')
        n.input_type = type_
        self.feed(n, "Switch", cond)
        self.feed(n, "False", false)
        self.feed(n, "True", true)
        return sout(n, "Output")

    def rand_float(self, seed_key, mn=0.0, mx=1.0):
        n = self.new('FunctionNodeRandomValue')
        n.data_type = 'FLOAT'
        self.feed(n, "Min", mn)
        self.feed(n, "Max", mx)
        self.bind_input(seed_key, n, "Seed")
        return sout(n, "Value")

    def rand_vec(self, seed_key, mn, mx):
        n = self.new('FunctionNodeRandomValue')
        n.data_type = 'FLOAT_VECTOR'
        self.feed(n, "Min", mn)
        self.feed(n, "Max", mx)
        self.bind_input(seed_key, n, "Seed")
        return sout(n, "Value")

    def named_attr(self, name, dtype):
        n = self.new('GeometryNodeInputNamedAttribute')
        n.data_type = dtype
        self.feed(n, "Name", name)
        return sout(n, "Attribute"), sout(n, "Exists")

    def store(self, geo, name, dtype, value, domain='POINT'):
        n = self.new('GeometryNodeStoreNamedAttribute')
        n.data_type = dtype
        n.domain = domain
        self.feed(n, "Geometry", geo)
        self.feed(n, "Name", name)
        self.feed(n, "Value", value)
        return n.outputs[0]

    def delete(self, geo, sel, domain='POINT'):
        n = self.new('GeometryNodeDeleteGeometry', domain=domain)
        self.feed(n, "Geometry", geo)
        self.feed(n, "Selection", sel)
        return n.outputs[0]

    def separate_xyz(self, v):
        n = self.new('ShaderNodeSeparateXYZ')
        self.feed(n, 0, v)
        return n.outputs

    def join(self, geos):
        n = self.new('GeometryNodeJoinGeometry')
        for g in geos:
            self.link(g, n.inputs[0])
        return n.outputs[0]

    def position(self):
        return self.new('GeometryNodeInputPosition').outputs[0]

    def strength(self, v, prefix):
        """mix(1, v, s) == v*s + (1-s)"""
        return self.math('MULTIPLY_ADD', v, self.pf(prefix + "_s"), self.pf(prefix + "_s1"))

    def band(self, v, prefix):
        low = self.maprange(v, self.pf(prefix + "_a0"), self.pf(prefix + "_a1"), 0.0, 1.0, 'SMOOTHSTEP')
        high = self.maprange(v, self.pf(prefix + "_b0"), self.pf(prefix + "_b1"), 1.0, 0.0, 'SMOOTHSTEP')
        return self.math('MULTIPLY', low, high)

    def obj_info(self, key, space, as_instance):
        n = self.new('GeometryNodeObjectInfo', transform_space=space)
        self.bind_input(key, n, "Object")
        self.feed(n, "As Instance", as_instance)
        return n


# --------------------------------------------------------------------------
# Layout automatico (per chi apre il node editor)
# --------------------------------------------------------------------------

def _auto_layout(tree):
    depth = {n.name: 0 for n in tree.nodes}
    incoming = {n.name: [] for n in tree.nodes}
    for l in tree.links:
        incoming[l.to_node.name].append(l.from_node.name)
    changed = True
    guard = 0
    while changed and guard < 200:
        changed = False
        guard += 1
        for name, srcs in incoming.items():
            for s in srcs:
                if depth[name] < depth[s] + 1:
                    depth[name] = depth[s] + 1
                    changed = True
    cols = {}
    for n in tree.nodes:
        d = depth[n.name]
        idx = cols.get(d, 0)
        cols[d] = idx + 1
        n.location = (d * 230.0, -idx * 170.0)


# --------------------------------------------------------------------------
# Parametri: push in-place
# --------------------------------------------------------------------------

def _same(a, b):
    if a is None or b is None:
        return a is b
    if isinstance(a, bpy.types.ID) or isinstance(b, bpy.types.ID):
        return a == b
    if isinstance(a, str) or isinstance(b, str):
        return a == b
    try:
        if len(a) != len(b):
            return False
        return all(abs(x - y) < 1e-7 for x, y in zip(a, b))
    except TypeError:
        pass
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    return abs(a - b) < 1e-9


def push(tree, params):
    """Aggiorna i valori senza ricostruire. False se serve un rebuild."""
    try:
        bind = json.loads(tree.get("os_bind", "{}"))
    except Exception:
        return False
    nodes = tree.nodes
    for key, val in params.items():
        b = bind.get(key)
        if not b:
            return False
        node = nodes.get(b[0])
        if node is None:
            return False
        kind = b[1]
        if kind == "out":
            owner, attr = node.outputs[b[2]], "default_value"
        elif kind == "in":
            owner = next((s for s in node.inputs if s.identifier == b[2]), None)
            if owner is None:
                return False
            attr = "default_value"
        else:
            owner, attr = node, b[2]
        if not _same(getattr(owner, attr), val):
            setattr(owner, attr, val)
    return True


def apply(tree, sig, params, builder, force=False):
    s = json.dumps(sig, sort_keys=True)
    if force or tree.get("os_sig") != s or not push(tree, params):
        builder(tree, params, sig)
        tree["os_sig"] = s
        return True
    return False


# --------------------------------------------------------------------------
# Albero 1: distribuzione + mappe di densita'
# --------------------------------------------------------------------------

def _mask_field(b, sig, normal_field):
    pos = b.position()
    factors = []

    if sig["noise"]:
        nz = b.new('ShaderNodeTexNoise', noise_dimensions='3D', normalize=True)
        b.feed(nz, "Vector", pos)
        b.feed(nz, "Scale", b.pf("noise_scale"))
        b.feed(nz, "Detail", b.pf("noise_detail"))
        b.feed(nz, "Roughness", 0.55)
        m = b.maprange(nz.outputs[0], b.pf("noise_lo"), b.pf("noise_hi"),
                       b.pf("noise_t0"), b.pf("noise_t1"), 'SMOOTHSTEP')
        factors.append(b.strength(m, "noise"))

    if sig["clump"]:
        dn = b.new('ShaderNodeTexNoise', noise_dimensions='3D', normalize=True)
        b.feed(dn, "Vector", pos)
        b.feed(dn, "Scale", b.pf("clump_dscale"))
        b.feed(dn, "Detail", 2.0)
        off = b.vmath('MULTIPLY_ADD', sout(dn, "Color"), b.pv("clump_dvec"), b.pv("clump_dofs"))
        pos2 = b.vmath('ADD', pos, off)
        vor = b.new('ShaderNodeTexVoronoi', voronoi_dimensions='3D', feature='F1', distance='EUCLIDEAN')
        b.feed(vor, "Vector", pos2)
        b.feed(vor, "Scale", b.pf("clump_scale"))
        b.feed(vor, "Randomness", 1.0)
        dm = b.math('MULTIPLY', sout(vor, "Distance"), b.pf("clump_cell"))
        if sig["ring"]:
            dm = b.math('ABSOLUTE', b.math('SUBTRACT', dm, b.pf("ring_r")))
        c = b.maprange(dm, b.pf("clump_in"), b.pf("clump_out"), 1.0, 0.0, 'SMOOTHSTEP')
        cr = b.separate_xyz(sout(vor, "Color"))[0]
        act = b.compare('LESS_THAN', cr, b.pf("clump_fill"))
        c = b.math('MULTIPLY', c, act)
        c = b.math('MULTIPLY_ADD', c, b.pf("clump_k"), b.pf("clump_inv"))
        factors.append(b.strength(c, "clump"))

    if sig["slope"]:
        nzc = b.separate_xyz(normal_field)[2]
        ang = b.math('ARCCOSINE', b.math('MINIMUM', b.math('MAXIMUM', nzc, -1.0), 1.0))
        factors.append(b.strength(b.band(ang, "slope"), "slope"))

    if sig["alt"]:
        z = b.separate_xyz(pos)[2]
        factors.append(b.strength(b.band(z, "alt"), "alt"))

    if sig["attr"]:
        val, exists = b.named_attr(b.ps("attr_name"), 'FLOAT')
        v = b.switch('FLOAT', exists, 1.0, val)
        v = b.math('MULTIPLY_ADD', v, b.pf("attr_k"), b.pf("attr_inv"))
        factors.append(b.strength(v, "attr"))

    if sig["prox"]:
        oi = b.obj_info("prox_obj", 'RELATIVE', False)
        ci = b.new('GeometryNodeCollectionInfo', transform_space='RELATIVE')
        b.bind_input("prox_coll", ci, "Collection")
        b.feed(ci, "Separate Children", False)
        b.feed(ci, "Reset Children", False)
        tgt = b.join([sout(oi, "Geometry"), ci.outputs[0]])
        rl = b.new('GeometryNodeRealizeInstances')
        b.feed(rl, "Geometry", tgt)
        cm = b.new('GeometryNodeCurveToMesh')
        b.feed(cm, "Curve", rl.outputs[0])
        tgt = b.join([rl.outputs[0], cm.outputs[0]])
        dists = []
        for elem in ('FACES', 'EDGES'):
            px = b.new('GeometryNodeProximity', target_element=elem)
            b.feed(px, 0, tgt)
            try:
                b.feed(px, "Sample Position", pos)
            except KeyError:
                b.feed(px, "Source Position", pos)
            d = sout(px, "Distance")
            try:
                d = b.switch('FLOAT', sout(px, "Is Valid"), 1.0e6, d)
            except KeyError:
                pass
            dists.append(d)
        d = b.math('MINIMUM', dists[0], dists[1])
        m = b.maprange(d, b.pf("prox_d0"), b.pf("prox_d1"), b.pf("prox_t0"), b.pf("prox_t1"), 'SMOOTHSTEP')
        factors.append(b.strength(m, "prox"))

    if not factors:
        return None
    out = factors[0]
    for f in factors[1:]:
        out = b.math('MULTIPLY', out, f)
    return out


def build_dist(tree, P, sig):
    b = Builder(tree, P)
    b.reset()

    surf_info = b.obj_info("surface", 'RELATIVE', False)
    rl = b.new('GeometryNodeRealizeInstances')
    b.feed(rl, "Geometry", sout(surf_info, "Geometry"))
    surf = rl.outputs[0]

    if sig["preview"]:
        sub = b.new('GeometryNodeSubdivideMesh')
        b.feed(sub, "Mesh", surf)
        b.feed(sub, "Level", b.pi("prev_level"))
        nrm = sout(b.new('GeometryNodeInputNormal'), "Normal")
        pm = b.store(sub.outputs[0], "os_n", 'FLOAT_VECTOR', nrm)
        n_attr, _ = b.named_attr("os_n", 'FLOAT_VECTOR')
        m = _mask_field(b, sig, n_attr)
        pm = b.store(pm, "os_density", 'FLOAT', m if m is not None else 1.0)
        sp = b.new('GeometryNodeSetPosition')
        b.feed(sp, "Geometry", pm)
        b.feed(sp, "Offset", b.vmath('SCALE', nrm, scale=b.pf("prev_offset")))
        sm = b.new('GeometryNodeSetMaterial')
        b.feed(sm, "Geometry", sp.outputs[0])
        b.bind_input("prev_mat", sm, "Material")
        b.finish(sm.outputs[0])
        return

    dist = b.new('GeometryNodeDistributePointsOnFaces', distribute_method=sig["method"])
    b.feed(dist, "Mesh", surf)
    b.feed(dist, "Seed", b.pi("seed"))
    if sig["method"] == 'POISSON':
        b.feed(dist, "Distance Min", b.pf("min_dist"))
        b.feed(dist, "Density Max", b.pf("density"))
        b.feed(dist, "Density Factor", 1.0)
    else:
        b.feed(dist, "Density", b.pf("density"))

    pts = b.store(sout(dist, "Points"), "os_n", 'FLOAT_VECTOR', sout(dist, "Normal"))
    # ancoraggio: posizione di riposo della superficie (prima di modificatori e
    # shape key), interpolata sul punto. Serve per seguire il terreno animato
    # quando la distribuzione e' congelata.
    rest, _ = b.named_attr("rest_position", 'FLOAT_VECTOR')
    pts = b.store(pts, "os_rest", 'FLOAT_VECTOR', rest)
    n_attr, _ = b.named_attr("os_n", 'FLOAT_VECTOR')
    m = _mask_field(b, sig, n_attr)
    if m is not None:
        pts = b.store(pts, "os_mask", 'FLOAT', m)
        r = b.rand_float("seed_cull")
        pts = b.delete(pts, b.compare('GREATER_THAN', r, m))
    else:
        pts = b.store(pts, "os_mask", 'FLOAT', 1.0)

    p2v = b.new('GeometryNodePointsToVertices')
    b.feed(p2v, "Points", pts)
    b.finish(p2v.outputs[0])


# --------------------------------------------------------------------------
# Albero 2: istanze, LOD camera, placeholder, culling
# --------------------------------------------------------------------------

def _follow_surface(b, pts):
    """Riposiziona i punti congelati sulla superficie deformata del frame corrente.

    Ogni punto ha in ``os_rest`` la sua posizione sulla superficie a riposo.
    La superficie corrente viene riportata alla posizione di riposo (portandosi
    dietro posizione e normale deformate come attributi): la ricerca del punto
    piu' vicino in spazio di riposo restituisce esattamente lo stesso punto
    della stessa faccia, di cui leggiamo posizione e normale attuali.
    """
    surf_info = b.obj_info("surface", 'RELATIVE', False)
    rl = b.new('GeometryNodeRealizeInstances')
    b.feed(rl, "Geometry", sout(surf_info, "Geometry"))
    nrm = sout(b.new('GeometryNodeInputNormal'), "Normal")
    m = b.store(rl.outputs[0], "os_dpos", 'FLOAT_VECTOR', b.position())
    # normale di faccia, come l'uscita Normal di Distribute Points on Faces
    m = b.store(m, "os_dn", 'FLOAT_VECTOR', nrm, domain='FACE')
    rest, _ = b.named_attr("rest_position", 'FLOAT_VECTOR')
    sp = b.new('GeometryNodeSetPosition')
    b.feed(sp, "Geometry", m)
    b.feed(sp, "Position", rest)
    rest_mesh = sp.outputs[0]

    anchor, _ = b.named_attr("os_rest", 'FLOAT_VECTOR')
    out = []
    for name in ("os_dpos", "os_dn"):
        val, _ = b.named_attr(name, 'FLOAT_VECTOR')
        sns = b.new('GeometryNodeSampleNearestSurface')
        sns.data_type = 'FLOAT_VECTOR'
        b.feed(sns, "Mesh", rest_mesh)
        b.feed(sns, "Value", val)
        b.feed(sns, "Sample Position", anchor)
        out.append(sout(sns, "Value"))

    sp2 = b.new('GeometryNodeSetPosition')
    b.feed(sp2, "Geometry", pts)
    b.feed(sp2, "Position", out[0])
    return b.store(sp2.outputs[0], "os_n", 'FLOAT_VECTOR', b.vmath('NORMALIZE', out[1]))


def build_inst(tree, P, sig):
    b = Builder(tree, P)
    b.reset()
    geo_in = b.gi.outputs[0]

    if sig["preview"]:
        b.finish(geo_in)
        return

    if sig.get("follow"):
        geo_in = _follow_surface(b, geo_in)

    isvp = b.new('GeometryNodeIsViewport').outputs[0]
    pos = b.position()

    # --- sottoinsieme viewport
    rv = b.rand_float("seed_vp")
    dels = [b.boolean('AND', isvp, b.compare('GREATER_EQUAL', rv, b.pf("vp_frac")))]

    # --- camera
    cam = b.obj_info("camera", 'RELATIVE', False)
    rel = b.vmath('SUBTRACT', pos, sout(cam, "Location"))
    dist = b.vmath('LENGTH', rel)
    rd = b.rand_float("seed_dither")
    dd = b.math('MULTIPLY', dist, b.math('MULTIPLY_ADD', rd, b.pf("dither"), b.pf("dither_ofs")))

    if sig["frustum"]:
        inv = b.new('FunctionNodeInvertRotation')
        b.feed(inv, "Rotation", sout(cam, "Rotation"))
        rv_n = b.new('FunctionNodeRotateVector')
        b.feed(rv_n, "Vector", rel)
        b.feed(rv_n, "Rotation", inv.outputs[0])
        lx, ly, lz = b.separate_xyz(rv_n.outputs[0])
        depth = b.math('MULTIPLY', lz, -1.0)
        dpos = b.math('MAXIMUM', depth, 0.0)
        lens = b.new('ShaderNodeValue')
        lens.name = LENS_NODE
        lens.label = "lens (driver)"
        lens.outputs[0].default_value = 50.0
        k = b.math('DIVIDE', b.pf("sensor_half"), lens.outputs[0])
        tx = b.math('MULTIPLY', k, b.pf("ax"))
        ty = b.math('MULTIPLY', k, b.pf("ay"))
        okx = b.compare('LESS_EQUAL', b.math('ABSOLUTE', lx), b.math('MULTIPLY_ADD', tx, dpos, b.pf("pad")))
        oky = b.compare('LESS_EQUAL', b.math('ABSOLUTE', ly), b.math('MULTIPLY_ADD', ty, dpos, b.pf("pad")))
        okz = b.compare('GREATER_EQUAL', depth, b.pf("neg_pad"))
        inside = b.boolean('AND', b.boolean('AND', okx, oky), okz)
        near = b.compare('LESS_THAN', dist, b.pf("near_keep"))
        visible = b.boolean('OR', inside, near)
        scope = b.boolean('OR', b.boolean('NOT', isvp), b.pb("fr_vp"))
        dels.append(b.boolean('AND', b.boolean('NOT', visible), scope))

    if sig["far"]:
        dels.append(b.compare('GREATER_THAN', dd, b.pf("far")))

    pts = b.delete(geo_in, b.any_of(dels))

    # --- indice LOD (0..3) o placeholder (4)
    l1 = b.compare('GREATER_THAN', dd, b.pf("d1"))
    l2 = b.compare('GREATER_THAN', dd, b.pf("d2"))
    l3 = b.compare('GREATER_THAN', dd, b.pf("d3"))
    lod = b.math('ADD', b.math('ADD', l1, l2), l3)
    hyb = b.boolean('AND', b.pb("vp_hybrid"), b.compare('GREATER_THAN', dist, b.pf("hyb_r")))
    useprx = b.boolean('AND', isvp, b.boolean('OR', b.pb("vp_proxy"), hyb))
    lodsel = b.switch('INT', useprx, lod, 4)
    pts = b.store(pts, "os_lod", 'INT', lodsel)
    # oltre questa distanza gli oggetti con billboard usano il billboard
    pts = b.store(pts, "os_bb", 'BOOLEAN', b.compare('GREATER_THAN', dd, b.pf("bb_dist")))

    # --- campi condivisi
    r_item = b.rand_float("seed_item")
    mval, mex = b.named_attr("os_mask", 'FLOAT')
    mask = b.switch('FLOAT', mex, 1.0, mval)
    sbd = b.math('MULTIPLY_ADD', mask, b.pf("sbd"), b.pf("sbd1"))
    rs = b.rand_float("seed_scale")
    rjv = b.rand_vec("seed_jit", (-1.0, -1.0, -1.0), (1.0, 1.0, 1.0))
    rrot = b.rand_vec("seed_rot", (-1.0, -1.0, 0.0), (1.0, 1.0, 1.0))
    n_attr, _ = b.named_attr("os_n", 'FLOAT_VECTOR')
    lod_attr, _ = b.named_attr("os_lod", 'INT')
    lod_sel = [b.compare('EQUAL', lod_attr, l, 'INT') for l in range(5)]
    bb_attr, _ = b.named_attr("os_bb", 'BOOLEAN')
    not_proxy = b.boolean('NOT', lod_sel[4])
    cam_loc = sout(cam, "Location")
    to_cam = b.vmath('SUBTRACT', cam_loc, pos)
    from_cam = b.vmath('SUBTRACT', pos, cam_loc)

    rest = pts
    item_out = []
    for i in range(sig["items"]):
        k = "i%d_" % i
        sel = b.compare('LESS_THAN', r_item, b.pf(k + "hi"))
        sep = b.new('GeometryNodeSeparateGeometry', domain='POINT')
        b.feed(sep, "Geometry", rest)
        b.feed(sep, "Selection", sel)
        sub = sout(sep, "Selection")
        rest = sout(sep, "Inverted")

        src = b.obj_info(k + "src", 'ORIGINAL', True)
        srcg = b.obj_info(k + "srcg", 'ORIGINAL', False)
        geos = [sout(src, "Geometry")]
        for lv in (1, 2, 3):
            geos.append(sout(b.obj_info(k + "lod%d" % lv, 'ORIGINAL', True), "Geometry"))
        prx = b.obj_info(k + "proxy", 'ORIGINAL', True)
        bb = b.new('GeometryNodeBoundBox')
        b.feed(bb, "Geometry", sout(srcg, "Geometry"))
        geos.append(b.switch('GEOMETRY', b.pb(k + "hasprx"), sout(bb, "Bounding Box"), sout(prx, "Geometry")))

        # scala
        s = b.math('MULTIPLY_ADD', rs, b.pf(k + "srange"), b.pf(k + "smin"))
        s = b.math('MULTIPLY', s, sbd)
        jv = b.vmath('MULTIPLY_ADD', rjv, b.pv(k + "jit"), (1.0, 1.0, 1.0))
        sv = b.vmath('SCALE', jv, scale=s)
        sv = b.vmath('MULTIPLY', sv, sout(src, "Scale"))

        # orientamento
        mix = b.new('ShaderNodeMix', data_type='VECTOR')
        try:
            mix.factor_mode = 'UNIFORM'
        except Exception:
            pass
        b.feed(mix, "Factor", b.pf(k + "align"))
        b.feed(mix, "A", (0.0, 0.0, 1.0))
        b.feed(mix, "B", n_attr)
        up = b.vmath('NORMALIZE', sout(mix, "Result"))
        al = b.new('FunctionNodeAlignRotationToVector', axis='Z', pivot_axis='AUTO')
        b.feed(al, "Factor", 1.0)
        b.feed(al, "Vector", up)
        eul = b.vmath('MULTIPLY', rrot, b.pv(k + "rot"))
        e2r = b.new('FunctionNodeEulerToRotation')
        b.feed(e2r, "Euler", eul)
        rr = b.new('FunctionNodeRotateRotation', rotation_space='LOCAL')
        b.feed(rr, "Rotation", al.outputs[0])
        b.feed(rr, "Rotate By", e2r.outputs[0])
        rot = rr.outputs[0]

        # billboard: attivo per questo oggetto e oltre la distanza billboard
        use_bb = b.boolean('AND', bb_attr, b.pb(k + "bbon"))
        no_bb = b.boolean('NOT', use_bb)

        iops = []
        for lv in range(5):
            iop = b.new('GeometryNodeInstanceOnPoints')
            b.feed(iop, "Points", sub)
            b.feed(iop, "Selection", lod_sel[lv] if lv == 4 else b.boolean('AND', lod_sel[lv], no_bb))
            b.feed(iop, "Instance", geos[lv])
            b.feed(iop, "Rotation", rot)
            b.feed(iop, "Scale", sv)
            iops.append(iop.outputs[0])

        # vista dell'atlas: azimut della camera nello spazio dell'istanza
        inv = b.new('FunctionNodeInvertRotation')
        b.feed(inv, "Rotation", rot)
        rvn = b.new('FunctionNodeRotateVector')
        b.feed(rvn, "Vector", to_cam)
        b.feed(rvn, "Rotation", inv.outputs[0])
        lx, ly, _ = b.separate_xyz(rvn.outputs[0])
        phi = b.math('ARCTAN2', ly, lx)
        t = b.math('FLOOR', b.math('MULTIPLY_ADD', phi, b.pf(k + "bbinv"), b.pf(k + "bbofs")))
        view = b.math('FLOORED_MODULO', t, b.pf(k + "bbn"))
        sub_bb = b.store(sub, "os_bb_view", 'FLOAT', view)
        # orientamento: ruota solo attorno a Z, faccia (-Y) verso la camera
        face = b.new('FunctionNodeAlignRotationToVector', axis='Y', pivot_axis='Z')
        b.feed(face, "Factor", 1.0)
        b.feed(face, "Vector", from_cam)
        iop = b.new('GeometryNodeInstanceOnPoints')
        b.feed(iop, "Points", sub_bb)
        b.feed(iop, "Selection", b.boolean('AND', use_bb, not_proxy))
        b.feed(iop, "Instance", sout(b.obj_info(k + "bb", 'ORIGINAL', True), "Geometry"))
        b.feed(iop, "Rotation", face.outputs[0])
        b.feed(iop, "Scale", sv)
        iops.append(iop.outputs[0])
        tr = b.new('GeometryNodeTranslateInstances')
        b.feed(tr, "Instances", b.join(iops))
        b.feed(tr, "Translation", b.pv(k + "sink"))
        b.feed(tr, "Local Space", True)
        item_out.append(tr.outputs[0])

    inst = b.join(item_out) if item_out else b.join([])
    m2p = b.new('GeometryNodeMeshToPoints')
    b.feed(m2p, "Mesh", pts)
    b.feed(m2p, "Radius", 0.06)
    show_pts = b.boolean('AND', isvp, b.pb("vp_points"))
    b.finish(b.switch('GEOMETRY', show_pts, inst, m2p.outputs[0]))


# --------------------------------------------------------------------------
# Driver per la focale (segue animazioni dello zoom anche in render)
# --------------------------------------------------------------------------

def ensure_lens_driver(tree, cam_obj):
    node = tree.nodes.get(LENS_NODE)
    if node is None:
        return
    sock = node.outputs[0]
    path = 'nodes["%s"].outputs[0].default_value' % LENS_NODE
    ad = tree.animation_data
    fc = ad.drivers.find(path) if ad else None
    camdata = cam_obj.data if (cam_obj is not None and cam_obj.type == 'CAMERA') else None
    if camdata is None:
        if fc is not None:
            sock.driver_remove("default_value")
        sock.default_value = 50.0
        return
    if fc is None:
        fc = sock.driver_add("default_value")
    drv = fc.driver
    if drv.type != 'SCRIPTED':
        drv.type = 'SCRIPTED'
    if drv.expression != "lens":
        drv.expression = "lens"
    var = drv.variables[0] if len(drv.variables) else drv.variables.new()
    if var.name != "lens":
        var.name = "lens"
    if var.type != 'SINGLE_PROP':
        var.type = 'SINGLE_PROP'
    t = var.targets[0]
    if t.id_type != 'CAMERA':
        t.id_type = 'CAMERA'
    if t.id != camdata:
        t.id = camdata
    if t.data_path != "lens":
        t.data_path = "lens"
