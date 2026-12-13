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
import math

import bpy

SIG_VERSION = 17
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


def surface_geometry(b, sig):
    """Superficie di scatter realizzata, nello spazio dell'oggetto scatter.

    Con una collezione ogni figlio riceve un indice (``os_src``): le posizioni
    di riposo sono nello spazio locale di ciascun oggetto, quindi l'aggancio
    alla superficie animata deve cercare solo dentro lo stesso oggetto.
    """
    if sig.get("surf") == 'COLLECTION':
        ci = b.new('GeometryNodeCollectionInfo', transform_space='RELATIVE')
        b.bind_input("surface_coll", ci, "Collection")
        b.feed(ci, "Separate Children", True)
        b.feed(ci, "Reset Children", False)
        geo = b.store(ci.outputs[0], "os_src", 'INT', b.new('GeometryNodeInputIndex').outputs[0], domain='INSTANCE')
    else:
        geo = sout(b.obj_info("surface", 'RELATIVE', False), "Geometry")
    rl = b.new('GeometryNodeRealizeInstances')
    b.feed(rl, "Geometry", geo)
    return rl.outputs[0]


def build_dist(tree, P, sig):
    b = Builder(tree, P)
    b.reset()

    surf = surface_geometry(b, sig)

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

def _follow_surface(b, pts, sig, srf):
    """Riposiziona i punti congelati sulla superficie deformata del frame corrente.

    Ogni punto ha in ``os_rest`` la sua posizione sulla superficie a riposo.
    La superficie corrente viene riportata alla posizione di riposo (portandosi
    dietro posizione e normale deformate come attributi): la ricerca del punto
    piu' vicino in spazio di riposo restituisce esattamente lo stesso punto
    della stessa faccia, di cui leggiamo posizione e normale attuali.
    """
    nrm = sout(b.new('GeometryNodeInputNormal'), "Normal")
    m = b.store(srf, "os_dpos", 'FLOAT_VECTOR', b.position())
    # normale di faccia, come l'uscita Normal di Distribute Points on Faces
    m = b.store(m, "os_dn", 'FLOAT_VECTOR', nrm, domain='FACE')
    rest, _ = b.named_attr("rest_position", 'FLOAT_VECTOR')
    sp = b.new('GeometryNodeSetPosition')
    b.feed(sp, "Geometry", m)
    b.feed(sp, "Position", rest)
    rest_mesh = sp.outputs[0]

    anchor, _ = b.named_attr("os_rest", 'FLOAT_VECTOR')
    src_id = b.named_attr("os_src", 'INT')[0] if sig.get("surf") == 'COLLECTION' else None
    out = []
    for name in ("os_dpos", "os_dn"):
        val, _ = b.named_attr(name, 'FLOAT_VECTOR')
        sns = b.new('GeometryNodeSampleNearestSurface')
        sns.data_type = 'FLOAT_VECTOR'
        b.feed(sns, "Mesh", rest_mesh)
        b.feed(sns, "Value", val)
        b.feed(sns, "Sample Position", anchor)
        if src_id is not None:
            # stesso campo valutato sulla superficie (Group ID) e sui punti (Sample Group ID)
            try:
                b.feed(sns, "Group ID", src_id)
                b.feed(sns, "Sample Group ID", src_id)
            except KeyError:
                pass
        out.append(sout(sns, "Value"))

    sp2 = b.new('GeometryNodeSetPosition')
    b.feed(sp2, "Geometry", pts)
    b.feed(sp2, "Position", out[0])
    return b.store(sp2.outputs[0], "os_n", 'FLOAT_VECTOR', b.vmath('NORMALIZE', out[1]))


OCC_EPS = 0.05


def _occlusion(b, sig, srf, isvp, pos, cam, dist, r_item):
    """Selezione degli oggetti nascosti alla camera.

    Due raggi verso la camera, dalla base e dalla cima dell'oggetto (alzate del
    margine): l'oggetto e' nascosto solo se entrambi colpiscono un ostacolo.
    L'altezza e' quella massima dell'oggetto scelto per il punto (stessa soglia
    casuale ``r_item`` usata piu' avanti per separare gli oggetti).
    """
    ci = b.new('GeometryNodeCollectionInfo', transform_space='RELATIVE')
    b.bind_input("occ_coll", ci, "Collection")
    b.feed(ci, "Separate Children", False)
    b.feed(ci, "Reset Children", False)
    rl = b.new('GeometryNodeRealizeInstances')
    b.feed(rl, "Geometry", ci.outputs[0])
    tgt = b.join([b.switch('GEOMETRY', b.pb("occ_surf"), None, srf), rl.outputs[0]])
    # fuori dal render e senza "Anche in viewport": bersaglio vuoto, nessun costo
    off = b.boolean('AND', isvp, b.boolean('NOT', b.pb("occ_vp")))
    tgt = b.switch('GEOMETRY', off, tgt, None)

    h = 0.0
    for i in reversed(range(sig["items"])):
        k = "i%d_" % i
        h = b.switch('FLOAT', b.compare('LESS_THAN', r_item, b.pf(k + "hi")), h, b.pf(k + "occh"))

    cam_loc = sout(cam, "Location")
    hidden = None
    for lift in (b.pf("occ_margin"), b.math('ADD', h, b.pf("occ_margin"))):
        up = b.new('ShaderNodeCombineXYZ')
        b.feed(up, "Z", lift)
        p = b.vmath('ADD', pos, up.outputs[0])
        to_c = b.vmath('SUBTRACT', cam_loc, p)
        d = b.vmath('NORMALIZE', to_c)
        rc = b.new('GeometryNodeRaycast')
        b.feed(rc, "Target Geometry", tgt)
        # partenza appena staccata dal punto: la superficie sotto l'oggetto non conta
        b.feed(rc, "Source Position", b.vmath('MULTIPLY_ADD', d, (OCC_EPS,) * 3, p))
        b.feed(rc, "Ray Direction", d)
        b.feed(rc, "Ray Length", b.math('SUBTRACT', b.vmath('LENGTH', to_c), OCC_EPS))
        hit = sout(rc, "Is Hit")
        hidden = hit if hidden is None else b.boolean('AND', hidden, hit)

    near = b.compare('LESS_THAN', dist, b.pf("occ_near"))
    return b.boolean('AND', hidden, b.boolean('NOT', near))


