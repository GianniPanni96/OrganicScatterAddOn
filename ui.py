# SPDX-License-Identifier: GPL-3.0-or-later
import textwrap

import bpy
from bpy.types import Menu, Panel, UIList

from . import core, presets
from .props import DISPLAY_MODES, UI_TABS

MODE_ICON = {m[0]: m[3] for m in DISPLAY_MODES}
MODE_DESC = {m[0]: m[2] for m in DISPLAY_MODES}
TYPE_ICON = {'MESH': 'MESH_DATA', 'CURVE': 'CURVE_DATA', 'SURFACE': 'SURFACE_DATA',
             'FONT': 'FONT_DATA', 'META': 'META_DATA'}


def fmt_num(n):
    if n >= 1e6:
        return "%.1fM" % (n / 1e6)
    if n >= 1e3:
        return "%.1fk" % (n / 1e3)
    return "%d" % n


def wrap(layout, context, text, icon='NONE'):
    width = max(int((context.region.width if context.region else 300) / 7.0) - 4, 20)
    col = layout.column(align=True)
    for i, line in enumerate(textwrap.wrap(text, width)):
        col.label(text=line, icon=icon if i == 0 else 'BLANK1' if icon != 'NONE' else 'NONE')
    return col


def draw_follow_status(layout, L):
    if not L.frozen or not L.follow_surface:
        return
    if core.is_following(L):
        layout.label(text="Agganciata: segue le deformazioni", icon='SNAP_FACE')
    else:
        _alert(layout, "Non agganciata: sblocca e ricongela")


def _alert(layout, text, icon='ERROR'):
    r = layout.row()
    r.alert = True
    r.label(text=text, icon=icon)


def _split(layout):
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False
    return col


# ==========================================================================
# Liste
# ==========================================================================