LINE_SEGMENTS = 5


def _wind_tilt(b, t, x, rw):
    """Inclinazione da vento (vettore orizzontale, in radianti) al tempo ``t`` per un
    oggetto a distanza ``x`` lungo la direzione del vento, con valore casuale ``rw``.

    Solo seni, niente rumore: un'onda che viaggia nel verso del vento, un
    inviluppo piu' lento per le raffiche e un'oscillazione laterale veloce con
    fase casuale per oggetto. La stessa formula muove gli alberi e decide quando
    e come si staccano le foglie (core.leaf_release la replica in numpy).
    """
    ph = b.math('SUBTRACT', b.math('MULTIPLY_ADD', t, b.pf("w_om"), b.math('MULTIPLY', rw, b.pf("w_jit"))),
                b.math('MULTIPLY', x, b.pf("w_k")))
    ph2 = b.math('SUBTRACT', b.math('MULTIPLY', t, b.pf("w_om2")), b.math('MULTIPLY', x, b.pf("w_k2")))
    env = b.math('MULTIPLY_ADD', b.math('SINE', ph2), b.pf("w_gh"), b.pf("w_g1"))
    along = b.math('MULTIPLY', env, b.math('MULTIPLY_ADD', b.math('SINE', ph), b.pf("w_a"), b.pf("w_b")))
    ph3 = b.math('MULTIPLY_ADD', t, b.pf("w_om3"), b.math('MULTIPLY', rw, 45.9))
    cross = b.math('MULTIPLY', b.math('SINE', ph3), b.pf("w_c"))
    tilt = b.vmath('ADD', b.vmath('SCALE', b.pv("w_dir"), scale=along), b.vmath('SCALE', b.pv("w_perp"), scale=cross))
    return b.vmath('SCALE', tilt, scale=b.math('MULTIPLY_ADD', rw, 0.4, 0.8))


def _wind_field(b, pos, rw):
    """Inclinazione da vento di ogni punto al tempo della scena."""
    t = sout(b.new('GeometryNodeInputSceneTime'), "Seconds")
    return _wind_tilt(b, t, b.vmath('DOT_PRODUCT', pos, b.pv("w_dir")), rw)


def _tilt_rotate(b, v, tilt):
    """Ruota ``v`` come l'albero inclinato da ``tilt`` (attorno alla base, verso tilt)."""
    tx, ty, _ = b.separate_xyz(tilt)
    axis = b.new('ShaderNodeCombineXYZ')
    b.feed(axis, "X", b.math('MULTIPLY', ty, -1.0))
    b.feed(axis, "Y", tx)
    b.feed(axis, "Z", 1e-6)
    aa = b.new('FunctionNodeAxisAngleToRotation')
    b.feed(aa, "Axis", axis.outputs[0])
    b.feed(aa, "Angle", b.vmath('LENGTH', tilt))
    rv = b.new('FunctionNodeRotateVector')
    b.feed(rv, "Vector", v)
    b.feed(rv, "Rotation", aa.outputs[0])
    return rv.outputs[0]


def _wind_lines(b, sub, line, rot, s, lineh, wr):
    """Linee spezzate realizzate, piegate ad arco dal vento (solo viewport).

    Piega a curvatura costante verso l'asse dell'oggetto ruotato dal vento
    ``wr``: angolo totale 2*phi, cosi' la corda resta inclinata come l'oggetto
    rigido. Approssimata con polinomi (theta perpendicolare all'asse, |theta| ~ 2 phi):
    per il vertice a quota u (0..1) laterale = h*u^2*theta/2, assiale = h*u*(1 - |theta|^2 u^2 / 6).
    """
    rv = b.new('FunctionNodeRotateVector')
    b.feed(rv, "Vector", (0.0, 0.0, 1.0))
    b.feed(rv, "Rotation", rot)
    up = rv.outputs[0]
    g = b.store(sub, "os_lb", 'FLOAT_VECTOR', b.position())
    g = b.store(g, "os_lu", 'FLOAT_VECTOR', up)
    g = b.store(g, "os_lh", 'FLOAT', b.math('MULTIPLY', lineh, s))
    tilt = wr
    if wr is not None:
        cv = b.new('FunctionNodeRotateVector')
        b.feed(cv, "Vector", up)
        b.feed(cv, "Rotation", wr)
        c = cv.outputs[0]
        perp = b.vmath('SUBTRACT', c, b.vmath('SCALE', up, scale=b.vmath('DOT_PRODUCT', c, up)))
        g = b.store(g, "os_lt", 'FLOAT_VECTOR', b.vmath('SCALE', perp, scale=2.0))
    iop = b.new('GeometryNodeInstanceOnPoints')
    b.feed(iop, "Points", g)
    b.feed(iop, "Instance", line)
    rl = b.new('GeometryNodeRealizeInstances')
    b.feed(rl, "Geometry", iop.outputs[0])

    base = b.named_attr("os_lb", 'FLOAT_VECTOR')[0]
    u = b.math('SUBTRACT', b.separate_xyz(b.position())[2], b.separate_xyz(base)[2])
    hu = b.math('MULTIPLY', b.named_attr("os_lh", 'FLOAT')[0], u)
    axial = hu
    pos = base
    if tilt is not None:
        th = b.named_attr("os_lt", 'FLOAT_VECTOR')[0]
        uu = b.math('MULTIPLY', u, u)
        axial = b.math('MULTIPLY', hu, b.math('MULTIPLY_ADD', b.math('MULTIPLY', b.vmath('DOT_PRODUCT', th, th), uu),
                                                -1.0 / 6.0, 1.0))
        pos = b.vmath('ADD', pos, b.vmath('SCALE', th, scale=b.math('MULTIPLY', hu, b.math('MULTIPLY', u, 0.5))))
    pos = b.vmath('ADD', pos, b.vmath('SCALE', b.named_attr("os_lu", 'FLOAT_VECTOR')[0], scale=axial))
    sp = b.new('GeometryNodeSetPosition')
    b.feed(sp, "Geometry", rl.outputs[0])
    b.feed(sp, "Position", pos)
    return sp.outputs[0]


LEAF_FADE_IN = 0.4
LEAF_FADE_OUT = 0.6
LEAF_COLORS = 6
# spostamento dei valori casuali a ogni ciclo di vita (frazioni irrazionali)
LEAF_CYCLE_SHIFT = (0.6180339887, 0.4142135624, 0.7320508076)
# passo (s) delle differenze finite sull'oscillazione dell'albero alla nascita di una foglia
LEAF_DT = 0.03
# esponente della curva di distacco: piu' alto = picchi piu' netti
LEAF_PEAK_EXP = 2.0


def _item_field(b, r_item, n_items, key):
    """Valore del parametro per-oggetto ``key`` dell'oggetto scelto per il punto."""
    v = 0.0
    for i in reversed(range(n_items)):
        k = "i%d_" % i
        v = b.switch('FLOAT', b.compare('LESS_THAN', r_item, b.pf(k + "hi")), v, b.pf(k + key))
    return v


def _leaf_birth(b, parts, start, cyc):
    """Superficie animata (layer agganciato): gli alberi si muovono con il terreno e una
    foglia calcolata solo dal tempo li seguirebbe anche dopo essersi staccata. Una
    Simulation Zone conserva il punto di partenza di ogni foglia, preso alla sua nascita
    (cambio di ciclo); il resto del moto resta analitico. Senza cache (primo frame, salto)
    la partenza e' la posizione attuale dell'albero."""
    si = b.new('GeometryNodeSimulationInput')
    so = b.new('GeometryNodeSimulationOutput')
    si.pair_with_output(so)
    b.feed(si, "Geometry", b.store(parts, "os_lf_cyc", 'FLOAT', -1.0))
    old = b.named_attr("os_lf_cyc", 'FLOAT')[0]
    sp = b.new('GeometryNodeSetPosition')
    b.feed(sp, "Geometry", sout(si, "Geometry"))
    b.feed(sp, "Selection", b.compare('NOT_EQUAL', cyc, old))
    b.feed(sp, "Position", start)
    b.feed(so, "Geometry", b.store(sp.outputs[0], "os_lf_cyc", 'FLOAT', cyc))
    return sout(so, "Geometry"), b.position()