class OS_UL_layers(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        obj = item.obj
        if not core.is_layer(obj):
            layout.label(text="(layer mancante)", icon='ERROR')
            return
        L = obj.os_layer
        row = layout.row(align=True)
        row.prop(obj, "name", text="", emboss=False, icon=MODE_ICON.get(L.display_mode, 'PARTICLES'))
        if L.preview_density:
            row.label(text="", icon='IMAGE_ZDEPTH')
        if L.dirty:
            row.label(text="", icon='FILE_REFRESH')
        # congelamento cliccabile: acceso = congelato, spento = libero
        fz = row.row(align=True)
        fz.active = L.frozen
        fz.operator("oscatter.freeze", text="", icon='FREEZE', emboss=False).layer = obj.name
        row.prop(obj, "hide_viewport", text="", emboss=False)
        row.prop(obj, "hide_render", text="", emboss=False)


class OS_UL_items(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        L = data
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        sub = row.row(align=True)
        sub.active = item.enabled
        if item.obj is None:
            sub.label(text="(vuoto)", icon='ERROR')
            return
        sub.label(text=item.obj.name, icon=TYPE_ICON.get(item.obj.type, 'OBJECT_DATA'))
        lc = L.lod_count
        ready = item.proxy is not None and all(getattr(item, "lod%d" % k) is not None for k in range(1, lc + 1))
        total = sum(it.weight for it in L.items if it.enabled and it.obj is not None)
        pct = (item.weight / total * 100.0) if (total > 0 and item.enabled) else 0.0
        st = sub.row(align=True)
        st.alignment = 'RIGHT'
        if L.wind_use and L.leaves_use and item.leaves_emit:
            st.label(text="", icon='OUTLINER_OB_POINTCLOUD')
        if item.billboard is not None and item.use_billboard and L.use_billboards:
            st.label(text="", icon='IMAGE_PLANE')
        st.label(text="%.0f%%" % pct, icon='CHECKMARK' if ready else 'DECORATE')


# ==========================================================================
# Menu
# ==========================================================================

class OS_MT_transform_presets(Menu):
    bl_label = "Preset trasformazione"
    bl_idname = "OS_MT_transform_presets"

    def draw(self, context):
        lay = self.layout
        lay.label(text="Oggetto attivo")
        for k, v in presets.TRANSFORM_PRESETS.items():
            op = lay.operator("oscatter.transform_preset", text=v[0], icon=v[2])
            op.preset, op.scope = k, 'ACTIVE'
        lay.separator()
        lay.label(text="Tutti gli oggetti")
        for k, v in presets.TRANSFORM_PRESETS.items():
            op = lay.operator("oscatter.transform_preset", text=v[0], icon=v[2])
            op.preset, op.scope = k, 'ALL'


class OS_MT_display_all(Menu):
    bl_label = "Visualizza tutti i layer come"
    bl_idname = "OS_MT_display_all"

    def draw(self, context):
        lay = self.layout
        for m in DISPLAY_MODES:
            lay.operator("oscatter.display_all", text=m[1], icon=m[3]).mode = m[0]


# ==========================================================================
# Pannelli: testata fissa (layer, visualizzazione, schede) + pannelli della scheda scelta
# ==========================================================================

class _Base:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Scatter"


class _Tab(_Base):
    """Pannello di una scheda: visibile solo con un layer attivo e la sua scheda scelta."""
    bl_parent_id = "OS_PT_main"
    tab = ''

    @classmethod
    def poll(cls, context):
        return context.scene.os_settings.ui_tab == cls.tab and core.active_layer(context) is not None


class _ItemTab(_Tab):
    """Pannello che mostra l'oggetto selezionato nell'elenco della scheda Oggetti."""

    @classmethod
    def poll(cls, context):
        if not super().poll(context):
            return False
        L = _layer_props(context)
        return 0 <= L.item_index < len(L.items)

    def draw_header(self, context):
        it = _item(context)
        self.layout.label(text=it.obj.name if it.obj else "", icon='OBJECT_DATA')


def _layer_props(context):
    return core.active_layer(context).os_layer


def _item(context):
    L = _layer_props(context)
    return L.items[L.item_index]


def _frozen_note(layout, L, what="modificare"):
    """Distribuzione congelata: controlli bloccati, con il pulsante per sbloccare."""
    if not L.frozen:
        return
    r = layout.row(align=True)
    r.label(text="Congelata", icon='FREEZE')
    r.operator("oscatter.freeze", text="Sblocca per " + what, icon='UNLOCKED')


class OS_PT_main(_Base, Panel):
    bl_label = "Organic Scatter"
    bl_idname = "OS_PT_main"

    def draw_header(self, context):
        self.layout.label(text="", icon='OUTLINER_OB_POINTCLOUD')

    def draw(self, context):
        lay = self.layout
        S = context.scene.os_settings
        if not len(S.layer_refs):
            self.draw_onboarding(lay)
            return

        row = lay.row()
        row.template_list("OS_UL_layers", "", S, "layer_refs", S, "layer_index", rows=3)
        col = row.column(align=True)
        col.operator("oscatter.layer_add", text="", icon='ADD')
        col.operator("oscatter.layer_remove", text="", icon='REMOVE')
        col.separator()
        col.operator("oscatter.layer_duplicate", text="", icon='DUPLICATE')
        col.separator()
        col.operator("oscatter.refresh", text="", icon='FILE_REFRESH').all_layers = False
        col.prop(S, "auto_update", text="", icon='PLAY' if S.auto_update else 'PAUSE', toggle=True)

        obj = core.active_layer(context)
        if obj is None:
            return
        L = obj.os_layer

        # visualizzazione del layer attivo
        r = lay.row(align=True)
        r.scale_y = 1.2
        r.prop(L, "display_mode", expand=True, icon_only=True)
        r.separator()
        r.operator("oscatter.toggle_preview", text="", icon='IMAGE_ZDEPTH', depress=L.preview_density)
        r.menu("OS_MT_display_all", text="", icon='DOWNARROW_HLT')
        c = lay.column(align=True)
        if L.display_mode == 'HYBRID':
            c.prop(L, "hybrid_range", text="Raggio LOD")
        c.prop(L, "viewport_pct", text="Visibili", slider=True)

        self.draw_status(context, lay, L)
        if L.dirty:
            r = lay.row()
            r.alert = True
            r.operator("oscatter.refresh", text="Applica modifiche in sospeso", icon='FILE_REFRESH').all_layers = False

        # schede
        lay.separator(factor=0.5)
        # scheda attiva con il nome, le altre solo icona (nome nel tooltip)
        r = lay.row(align=True)
        r.scale_y = 1.4
        for key, name, _d, icon, _i in UI_TABS:
            r.prop_enum(S, "ui_tab", key, text=name if S.ui_tab == key else "", icon=icon)

    def draw_onboarding(self, lay):
        box = lay.box()
        col = box.column(align=True)
        col.label(text="Inizia in 3 passi", icon='INFO')
        col.separator()
        col.label(text="1. Seleziona la superficie (es. terreno)", icon='MESH_GRID')
        col.label(text="2. Prepara una collezione di oggetti", icon='OUTLINER_COLLECTION')
        col.label(text="3. Scegli un pattern naturale", icon='OUTLINER_OB_POINTCLOUD')
        row = lay.row()
        row.scale_y = 1.8
        row.operator("oscatter.layer_add", text="Nuovo scatter", icon='ADD')

    def draw_status(self, context, lay, L):
        """Una riga di riepilogo e, sotto, solo i problemi da risolvere."""
        col = lay.column(align=True)
        d, capped, area = core.effective_density(L)
        n_items = len([i for i in L.items if i.enabled and i.obj])
        col.label(text="%d oggetti • %s m² • max %s" % (n_items, fmt_num(area), fmt_num(area * d)),
                  icon='FREEZE' if L.frozen else 'INFO')
        if not core.surface_objects(L):
            _alert(col, "Nessuna superficie (scheda Distribuzione)")
        if not n_items:
            _alert(col, "Nessun oggetto attivo da distribuire")
        if capped:
            _alert(col, "Densita' ridotta a %.3f/m² dal limite" % d)
        if core.active_camera(L, context.scene) is None:
            _alert(col, "Nessuna camera: LOD disattivati")
        if L.frozen and L.follow_surface and not core.is_following(L):
            _alert(col, "Non agganciata: sblocca e ricongela")


# ---------------------------------------------------------------- Oggetti

class OS_PT_items(_Tab, Panel):
    bl_label = "Oggetti"
    bl_idname = "OS_PT_items"
    tab = 'OBJECTS'

    def draw_header(self, context):
        self.layout.label(text="", icon='OUTLINER_COLLECTION')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        row = lay.row(align=True)
        row.prop(L, "source_collection", text="")
        row.operator("oscatter.items_sync", text="", icon='FILE_REFRESH')

        row = lay.row()
        row.template_list("OS_UL_items", "", L, "items", L, "item_index", rows=5)
        col = row.column(align=True)
        col.operator("oscatter.item_add_selected", text="", icon='ADD')
        col.operator("oscatter.item_remove", text="", icon='REMOVE')
        col.separator()
        col.menu("OS_MT_transform_presets", text="", icon='PRESET')
        col.operator("oscatter.item_copy_to_all", text="", icon='COPYDOWN')


class OS_PT_item(_ItemTab, Panel):
    bl_label = ""
    bl_idname = "OS_PT_item"
    tab = 'OBJECTS'

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        it = _item(context)
        if it.obj is None:
            lay.prop(it, "obj")
        col = _split(lay)
        col.prop(it, "weight", slider=True)
        col.separator()
        sub = col.column(align=True)
        sub.prop(it, "scale_min", text="Scala min")
        sub.prop(it, "scale_max", text="Max")
        col.prop(it, "scale_jitter", slider=True)
        col.separator()
        col.prop(it, "align_normal", slider=True)
        col.prop(it, "rot_z")
        col.prop(it, "tilt")
        col.prop(it, "sink")
        col.separator()
        r = col.row()
        r.active = L.wind_use
        r.prop(it, "wind_response", slider=True)
        r = col.row()
        r.active = L.wind_use and L.leaves_use
        r.prop(it, "leaves_emit")
        r = lay.row(align=True)
        r.menu("OS_MT_transform_presets", text="Preset", icon='PRESET')
        r.operator("oscatter.item_copy_to_all", text="Copia su tutti", icon='COPYDOWN')


# ---------------------------------------------------------------- Distribuzione

class OS_PT_surface(_Tab, Panel):
    bl_label = "Superficie"
    bl_idname = "OS_PT_surface"
    tab = 'DIST'

    def draw_header(self, context):
        self.layout.label(text="", icon='MESH_GRID')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        _frozen_note(lay, L, "cambiarla")
        sc = lay.column(align=True)
        sc.enabled = not L.frozen
        sc.row(align=True).prop(L, "surface_mode", expand=True)
        r = sc.row(align=True)
        surfs = core.surface_objects(L)
        r.alert = not surfs
        if L.surface_mode == 'OBJECT':
            r.prop(L, "surface", text="")
        else:
            r.prop(L, "surface_collection", text="")
        r.operator("oscatter.select", text="", icon='RESTRICT_SELECT_OFF').what = 'SURFACE'
        r.operator("oscatter.surface_from_selected", text="", icon='EYEDROPPER')
        if L.surface_mode == 'COLLECTION' and L.surface_collection is not None:
            sc.label(text="%d oggetti mesh come un'unica superficie" % len(surfs), icon='INFO')


class OS_PT_distribution(_Tab, Panel):
    bl_label = "Densita'"
    bl_idname = "OS_PT_distribution"
    tab = 'DIST'

    def draw_header(self, context):
        self.layout.label(text="", icon='OUTLINER_OB_POINTCLOUD')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        _frozen_note(lay, L)
        col = lay.column()
        col.enabled = not L.frozen

        top = col.row()
        top.template_icon_view(L, "density_preset", show_labels=True, scale=6.0, scale_popup=5.0)
        p = presets.PRESET_LOOKUP.get(L.density_preset)
        if p:
            r = col.row(align=True)
            r.label(text=p[1], icon='OUTLINER_OB_POINTCLOUD')
            r.operator("oscatter.density_preset", text="", icon='LOOP_BACK')
            wrap(col, context, p[2])
        col.separator()

        col.row().prop(L, "method", expand=True)
        sub = col.column(align=True)
        sub.prop(L, "density")
        if L.method == 'POISSON':
            sub.prop(L, "min_distance")
        r = col.row(align=True)
        r.prop(L, "seed")
        r.operator("oscatter.randomize_seed", text="", icon='MOD_NOISE')

        d, capped, area = core.effective_density(L)
        r = col.row(align=True)
        r.prop(L, "use_limit", text="")
        rr = r.row(align=True)
        rr.active = L.use_limit
        rr.prop(L, "max_instances")
        if capped:
            _alert(col, "Limite attivo: %.3f/m² effettivi" % d)
        col.prop(L, "scale_by_density", slider=True)
        col.separator()
        col.operator("oscatter.toggle_preview", text="Anteprima densita'", icon='IMAGE_ZDEPTH',
                     depress=L.preview_density)
        if L.preview_density:
            col.prop(L, "preview_subdiv")
            wrap(col, context, "Giallo = densita' piena, blu scuro = vuoto. Visibile in Material Preview/Rendered.",
                 'INFO')


def _mask_box(layout, context, L, key, label, icon, body):
    box = layout.box()
    use = getattr(L, key + "_use")
    show = getattr(L, "show_" + key)
    row = box.row(align=True)
    if use:
        row.prop(L, "show_" + key, text="", icon='DOWNARROW_HLT' if show else 'RIGHTARROW', emboss=False)
    else:
        row.label(text="", icon='BLANK1')
    row.prop(L, key + "_use", text="")
    sub = row.row(align=True)
    sub.active = use
    sub.label(text=label, icon=icon)
    if use:
        sub.prop(L, key + "_strength", text="", slider=True)
    if show and use:
        col = box.column()
        col.active = use
        col.use_property_split = True
        col.use_property_decorate = False
        body(col)


MASK_KEYS = ("noise", "clump", "slope", "alt", "attr", "prox")


class OS_PT_masks(_Tab, Panel):
    bl_label = "Mappe di densita'"
    bl_idname = "OS_PT_masks"
    tab = 'DIST'

    def draw_header(self, context):
        L = _layer_props(context)
        n = sum(bool(getattr(L, k + "_use")) for k in MASK_KEYS)
        self.layout.label(text="(%d)" % n if n else "", icon='MOD_MASK')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        lay.enabled = not L.frozen

        def noise(c):
            c.prop(L, "noise_size", text="Dimensione")
            c.prop(L, "noise_coverage", slider=True)
            c.prop(L, "noise_softness", text="Bordi", slider=True)
            c.prop(L, "noise_detail")
            c.prop(L, "noise_invert")

        def clump(c):
            c.row().prop(L, "clump_shape", expand=True)
            c.prop(L, "clump_cell", text="Distanza")
            c.prop(L, "clump_radius", text="Raggio")
            if L.clump_shape == 'RING':
                c.prop(L, "clump_ring_width", text="Spessore")
            c.prop(L, "clump_softness", slider=True)
            c.prop(L, "clump_fill", text="Attivi", slider=True)
            c.prop(L, "clump_irregularity", text="Irregolari", slider=True)
            c.prop(L, "clump_invert")

        def slope(c):
            sub = c.column(align=True)
            sub.prop(L, "slope_min", text="Pendenza min")
            sub.prop(L, "slope_max", text="Max")
            c.prop(L, "slope_falloff")
            c.label(text="0° = piano   90° = parete", icon='INFO')

        def alt(c):
            c.prop(L, "alt_relative", text="Relativa (0-1)")
            sub = c.column(align=True)
            if L.alt_relative:
                sub.prop(L, "alt_min_rel", text="Quota min", slider=True)
                sub.prop(L, "alt_max_rel", text="Max", slider=True)
                c.prop(L, "alt_falloff_rel", slider=True)
            else:
                sub.prop(L, "alt_min", text="Quota min")
                sub.prop(L, "alt_max", text="Max")
                c.prop(L, "alt_falloff")
            _, z0, z1 = core.layer_surface_stats(L)
            c.label(text="Superficie: da %.1f a %.1f m" % (z0, z1), icon='INFO')

        def attr(c):
            surfs = core.surface_objects(L)
            if surfs:
                c.prop_search(L, "attr_name", surfs[0], "vertex_groups", text="Gruppo")
            else:
                c.prop(L, "attr_name")
            if len(surfs) > 1:
                missing = [s.name for s in surfs if L.attr_name and s.vertex_groups.get(L.attr_name) is None]
                if missing:
                    _alert(c, "Gruppo assente su %d oggetti: li' niente scatter" % len(missing))
            c.prop(L, "attr_invert")
            c.operator("oscatter.paint_mask", text="Dipingi maschera", icon='BRUSH_DATA')

        def prox(c):
            c.prop(L, "prox_object")
            c.prop(L, "prox_collection")
            if L.prox_object is None and L.prox_collection is None:
                _alert(c, "Scegli un oggetto o una collezione")
            c.row().prop(L, "prox_mode", expand=True)
            c.prop(L, "prox_distance")
            c.prop(L, "prox_falloff")

        _mask_box(lay, context, L, "noise", "Macchie", 'MOD_NOISE', noise)
        _mask_box(lay, context, L, "clump", "Ammassi", 'STICKY_UVS_LOC', clump)
        _mask_box(lay, context, L, "slope", "Pendenza", 'IPO_EASE_IN_OUT', slope)
        _mask_box(lay, context, L, "alt", "Altitudine", 'EMPTY_SINGLE_ARROW', alt)
        _mask_box(lay, context, L, "attr", "Dipinta", 'BRUSH_DATA', attr)
        _mask_box(lay, context, L, "prox", "Prossimita'", 'PIVOT_CURSOR', prox)


class OS_PT_freeze(_Tab, Panel):
    bl_label = "Congelamento"
    bl_idname = "OS_PT_freeze"
    tab = 'DIST'

    def draw_header(self, context):
        self.layout.label(text="", icon='FREEZE')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        r = lay.row()
        r.scale_y = 1.4
        if L.frozen:
            r.operator("oscatter.freeze", text="Sblocca distribuzione", icon='UNLOCKED', depress=True)
        else:
            r.operator("oscatter.freeze", text="Congela distribuzione", icon='FREEZE')
        lay.prop(L, "follow_surface")
        draw_follow_status(lay, L)
        wrap(lay, context, "Congelata, la distribuzione non si ricalcola: camera e LOD restano fluidi. "
                           "Si congela e sblocca anche dall'icona nell'elenco dei layer.", 'INFO')


# ---------------------------------------------------------------- LOD

class OS_PT_lod(_Tab, Panel):
    bl_label = "Livelli di dettaglio"
    bl_idname = "OS_PT_lod"
    tab = 'LOD'

    def draw_header(self, context):
        self.layout.label(text="", icon='MOD_DECIM')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        col = lay.column()
        col.prop(L, "lod_count")
        col.prop(L, "lod_method", text="")
        col.prop(L, "lod_foliage")

        box = col.box()
        t = box.column(align=True)
        head = t.row()
        head.label(text="Livello")
        head.label(text="Poligoni")
        head.label(text="Da distanza")
        r = t.row()
        r.label(text="LOD0")
        r.label(text="100%")
        r.label(text="0 m")
        for k in range(1, L.lod_count + 1):
            r = t.row(align=True)
            r.label(text="LOD%d" % k)
            if L.lod_method == 'UNSUBDIV':
                r.label(text="-%d suddiv." % k)
            else:
                r.prop(L, "lod_ratio%d" % k, text="")
            r.prop(L, "lod_dist%d" % k, text="")
        if L.use_billboards:
            r = t.row(align=True)
            r.label(text="Billboard")
            n_bb = len([i for i in L.items if i.billboard is not None and i.use_billboard])
            r.label(text="%d oggetti" % n_bb)
            r.prop(L, "bb_distance", text="")
        dists = [getattr(L, "lod_dist%d" % k) for k in range(1, L.lod_count + 1)]
        if any(b <= a for a, b in zip(dists, dists[1:])):
            _alert(t, "Le distanze devono crescere")
        if L.use_billboards and dists and L.bb_distance <= dists[-1]:
            _alert(t, "Billboard prima dell'ultimo LOD")
        wrap(box, context, "Trascinando le distanze, le zone LOD appaiono in viewport.", 'INFO')

        r = col.row(align=True)
        r.scale_y = 1.5
        r.operator("oscatter.generate_lods", text="Genera LOD + placeholder", icon='MOD_DECIM').scope = 'ALL'
        r = col.row(align=True)
        r.operator("oscatter.generate_lods", text="Solo attivo", icon='OBJECT_DATA').scope = 'ACTIVE'
        r.operator("oscatter.clear_lods", text="Rimuovi", icon='TRASH')


class OS_PT_proxy(_Tab, Panel):
    bl_label = "Placeholder"
    bl_idname = "OS_PT_proxy"
    tab = 'LOD'

    def draw_header(self, context):
        self.layout.label(text="", icon='MESH_CUBE')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        lay.row().prop(L, "proxy_type", expand=True)
        r = lay.row(align=True)
        if L.proxy_type == 'HULL':
            r.prop(L, "proxy_faces")
        r.prop(L, "proxy_display", text="")
        lay.label(text="Si generano con 'Genera LOD + placeholder'", icon='INFO')


class OS_PT_billboard(_Tab, Panel):
    bl_label = "Billboard"
    bl_idname = "OS_PT_billboard"
    tab = 'LOD'
    bl_options = {'DEFAULT_CLOSED'}

    def draw_header(self, context):
        self.layout.prop(_layer_props(context), "use_billboards", text="")

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        col = _split(lay)
        col.active = L.use_billboards
        col.prop(L, "bb_distance", text="Da distanza")
        col.prop(L, "bb_views")
        col.prop(L, "bb_resolution")
        col.prop(L, "bb_samples")
        col.prop(L, "bb_translucency", slider=True)
        r = lay.row(align=True)
        r.scale_y = 1.4
        r.operator("oscatter.generate_billboards", text="Genera billboard", icon='RENDER_STILL').scope = 'ALL'
        r = lay.row(align=True)
        r.operator("oscatter.generate_billboards", text="Solo attivo", icon='OBJECT_DATA').scope = 'ACTIVE'
        r.operator("oscatter.clear_billboards", text="Rimuovi", icon='TRASH')
        wrap(lay, context, "Piano che ruota verso la camera con la vista renderizzata corrispondente (albedo, "
                           "normali, traslucenza). Ultimo livello, oltre la distanza billboard.", 'INFO')


class OS_PT_assign(_ItemTab, Panel):
    bl_label = ""
    bl_idname = "OS_PT_assign"
    tab = 'LOD'
    bl_options = {'DEFAULT_CLOSED'}

    def draw_header(self, context):
        it = _item(context)
        self.layout.label(text="Assegna a mano: " + (it.obj.name if it.obj else "-"), icon='OBJECT_DATA')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        it = _item(context)
        c = lay.column(align=True)
        for k in range(1, L.lod_count + 1):
            c.prop(it, "lod%d" % k)
        c.prop(it, "proxy", text="Proxy")
        r = c.row(align=True)
        r.prop(it, "billboard", text="Billboard")
        r.prop(it, "use_billboard", text="", icon='HIDE_OFF' if it.use_billboard else 'HIDE_ON')
        if it.billboard is not None:
            bc = lay.column()
            bc.active = it.use_billboard and L.use_billboards
            bc.prop(it, "billboard_only")
            bc.prop(it, "bb_up", slider=True)
            wrap(bc, context, "Il piano del billboard deve avere la faccia verso -Y e l'alto verso +Z "
                              "(rotazione e scala dell'oggetto vengono rispettate).", 'INFO')
        lay.label(text="L'oggetto si sceglie nella scheda Oggetti", icon='INFO')


# ---------------------------------------------------------------- Camera

class OS_PT_camera(_Tab, Panel):
    bl_label = "Camera"
    bl_idname = "OS_PT_camera"
    tab = 'CAMERA'

    def draw_header(self, context):
        self.layout.label(text="", icon='CAMERA_DATA')

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        col = _split(lay)
        r = col.row(align=True)
        r.prop(L, "camera")
        r.operator("oscatter.select", text="", icon='RESTRICT_SELECT_OFF').what = 'CAMERA'
        if L.camera is None:
            sc = context.scene.camera
            col.label(text="Usa: %s" % (sc.name if sc else "nessuna camera di scena"), icon='CAMERA_DATA')
        col.prop(L, "lod_dither", text="Transizione LOD", slider=True)


class _Cull(_Tab):
    """Culling: interruttore nella testata del pannello."""
    tab = 'CAMERA'
    flag = ''

    def draw_header(self, context):
        self.layout.prop(_layer_props(context), self.flag, text="")


class OS_PT_cull_frustum(_Cull, Panel):
    bl_label = "Fuori inquadratura"
    bl_idname = "OS_PT_cull_frustum"
    flag = "frustum_cull"

    def draw(self, context):
        L = _layer_props(context)
        col = _split(self.layout)
        col.active = L.frustum_cull
        col.prop(L, "frustum_margin", text="Margine", slider=True)
        col.prop(L, "frustum_pad", text="Ingombro")
        col.prop(L, "near_keep", text="Mantieni entro")
        col.prop(L, "frustum_viewport")
        cam = core.active_camera(L, context.scene)
        if L.frustum_cull and cam is not None and cam.data.type == 'ORTHO':
            _alert(col, "Camera ortografica: non supportato")


class OS_PT_cull_backface(_Cull, Panel):
    bl_label = "Versanti nascosti"
    bl_idname = "OS_PT_cull_backface"
    flag = "backface_cull"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        L = _layer_props(context)
        col = _split(self.layout)
        col.active = L.backface_cull
        col.prop(L, "backface_tolerance")
        col.prop(L, "near_keep", text="Mantieni entro")


class OS_PT_cull_occlusion(_Cull, Panel):
    bl_label = "Oggetti occlusi"
    bl_idname = "OS_PT_cull_occlusion"
    flag = "occlusion_cull"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        L = _layer_props(context)
        col = _split(self.layout)
        col.active = L.occlusion_cull
        col.prop(L, "occlusion_margin")
        col.prop(L, "occlusion_surface")
        col.prop(L, "occlusion_collection")
        col.prop(L, "near_keep", text="Mantieni entro")
        col.prop(L, "occlusion_viewport")
        if L.occlusion_cull and not L.occlusion_surface and L.occlusion_collection is None:
            col.label(text="Nessun ostacolo: niente da nascondere", icon='INFO')


class OS_PT_cull_far(_Cull, Panel):
    bl_label = "Limite distanza"
    bl_idname = "OS_PT_cull_far"
    flag = "use_far_cull"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        L = _layer_props(context)
        col = _split(self.layout)
        col.active = L.use_far_cull
        col.prop(L, "far_distance")


# ---------------------------------------------------------------- Vento

class OS_PT_wind(_Tab, Panel):
    bl_label = "Vento"
    bl_idname = "OS_PT_wind"
    tab = 'WIND'

    def draw_header(self, context):
        self.layout.prop(_layer_props(context), "wind_use", text="")

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        lay.prop(L, "wind_preset", text="Preset")
        col = _split(lay)
        col.active = L.wind_use
        col.prop(L, "wind_direction")
        col.prop(L, "wind_strength")
        col.prop(L, "wind_lean", slider=True)
        col.separator()
        col.prop(L, "wind_frequency")
        col.prop(L, "wind_wavelength")
        col.prop(L, "wind_gust", slider=True)
        col.prop(L, "wind_turbulence", slider=True)
        col.prop(L, "wind_variation", slider=True)
        lay.prop_enum(L, "display_mode", 'LINES', text="Anteprima con linee vento")
        wrap(lay, context, "Avvia la riproduzione per vedere il movimento. La rigidita' di ogni oggetto e' la "
                           "'Risposta al vento' (scheda Oggetti).", 'INFO')


class OS_PT_flutter(_Tab, Panel):
    bl_label = "Fremito chioma"
    bl_idname = "OS_PT_flutter"
    tab = 'WIND'
    bl_options = {'DEFAULT_CLOSED'}

    def draw_header(self, context):
        L = _layer_props(context)
        self.layout.active = L.wind_use
        self.layout.prop(L, "flutter_use", text="")

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        col = _split(lay)
        col.active = L.wind_use and L.flutter_use
        col.prop(L, "flutter_amount", slider=True)
        col.prop(L, "flutter_frequency")
        col.prop(L, "flutter_size")
        col.prop(L, "flutter_variants")
        col.prop(L, "flutter_render_only")
        wrap(lay, context, "Deforma chioma e rami delle mesh LOD (non si vede con le linee vento). Si regola "
                           "anche dopo aver generato i LOD.", 'INFO')


class OS_PT_leaves(_Tab, Panel):
    bl_label = "Foglie in volo"
    bl_idname = "OS_PT_leaves"
    tab = 'WIND'
    bl_options = {'DEFAULT_CLOSED'}

    def draw_header(self, context):
        L = _layer_props(context)
        self.layout.active = L.wind_use
        self.layout.prop(L, "leaves_use", text="")

    def draw(self, context):
        lay = self.layout
        L = _layer_props(context)
        col = _split(lay)
        col.active = L.wind_use and L.leaves_use
        col.prop(L, "leaves_rate")
        col.prop(L, "leaves_lifetime")
        col.prop(L, "leaves_size")
        col.separator()
        col.prop(L, "leaves_sync", slider=True)
        col.prop(L, "leaves_inertia")
        col.prop(L, "leaves_spread", slider=True)
        col.separator()
        col.prop(L, "leaves_drift", slider=True)
        col.prop(L, "leaves_chaos", slider=True)
        col.prop(L, "leaves_velocity")
        col.separator()
        n = max(1, min(L.leaf_ncol or 6, 6))
        r = col.row(align=True)
        r.use_property_split = False
        for j in range(n):
            r.prop(L, "leaf_col%d" % j, text="")
        r.operator("oscatter.sample_leaf_colors", text="", icon='EYEDROPPER')
        col.prop(L, "leaves_solo")
        if L.leaves_use:
            n, rate, _m = core.leaf_budget(L)
            short = rate < L.leaves_rate * 0.99
            msg = "%s particelle, %.0f foglie/s in media." % (fmt_num(n), rate)
            if short:
                msg += " Limite di %s particelle: abbassa la durata o il distacco sulle frenate." % fmt_num(
                    core.LEAF_MAX)
            else:
                msg += " Emettono gli oggetti con 'Albero: perde foglie' (scheda Oggetti)."
            wrap(lay, context, msg, 'ERROR' if short else 'INFO')


classes = (OS_UL_layers, OS_UL_items, OS_MT_transform_presets, OS_MT_display_all, OS_PT_main,
           OS_PT_items, OS_PT_item,
           OS_PT_surface, OS_PT_distribution, OS_PT_masks, OS_PT_freeze,
           OS_PT_lod, OS_PT_proxy, OS_PT_billboard, OS_PT_assign,
           OS_PT_camera, OS_PT_cull_frustum, OS_PT_cull_backface, OS_PT_cull_occlusion, OS_PT_cull_far,
           OS_PT_wind, OS_PT_flutter, OS_PT_leaves)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