def _falling_leaves(b, sig, emit, r_item, rs, sbd, rw_wind):
    """Foglie che si staccano dalle chiome mosse dal vento, senza simulazione.

    Emettitori: un segmento verticale per albero (oggetti con "Emette foglie"), dentro la
    chioma: da ``lf_lo`` a ``lf_hi`` sopra la base, scalato come l'istanza; lo spessore
    allarga la partenza verso il bordo della chioma. Sono i punti dello scatter prima del
    culling: la scelta casuale non cambia se la camera si muove.

    ``lf_n`` particelle fisse; ognuna rinasce ogni ``lf_life`` secondi con uno sfasamento
    proprio e a ogni ciclo i valori casuali scorrono di una frazione irrazionale. Alla
    nascita (tempo tb) si valuta l'oscillazione del suo albero con la stessa formula che
    lo inclina (``_wind_tilt``) a tb-dt, tb, tb+dt:

    - distacco: la foglia nasce davvero solo con probabilita' legata alla frenata della
      chioma (accelerazione opposta alla velocita', di piu' se si muove sottovento),
      normalizzata da core.leaf_release: picchi di emissione alla fine delle oscillazioni
      e al calo delle raffiche, che scorrono sul campo con l'onda del vento;
    - partenza: il punto del segmento ruotato come l'albero in quell'istante;
    - velocita' iniziale: quella del ramo (velocita' angolare x braccio), che si smorza
      in ``lf_tau`` secondi verso la deriva del vento + la caduta (resistenza lineare,
      posizione in forma chiusa). Ogni frame si calcola da solo.

    Le foglie non nate o a terra restano con dimensione 0 (vertici costanti).
    """
    n = sig["items"]
    s = b.math('MULTIPLY', b.math('MULTIPLY_ADD', rs, _item_field(b, r_item, n, "srange"),
                                  _item_field(b, r_item, n, "smin")), sbd)
    lo = _item_field(b, r_item, n, "lf_lo")
    dz = b.math('MULTIPLY', b.math('SUBTRACT', _item_field(b, r_item, n, "lf_hi"), lo), s)
    em = b.delete(emit, b.compare('LESS_EQUAL', dz, 1e-4))
    pz = b.separate_xyz(b.position())[2]
    a = b.new('ShaderNodeCombineXYZ')
    b.feed(a, "X", dz)
    b.feed(a, "Y", b.math('MULTIPLY', _item_field(b, r_item, n, "lf_r"), s))
    b.feed(a, "Z", pz)
    em = b.store(em, "os_lf_a", 'FLOAT_VECTOR', a.outputs[0])
    w = b.new('ShaderNodeCombineXYZ')
    b.feed(w, "X", rw_wind)
    b.feed(w, "Y", b.math('MAXIMUM', _item_field(b, r_item, n, "wresp"), 0.0))
    b.feed(w, "Z", b.math('MULTIPLY', lo, s))
    em = b.store(em, "os_lf_w", 'FLOAT_VECTOR', w.outputs[0])
    ds = b.new('GeometryNodeAttributeDomainSize')
    ds.component = 'MESH'
    b.feed(ds, "Geometry", em)
    cnt = sout(ds, "Point Count")

    pn = b.new('GeometryNodePoints')
    b.feed(pn, "Count", b.pi("lf_n"))
    parts = pn.outputs[0]

    t = sout(b.new('GeometryNodeInputSceneTime'), "Seconds")
    life = b.pf("lf_life")
    tt = b.math('MULTIPLY_ADD', b.rand_float("seed_lfu"), life, t)
    cyc = b.math('FLOOR', b.math('DIVIDE', tt, life))
    age = b.math('SUBTRACT', tt, b.math('MULTIPLY', cyc, life))
    shift = b.vmath('SCALE', LEAF_CYCLE_SHIFT, scale=cyc)

    def rv(key, mn=(0.0, 0.0, 0.0), mx=(1.0, 1.0, 1.0)):
        return b.separate_xyz(b.vmath('FRACTION', b.vmath('ADD', b.rand_vec(key, mn, mx), shift)))

    ra, rb, rc, rd = rv("seed_lfa"), rv("seed_lfb"), rv("seed_lfc"), rv("seed_lfd")

    def sample(field, dtype):
        si = b.new('GeometryNodeSampleIndex')
        si.data_type = dtype
        si.domain = 'POINT'
        b.feed(si, "Geometry", em)
        b.feed(si, "Value", field)
        idx = b.math('MINIMUM', b.math('FLOOR', b.math('MULTIPLY', ra[0], cnt)), b.math('SUBTRACT', cnt, 1.0))
        b.feed(si, "Index", idx)
        return sout(si, "Value")

    ea = b.separate_xyz(sample(b.named_attr("os_lf_a", 'FLOAT_VECTOR')[0], 'FLOAT_VECTOR'))
    ew = b.separate_xyz(sample(b.named_attr("os_lf_w", 'FLOAT_VECTOR')[0], 'FLOAT_VECTOR'))
    base = sample(b.position(), 'FLOAT_VECTOR')

    # punto del segmento (a riposo, relativo alla base dell'albero)
    ang = b.math('MULTIPLY', ra[2], 2.0 * math.pi)
    rad = b.math('MULTIPLY', b.math('MULTIPLY', b.math('SQRT', rb[0]), ea[1]), b.pf("lf_thick"))
    p0 = b.new('ShaderNodeCombineXYZ')
    b.feed(p0, "X", b.math('MULTIPLY', b.math('COSINE', ang), rad))
    b.feed(p0, "Y", b.math('MULTIPLY', b.math('SINE', ang), rad))
    b.feed(p0, "Z", b.math('MULTIPLY_ADD', ra[1], ea[0], ew[2]))

    # oscillazione dell'albero alla nascita
    tb = b.math('SUBTRACT', t, age)
    xw = b.vmath('DOT_PRODUCT', base, b.pv("w_dir"))

    def tilt_at(dt):
        return b.vmath('SCALE', _wind_tilt(b, b.math('ADD', tb, dt), xw, ew[0]), scale=ew[1])

    th_m, th0, th_p = tilt_at(-LEAF_DT), tilt_at(0.0), tilt_at(LEAF_DT)
    om = b.vmath('SCALE', b.vmath('SUBTRACT', th_p, th_m), scale=0.5 / LEAF_DT)
    al = b.vmath('SCALE', b.vmath('SUBTRACT', b.vmath('ADD', th_p, th_m), b.vmath('SCALE', th0, scale=2.0)),
                 scale=1.0 / (LEAF_DT * LEAF_DT))
    arm = _tilt_rotate(b, p0.outputs[0], th0)
    start = b.vmath('ADD', base, arm)
    if sig.get("follow"):
        parts, start = _leaf_birth(b, parts, start, cyc)
    parts = b.store(parts, "os_lf_g", 'FLOAT', ea[2])

    # velocita' del ramo: velocita' angolare (asse orizzontale) x braccio
    omx, omy, _ = b.separate_xyz(om)
    oav = b.new('ShaderNodeCombineXYZ')
    b.feed(oav, "X", b.math('MULTIPLY', omy, -1.0))
    b.feed(oav, "Y", omx)
    v0 = b.vmath('CROSS_PRODUCT', oav.outputs[0], arm)

    # distacco: frenata della chioma (per unita' di risposta al vento), sottovento di piu'
    wn = b.math('MAXIMUM', b.vmath('LENGTH', om), 1e-6)
    brake = b.math('MAXIMUM', b.math('DIVIDE', b.vmath('DOT_PRODUCT', al, om), b.math('MULTIPLY', wn, -1.0)), 0.0)
    dec = b.math('DIVIDE', brake, b.math('MAXIMUM', ew[1], 1e-3))
    down = b.math('MULTIPLY_ADD', b.math('DIVIDE', b.vmath('DOT_PRODUCT', om, b.pv("w_dir")), wn), 0.5, 0.5)
    shape = b.math('POWER', b.math('MINIMUM', b.math('MULTIPLY', b.math('MULTIPLY', dec, down), b.pf("lf_decinv")),
                                   1.0), LEAF_PEAK_EXP)
    pk = b.math('MULTIPLY_ADD', b.math('SUBTRACT', shape, 1.0), b.pf("lf_sync"), 1.0)
    unborn = b.compare('GREATER_EQUAL', rd[0], pk)

    # moto: dalla velocita' del ramo a quella di regime (deriva + caduta) in tau secondi
    ch = b.pf("lf_chaos")
    vw = b.pf("lf_vw")
    drift = b.math('MULTIPLY', vw, b.math('MULTIPLY_ADD', ch, b.math('SUBTRACT', rb[1], 0.5), 1.0))
    lat = b.math('MULTIPLY', b.math('MULTIPLY', vw, b.math('MULTIPLY', ch, 0.6)),
                 b.math('MULTIPLY_ADD', rb[2], 2.0, -1.0))
    fk = b.math('MULTIPLY_ADD', b.math('MULTIPLY', ch, 0.5), b.math('SUBTRACT', rc[0], 0.5), 1.0)
    vterm = b.vmath('ADD', b.vmath('ADD', b.vmath('SCALE', b.pv("w_dir"), scale=drift),
                                   b.vmath('SCALE', b.pv("w_perp"), scale=lat)),
                    b.vmath('SCALE', b.pv("lf_fall"), scale=fk))
    tau = b.pf("lf_tau")
    relax = b.math('MULTIPLY', tau, b.math('SUBTRACT', 1.0, b.math('EXPONENT', b.math('DIVIDE', b.math(
        'MULTIPLY', age, -1.0), tau))))
    amp = b.math('MULTIPLY_ADD', ch, 0.6, 0.1)
    ws = b.math('MULTIPLY', b.math('MULTIPLY_ADD', rc[1], 0.7, 0.5), 2.0 * math.pi)
    ph = b.math('MULTIPLY_ADD', ws, age, b.math('MULTIPLY', rc[1], 40.0))
    sway = b.math('MULTIPLY', b.math('SINE', ph), amp)
    bob = b.math('MULTIPLY', b.math('COSINE', b.math('MULTIPLY', ph, 1.3)), b.math('MULTIPLY', amp, 0.3))
    wob = b.new('ShaderNodeCombineXYZ')
    b.feed(wob, "Z", bob)
    wobble = b.vmath('ADD', b.vmath('SCALE', b.pv("w_perp"), scale=sway), wob.outputs[0])
    flight = b.vmath('ADD', b.vmath('SCALE', vterm, scale=age),
                     b.vmath('SCALE', b.vmath('SUBTRACT', v0, vterm), scale=relax))
    pos = b.vmath('ADD', b.vmath('ADD', start, flight), wobble)
    spp = b.new('GeometryNodeSetPosition')
    b.feed(spp, "Geometry", parts)
    b.feed(spp, "Position", pos)
    parts = spp.outputs[0]

    # dimensione con comparsa/scomparsa morbida, rotazione che si avvita, colore
    fade = b.math('MULTIPLY',
                  b.math('MINIMUM', b.math('DIVIDE', age, LEAF_FADE_IN), 1.0),
                  b.math('MINIMUM', b.math('DIVIDE', b.math('SUBTRACT', life, age), LEAF_FADE_OUT), 1.0))
    rs_ = b.rand_float("seed_lfs")
    size = b.math('MULTIPLY', b.math('MULTIPLY', b.pf("lf_size"), b.math('MULTIPLY_ADD', rs_, 0.6, 0.7)),
                  b.math('MAXIMUM', fade, 0.0))
    # le foglie a terra (o senza emettitori) restano con dimensione 0 invece di essere
    # eliminate: con un numero di vertici costante Cycles aggiorna solo le posizioni,
    # se cambia ricarica tutta la geometria della scena (secondi per frame)
    dead = b.boolean('OR', b.boolean('OR', b.compare('LESS_THAN', b.separate_xyz(b.position())[2], ea[2]),
                                     b.compare('LESS_THAN', cnt, 0.5)), unborn)
    size = b.switch('FLOAT', dead, size, 0.0)
    parts = b.store(parts, "os_lf_s", 'FLOAT', size)
    spin = b.vmath('SCALE', b.rand_vec("seed_lfspin", (-3.0, -3.0, -3.0), (3.0, 3.0, 3.0)),
                   scale=b.math('MULTIPLY', age, b.math('MULTIPLY_ADD', ch, 2.5, 0.5)))
    eul = b.vmath('ADD', b.rand_vec("seed_lfrot", (0.0, 0.0, 0.0), (6.2832, 6.2832, 6.2832)), spin)
    parts = b.store(parts, "os_lf_rot", 'FLOAT_VECTOR', eul)
    sw = b.new('GeometryNodeIndexSwitch')
    sw.data_type = 'VECTOR'
    while len([x for x in sw.inputs if x.name != "Index" and x.enabled and x.name]) < LEAF_COLORS:
        sw.index_switch_items.new()
    b.feed(sw, "Index", b.math('FLOOR', b.math('MULTIPLY', rc[2], b.pf("lf_ncol"))))
    for j in range(LEAF_COLORS):
        b.feed(sw, str(j), b.pv("lf_c%d" % j))
    col = b.vmath('SCALE', sout(sw, "Output"), scale=b.math('MULTIPLY_ADD', rs_, 0.3, 0.85))
    parts = b.store(parts, "os_leaf_col", 'FLOAT_VECTOR', col)

    # foglia: rombo di 4 vertici (2 triangoli), lungo 1 e largo 0.55
    leaf = b.new('GeometryNodeMeshCircle', fill_type='NGON')
    b.feed(leaf, "Vertices", 4)
    b.feed(leaf, "Radius", 0.5)
    lt = b.new('GeometryNodeTransform')
    b.feed(lt, "Geometry", sout(leaf, "Mesh"))
    b.feed(lt, "Scale", (0.55, 1.0, 1.0))
    sm = b.new('GeometryNodeSetMaterial')
    b.feed(sm, "Geometry", lt.outputs[0])
    b.bind_input("lf_mat", sm, "Material")
    e2r = b.new('FunctionNodeEulerToRotation')
    b.feed(e2r, "Euler", b.named_attr("os_lf_rot", 'FLOAT_VECTOR')[0])
    iop = b.new('GeometryNodeInstanceOnPoints')
    b.feed(iop, "Points", parts)
    b.feed(iop, "Instance", sm.outputs[0])
    b.feed(iop, "Rotation", e2r.outputs[0])
    b.feed(iop, "Scale", b.named_attr("os_lf_s", 'FLOAT')[0])
    # una sola mesh: migliaia di istanze di geometria generata costano molto a Cycles
    # (decine di secondi per frame), qualche decina di migliaia di vertici quasi nulla
    ri = b.new('GeometryNodeRealizeInstances')
    b.feed(ri, "Geometry", iop.outputs[0])
    return ri.outputs[0]


# --------------------------------------------------------------------------
# Fremito della chioma: modificatore sulle varianti delle mesh LOD
# --------------------------------------------------------------------------

FLUTTER_GROUP = "OS Flutter"
FLUTTER_VERSION = 1
FLUTTER_INPUTS = (
    ("Fase", 'NodeSocketFloat', 0.0), ("Ampiezza", 'NodeSocketFloat', 0.2),
    ("Base", 'NodeSocketFloat', 0.0), ("Altezza", 'NodeSocketFloat', 10.0),
    ("Raggio", 'NodeSocketFloat', 4.0), ("Lunghezza onda", 'NodeSocketFloat', 2.0),
    ("Frequenza", 'NodeSocketFloat', 0.9), ("Solo render", 'NodeSocketBool', False),
    ("Asse", 'NodeSocketVector', (0.0, 0.0, 1.0)), ("Asse X", 'NodeSocketVector', (1.0, 0.0, 0.0)),
    ("Asse Y", 'NodeSocketVector', (0.0, 1.0, 0.0)),
)
# direzioni (coordinate locali) e moltiplicatori di tempo/fase delle onde del fremito
_FLUTTER_WAVES = (
    ("x", (0.31, 0.83, 0.47), 1.0, 0.0, 1.0), ("x", (-0.77, 0.21, 0.6), 1.83, 1.3, 0.5),
    ("y", (0.88, -0.29, 0.38), 1.13, 2.1, 1.0), ("y", (0.17, 0.69, -0.7), 2.07, 4.0, 0.5),
    ("z", (0.55, 0.55, 0.62), 1.41, 0.7, 0.3),
)


def flutter_group():
    """Fremito isotropo: somma di seni con fase spaziale (parti vicine della chioma
    si muovono insieme), peso crescente con altezza e distanza dall'asse del tronco.
    Tutto in coordinate locali della mesh: l'istanza poi ruota e scala come sempre."""
    ng = bpy.data.node_groups.get(FLUTTER_GROUP)
    if ng is not None and ng.get("os_flut_ver") == FLUTTER_VERSION:
        return ng
    if ng is None:
        ng = bpy.data.node_groups.new(FLUTTER_GROUP, 'GeometryNodeTree')
    b = Builder(ng, {})
    b.reset()
    for name, typ, dv in FLUTTER_INPUTS:
        sk = ng.interface.new_socket(name, in_out='INPUT', socket_type=typ)
        sk.default_value = dv
    g = {name: b.gi.outputs[name] for name, _t, _d in FLUTTER_INPUTS}
    p = b.position()
    ax = b.vmath('DOT_PRODUCT', p, g["Asse"])
    u = b.maprange(b.math('SUBTRACT', ax, g["Base"]), 0.0, g["Altezza"], 0.0, 1.0)
    radial = b.vmath('SUBTRACT', p, b.vmath('SCALE', g["Asse"], scale=ax))
    rr = b.math('MINIMUM', b.math('DIVIDE', b.vmath('LENGTH', radial), g["Raggio"]), 1.0)
    w = b.math('MULTIPLY', b.math('MULTIPLY', u, u), b.math('MULTIPLY_ADD', rr, 0.65, 0.35))
    kk = b.math('DIVIDE', 2.0 * math.pi, g["Lunghezza onda"])
    t = sout(b.new('GeometryNodeInputSceneTime'), "Seconds")
    tp = b.math('MULTIPLY_ADD', t, b.math('MULTIPLY', g["Frequenza"], 2.0 * math.pi), g["Fase"])
    comp = {"x": None, "y": None, "z": None}
    for axis, dirv, tf, phs, wt in _FLUTTER_WAVES:
        sp = b.math('MULTIPLY', b.vmath('DOT_PRODUCT', p, dirv), kk)
        wv = b.math('MULTIPLY', b.math('SINE', b.math('ADD', b.math('MULTIPLY_ADD', tp, tf, sp), phs)), wt)
        comp[axis] = wv if comp[axis] is None else b.math('ADD', comp[axis], wv)
    a = b.math('MULTIPLY', w, g["Ampiezza"])
    off = b.vmath('ADD', b.vmath('ADD', b.vmath('SCALE', g["Asse X"], scale=b.math('MULTIPLY', comp["x"], a)),
                                 b.vmath('SCALE', g["Asse Y"], scale=b.math('MULTIPLY', comp["y"], a))),
                  b.vmath('SCALE', g["Asse"], scale=b.math('MULTIPLY', comp["z"], a)))
    st = b.new('GeometryNodeSetPosition')
    b.feed(st, "Geometry", b.gi.outputs[0])
    b.feed(st, "Offset", off)
    skip = b.boolean('AND', b.new('GeometryNodeIsViewport').outputs[0], g["Solo render"])
    b.tree["os_flut_ver"] = FLUTTER_VERSION
    b.finish(b.switch('GEOMETRY', skip, st.outputs[0], b.gi.outputs[0]))
    return ng


def build_inst(tree, P, sig):
    b = Builder(tree, P)
    b.reset()
    geo_in = b.gi.outputs[0]

    if sig["preview"]:
        b.finish(geo_in)
        return

    # un solo nodo per superficie: i parametri legati ("surface") devono essere unici
    srf = surface_geometry(b, sig) if (sig.get("follow") or sig.get("occl")) else None
    if sig.get("follow"):
        geo_in = _follow_surface(b, geo_in, sig, srf)

    isvp = b.new('GeometryNodeIsViewport').outputs[0]
    pos = b.position()
    r_item = b.rand_float("seed_item")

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

    if sig.get("backface"):
        # superficie rivolta dalla parte opposta della camera (retro dei rilievi):
        # si usa la normale del terreno, non l'orientamento dell'oggetto
        n_srf, _ = b.named_attr("os_n", 'FLOAT_VECTOR')
        to_c = b.vmath('NORMALIZE', b.vmath('SUBTRACT', sout(cam, "Location"), pos))
        facing = b.vmath('DOT_PRODUCT', b.vmath('NORMALIZE', n_srf), to_c)
        away = b.compare('LESS_THAN', facing, b.pf("bf_lim"))
        near_bf = b.compare('LESS_THAN', dist, b.pf("bf_near"))
        dels.append(b.boolean('AND', away, b.boolean('NOT', near_bf)))

    if sig.get("occl"):
        dels.append(_occlusion(b, sig, srf, isvp, pos, cam, dist, r_item))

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
    # stesso valore casuale (legato all'id del punto) per l'albero e per le sue foglie
    rw_wind = b.rand_float("seed_wind") if sig.get("wind") else None
    if sig.get("wind"):
        pts = b.store(pts, "os_w", 'FLOAT_VECTOR', _wind_field(b, pos, rw_wind))

    # --- campi condivisi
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
    cam_loc = sout(cam, "Location")
    to_cam = b.vmath('SUBTRACT', cam_loc, pos)
    from_cam = b.vmath('SUBTRACT', pos, cam_loc)
    w_attr = b.named_attr("os_w", 'FLOAT_VECTOR')[0] if sig.get("wind") else None
    line = None
    if sig.get("lines"):
        # la stessa spezzata per tutti gli oggetti: 5 segmenti uguali, altezza 1
        ml = b.new('GeometryNodeMeshLine', mode='OFFSET')
        b.feed(ml, "Count", LINE_SEGMENTS + 1)
        b.feed(ml, "Start Location", (0.0, 0.0, 0.0))
        b.feed(ml, "Offset", (0.0, 0.0, 1.0 / LINE_SEGMENTS))
        line = ml.outputs[0]

    nflut = int(sig.get("flut", 0))
    flut_pick = None
    if nflut > 1:
        rn = b.new('FunctionNodeRandomValue')
        rn.data_type = 'INT'
        b.feed(rn, "Min", 0)
        b.feed(rn, "Max", nflut - 1)
        b.bind_input("seed_flut", rn, "Seed")
        flut_pick = sout(rn, "Value")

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

        def oriented(key):
            # Object Info 'ORIGINAL' ignora la trasformazione dell'oggetto: si
            # riapplicano rotazione e scala (dell'oggetto stesso, o della sorgente
            # per LOD e proxy generati, la cui mesh e' nello spazio della sorgente)
            gi = b.obj_info(k + key, 'ORIGINAL', True)
            g = sout(gi, "Geometry")
            if nflut > 1 and key in ("src", "lod1", "lod2", "lod3"):
                # varianti del fremito (stessa mesh, fase diversa): una per istanza con Pick Instance
                g = b.join([g] + [sout(b.obj_info(k + key + "_f%d" % j, 'ORIGINAL', True), "Geometry")
                                  for j in range(1, nflut)])
            xi = b.obj_info(k + key + "_xf", 'ORIGINAL', False)
            tg = b.new('GeometryNodeTransform')
            b.feed(tg, "Geometry", g)
            b.feed(tg, "Rotation", sout(xi, "Rotation"))
            b.feed(tg, "Scale", sout(xi, "Scale"))
            return tg.outputs[0]

        srcg = b.obj_info(k + "srcg", 'ORIGINAL', False)
        geos = [oriented("src")]
        for lv in (1, 2, 3):
            geos.append(oriented("lod%d" % lv))
        bb = b.new('GeometryNodeBoundBox')
        b.feed(bb, "Geometry", sout(srcg, "Geometry"))
        bbt = b.new('GeometryNodeTransform')
        b.feed(bbt, "Geometry", sout(bb, "Bounding Box"))
        b.feed(bbt, "Rotation", sout(srcg, "Rotation"))
        b.feed(bbt, "Scale", sout(srcg, "Scale"))
        geos.append(b.switch('GEOMETRY', b.pb(k + "hasprx"), bbt.outputs[0], oriented("proxy")))

        # scala
        s = b.math('MULTIPLY_ADD', rs, b.pf(k + "srange"), b.pf(k + "smin"))
        s = b.math('MULTIPLY', s, sbd)
        jv = b.vmath('MULTIPLY_ADD', rjv, b.pv(k + "jit"), (1.0, 1.0, 1.0))
        sv = b.vmath('SCALE', jv, scale=s)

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

        # vento: rotazione rigida attorno alla base, inclinazione os_w * risposta
        rot_obj, wr, tilt = rot, None, None
        if w_attr is not None:
            tilt = b.vmath('SCALE', w_attr, scale=b.pf(k + "wresp"))
            tx, ty, _ = b.separate_xyz(tilt)
            axis = b.new('ShaderNodeCombineXYZ')
            b.feed(axis, "X", b.math('MULTIPLY', ty, -1.0))
            b.feed(axis, "Y", tx)
            b.feed(axis, "Z", 1e-6)
            aa = b.new('FunctionNodeAxisAngleToRotation')
            b.feed(aa, "Axis", axis.outputs[0])
            b.feed(aa, "Angle", b.vmath('LENGTH', tilt))
            wr = aa.outputs[0]
            rw_ = b.new('FunctionNodeRotateRotation', rotation_space='GLOBAL')
            b.feed(rw_, "Rotation", rot)
            b.feed(rw_, "Rotate By", wr)
            rot_obj = rw_.outputs[0]

        lines = _wind_lines(b, sub, line, rot, s, b.pf(k + "lineh"), wr) if line is not None else None

        # billboard: oltre la distanza billboard, se l'oggetto ne ha uno attivo.
        # Ha la precedenza anche sui placeholder; senza billboard resta l'ultimo LOD.
        # "Solo billboard": a qualsiasi distanza
        use_bb = b.boolean('AND', b.boolean('OR', bb_attr, b.pb(k + "bbonly")), b.pb(k + "bbon"))
        no_bb = b.boolean('NOT', use_bb)

        iops = []
        for lv in range(5):
            iop = b.new('GeometryNodeInstanceOnPoints')
            b.feed(iop, "Points", sub)
            b.feed(iop, "Selection", b.boolean('AND', lod_sel[lv], no_bb))
            b.feed(iop, "Instance", geos[lv])
            b.feed(iop, "Rotation", rot_obj)
            b.feed(iop, "Scale", sv)
            if flut_pick is not None and lv < 4:
                b.feed(iop, "Pick Instance", True)
                b.feed(iop, "Instance Index", flut_pick)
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
        # orientamento: asse del billboard tra Z del mondo (0) e normale (1),
        # poi rotazione solo attorno a quell'asse con la faccia (-Y) verso la camera
        bmix = b.new('ShaderNodeMix', data_type='VECTOR')
        try:
            bmix.factor_mode = 'UNIFORM'
        except Exception:
            pass
        b.feed(bmix, "Factor", b.pf(k + "bbup"))
        b.feed(bmix, "A", (0.0, 0.0, 1.0))
        b.feed(bmix, "B", n_attr)
        bb_up = b.new('FunctionNodeAlignRotationToVector', axis='Z', pivot_axis='AUTO')
        b.feed(bb_up, "Factor", 1.0)
        b.feed(bb_up, "Vector", b.vmath('NORMALIZE', sout(bmix, "Result")))
        # direzione della camera nello spazio locale dell'asse: rotazione attorno
        # al suo Z locale finche' -Y guarda la camera
        inv_up = b.new('FunctionNodeInvertRotation')
        b.feed(inv_up, "Rotation", bb_up.outputs[0])
        cl = b.new('FunctionNodeRotateVector')
        b.feed(cl, "Vector", to_cam)
        b.feed(cl, "Rotation", inv_up.outputs[0])
        cx, cy, _ = b.separate_xyz(cl.outputs[0])
        yaw = b.math('ADD', b.math('ARCTAN2', cy, cx), math.pi / 2.0)
        yaw_e = b.new('ShaderNodeCombineXYZ')
        b.feed(yaw_e, "Z", yaw)
        yaw_r = b.new('FunctionNodeEulerToRotation')
        b.feed(yaw_r, "Euler", yaw_e.outputs[0])
        face = b.new('FunctionNodeRotateRotation', rotation_space='LOCAL')
        b.feed(face, "Rotation", bb_up.outputs[0])
        b.feed(face, "Rotate By", yaw_r.outputs[0])
        face_rot = face.outputs[0]
        if wr is not None:
            fw = b.new('FunctionNodeRotateRotation', rotation_space='GLOBAL')
            b.feed(fw, "Rotation", face_rot)
            b.feed(fw, "Rotate By", wr)
            face_rot = fw.outputs[0]
        iop = b.new('GeometryNodeInstanceOnPoints')
        b.feed(iop, "Points", sub_bb)
        b.feed(iop, "Selection", use_bb)
        b.feed(iop, "Instance", oriented("bb"))
        b.feed(iop, "Rotation", face_rot)
        b.feed(iop, "Scale", sv)
        iops.append(iop.outputs[0])
        tr = b.new('GeometryNodeTranslateInstances')
        b.feed(tr, "Instances", b.join(iops))
        b.feed(tr, "Translation", b.pv(k + "sink"))
        b.feed(tr, "Local Space", True)
        out = tr.outputs[0]
        if lines is not None:
            # Switch e' pigro: in viewport non si calcolano le istanze, in render le linee
            out = b.switch('GEOMETRY', isvp, out, lines)
        item_out.append(out)

    inst = b.join(item_out) if item_out else b.join([])
    show_pts = b.boolean('AND', isvp, b.pb("vp_points"))
    if sig.get("leaves"):
        # solo foglie (viewport): lo Switch e' pigro, gli oggetti non vengono calcolati
        solo = b.boolean('AND', isvp, b.pb("lf_solo"))
        inst = b.join([b.switch('GEOMETRY', solo, inst, None), _falling_leaves(b, sig, geo_in, r_item, rs, sbd, rw_wind)])
        show_pts = b.boolean('AND', show_pts, b.boolean('NOT', solo))
    m2p = b.new('GeometryNodeMeshToPoints')
    b.feed(m2p, "Mesh", pts)
    b.feed(m2p, "Radius", 0.06)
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
