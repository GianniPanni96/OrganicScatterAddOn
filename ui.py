# SPDX-License-Identifier: GPL-3.0-or-later
import textwrap

import bpy
from bpy.types import Menu, Panel, UIList

from . import core, presets
from .props import DISPLAY_MODES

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
        r = layout.row()
        r.alert = True
        r.label(text="Non agganciata: sblocca e ricongela", icon='ERROR')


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
        if L.frozen:
            row.label(text="", icon='FREEZE')
        if L.preview_density:
            row.label(text="", icon='IMAGE_ZDEPTH')
        if L.dirty:
            row.label(text="", icon='FILE_REFRESH')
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


# ==========================================================================
# Pannelli
# ==========================================================================

class _Base:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Scatter"


class _Sub(_Base):
    bl_parent_id = "OS_PT_main"

    @classmethod
    def poll(cls, context):
        return core.active_layer(context) is not None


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

        obj = core.active_layer(context)
        if obj is not None:
            self.draw_summary(context, lay, obj)

        row = lay.row(align=True)
        row.label(text="Tutti i layer:")
        for m in DISPLAY_MODES:
            row.operator("oscatter.display_all", text="", icon=m[3]).mode = m[0]
        row.separator()
        row.prop(S, "auto_update", text="Live", toggle=True)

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

    def draw_summary(self, context, lay, obj):
        L = obj.os_layer
        box = lay.box()
        col = box.column(align=True)
        sc = col.column(align=True)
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
            sc.label(text="%d oggetti mesh come un'unica superficie" % len(surfs), icon='MESH_GRID')
        if L.frozen:
            col.label(text="Sblocca per cambiare superficie", icon='FREEZE')
        col.separator()
        cam = core.active_camera(L, context.scene)
        r = col.row(align=True)
        if cam is not None:
            r.label(text=cam.name + ("" if L.camera else "  (camera di scena)"), icon='CAMERA_DATA')
            r.operator("oscatter.select", text="", icon='RESTRICT_SELECT_OFF', emboss=False).what = 'CAMERA'
        else:
            r.alert = True
            r.label(text="Nessuna camera: LOD disattivati", icon='ERROR')
        d, capped, area = core.effective_density(L)
        n_items = len([i for i in L.items if i.enabled and i.obj])
        col.label(text="%d oggetti  •  %s m²" % (n_items, fmt_num(area)), icon='INFO')
        col.label(text="Fino a %s istanze" % fmt_num(area * d), icon='BLANK1')
        if capped:
            r = col.row()
            r.alert = True
            r.label(text="Densita' ridotta a %.3f/m² dal limite" % d, icon='ERROR')
        if not n_items:
            r = col.row()
            r.alert = True
            r.label(text="Nessun oggetto attivo da distribuire", icon='ERROR')
        if L.frozen:
            col.label(text="Distribuzione congelata", icon='FREEZE')
        r = box.row(align=True)
        r.prop(L, "display_mode", expand=True, icon_only=True)
        r.separator()
        r.operator("oscatter.toggle_preview", text="", icon='IMAGE_ZDEPTH', depress=L.preview_density)
        if L.dirty:
            r = box.row()
            r.alert = True
            r.operator("oscatter.refresh", text="Applica modifiche in sospeso", icon='FILE_REFRESH').all_layers = False


class OS_PT_items(_Sub, Panel):
    bl_label = "Oggetti"
    bl_idname = "OS_PT_items"

    def draw_header(self, context):
        self.layout.label(text="", icon='OUTLINER_COLLECTION')

    def draw(self, context):
        lay = self.layout
        obj = core.active_layer(context)
        L = obj.os_layer
        row = lay.row(align=True)
        row.prop(L, "source_collection", text="")
        row.operator("oscatter.items_sync", text="", icon='FILE_REFRESH')

        row = lay.row()
        row.template_list("OS_UL_items", "", L, "items", L, "item_index", rows=4)
        col = row.column(align=True)
        col.operator("oscatter.item_add_selected", text="", icon='ADD')
        col.operator("oscatter.item_remove", text="", icon='REMOVE')
        col.separator()
        col.menu("OS_MT_transform_presets", text="", icon='PRESET')
        col.operator("oscatter.item_copy_to_all", text="", icon='COPYDOWN')

        if not (0 <= L.item_index < len(L.items)):
            return
        it = L.items[L.item_index]
        box = lay.box()
        head = box.row(align=True)
        head.label(text=it.obj.name if it.obj else "Oggetto", icon='OBJECT_DATA')
        head.menu("OS_MT_transform_presets", text="Preset", icon='PRESET')
        if it.obj is None:
            box.prop(it, "obj")
        col = box.column()
        col.use_property_split = True
        col.use_property_decorate = False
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
        r = col.row()
        r.active = L.wind_use
        r.prop(it, "wind_response", slider=True)
        col.separator()
        col.operator("oscatter.item_copy_to_all", text="Copia su tutti gli oggetti", icon='COPYDOWN')


class OS_PT_distribution(_Sub, Panel):
    bl_label = "Distribuzione"
    bl_idname = "OS_PT_distribution"

    def draw_header(self, context):
        self.layout.label(text="", icon='OUTLINER_OB_POINTCLOUD')

    def draw(self, context):
        lay = self.layout
        obj = core.active_layer(context)
        L = obj.os_layer
        if L.frozen:
            box = lay.box()
            box.label(text="Distribuzione congelata", icon='FREEZE')
            draw_follow_status(box, L)
            box.operator("oscatter.freeze", text="Sblocca per modificare", icon='UNLOCKED')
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
            r = col.row()
            r.alert = True
            r.label(text="Limite attivo: %.3f/m² effettivi" % d, icon='ERROR')
        col.separator()
        col.prop(L, "scale_by_density", slider=True)
        col.separator()
        r = col.row(align=True)
        r.scale_y = 1.3
        r.operator("oscatter.toggle_preview", text="Anteprima densita'", icon='IMAGE_ZDEPTH', depress=L.preview_density)
        if L.preview_density:
            col.prop(L, "preview_subdiv")
            wrap(col, context, "Giallo = densita' piena, blu scuro = vuoto. Visibile in Material Preview/Rendered.", 'INFO')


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


class OS_PT_masks(_Sub, Panel):
    bl_label = "Mappe di densita'"
    bl_idname = "OS_PT_masks"
    bl_parent_id = "OS_PT_distribution"

    def draw(self, context):
        lay = self.layout
        obj = core.active_layer(context)
        L = obj.os_layer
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
                    r = c.row()
                    r.alert = True
                    r.label(text="Gruppo assente su %d oggetti: li' niente scatter" % len(missing), icon='ERROR')
            c.prop(L, "attr_invert")
            c.operator("oscatter.paint_mask", text="Dipingi maschera", icon='BRUSH_DATA')

        def prox(c):
            c.prop(L, "prox_object")
            c.prop(L, "prox_collection")
            if L.prox_object is None and L.prox_collection is None:
                r = c.row()
                r.alert = True
                r.label(text="Scegli un oggetto o una collezione", icon='ERROR')
            c.row().prop(L, "prox_mode", expand=True)
            c.prop(L, "prox_distance")
            c.prop(L, "prox_falloff")

        _mask_box(lay, context, L, "noise", "Macchie", 'MOD_NOISE', noise)
        _mask_box(lay, context, L, "clump", "Ammassi", 'STICKY_UVS_LOC', clump)
        _mask_box(lay, context, L, "slope", "Pendenza", 'IPO_EASE_IN_OUT', slope)
        _mask_box(lay, context, L, "alt", "Altitudine", 'EMPTY_SINGLE_ARROW', alt)
        _mask_box(lay, context, L, "attr", "Dipinta", 'BRUSH_DATA', attr)
        _mask_box(lay, context, L, "prox", "Prossimita'", 'PIVOT_CURSOR', prox)


class OS_PT_lod(_Sub, Panel):
    bl_label = "LOD & Placeholder"
    bl_idname = "OS_PT_lod"

    def draw_header(self, context):
        self.layout.label(text="", icon='MOD_DECIM')

    def draw(self, context):
        lay = self.layout
        obj = core.active_layer(context)
        L = obj.os_layer
        col = lay.column()
        r = col.row(align=True)
        r.prop(L, "lod_count")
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
            r = t.row()
            r.alert = True
            r.label(text="Le distanze devono crescere", icon='ERROR')
        if L.use_billboards and dists and L.bb_distance <= dists[-1]:
            r = t.row()
            r.alert = True
            r.label(text="Billboard prima dell'ultimo LOD", icon='ERROR')
        box.label(text="Modifica le distanze (drag o frecce): il frustum delle zone LOD appare in viewport", icon='INFO')

        col.separator()
        col.label(text="Placeholder (viewport)")
        col.row().prop(L, "proxy_type", expand=True)
        r = col.row(align=True)
        if L.proxy_type == 'HULL':
            r.prop(L, "proxy_faces")
        r.prop(L, "proxy_display", text="")

        col.separator()
        r = col.row(align=True)
        r.scale_y = 1.5
        r.operator("oscatter.generate_lods", text="Genera LOD + placeholder", icon='MOD_DECIM').scope = 'ALL'
        r = col.row(align=True)
        r.operator("oscatter.generate_lods", text="Solo attivo", icon='OBJECT_DATA').scope = 'ACTIVE'
        r.operator("oscatter.clear_lods", text="Rimuovi", icon='TRASH')

        # ---- billboard
        col.separator()
        box = col.box()
        head = box.row(align=True)
        head.prop(L, "use_billboards", text="")
        head.label(text="Billboard (ultimo LOD)", icon='IMAGE_PLANE')
        bcol = box.column()
        bcol.active = L.use_billboards
        bcol.use_property_split = True
        bcol.use_property_decorate = False
        bcol.prop(L, "bb_distance", text="Da distanza")
        bcol.prop(L, "bb_views")
        bcol.prop(L, "bb_resolution")
        bcol.prop(L, "bb_samples")
        bcol.prop(L, "bb_translucency", slider=True)
        r = box.row(align=True)
        r.scale_y = 1.4
        r.operator("oscatter.generate_billboards", text="Genera billboard", icon='RENDER_STILL').scope = 'ALL'
        r = box.row(align=True)
        r.operator("oscatter.generate_billboards", text="Solo attivo", icon='OBJECT_DATA').scope = 'ACTIVE'
        r.operator("oscatter.clear_billboards", text="Rimuovi", icon='TRASH')
        wrap(box, context, "Mappe: albedo, normale tangente, normale globale, traslucenza. Il piano ruota "
                           "attorno a Z per guardare la camera e mostra la vista che corrisponde alla "
                           "rotazione dell'oggetto.", 'INFO')

        if 0 <= L.item_index < len(L.items):
            it = L.items[L.item_index]
            box = col.box()
            box.label(text="Assegnazione manuale: %s" % (it.obj.name if it.obj else "-"), icon='OBJECT_DATA')
            c = box.column(align=True)
            for k in range(1, L.lod_count + 1):
                c.prop(it, "lod%d" % k)
            c.prop(it, "proxy", text="Proxy")
            r = c.row(align=True)
            r.prop(it, "billboard", text="Billboard")
            r.prop(it, "use_billboard", text="", icon='HIDE_OFF' if it.use_billboard else 'HIDE_ON')
            if it.billboard is not None:
                bc = box.column()
                bc.active = it.use_billboard and L.use_billboards
                bc.prop(it, "billboard_only")
                bc.prop(it, "bb_up", slider=True)
                wrap(bc, context, "Il piano del billboard deve avere la faccia verso -Y e l'alto verso +Z "
                                  "(rotazione e scala dell'oggetto vengono rispettate).", 'INFO')


class OS_PT_camera(_Sub, Panel):
    bl_label = "Camera & Culling"
    bl_idname = "OS_PT_camera"
    bl_parent_id = "OS_PT_lod"

    def draw(self, context):
        lay = self.layout
        obj = core.active_layer(context)
        L = obj.os_layer
        col = lay.column()
        col.use_property_split = True
        col.use_property_decorate = False
        col.prop(L, "camera")
        if L.camera is None:
            sc = context.scene.camera
            col.label(text="Usa: %s" % (sc.name if sc else "nessuna camera di scena"), icon='CAMERA_DATA')
        col.prop(L, "lod_dither", text="Transizione", slider=True)
        col.separator()
        col.prop(L, "frustum_cull")
        sub = col.column()
        sub.active = L.frustum_cull
        sub.prop(L, "frustum_margin", text="Margine", slider=True)
        sub.prop(L, "frustum_pad", text="Ingombro")
        sub.prop(L, "near_keep", text="Mantieni entro")
        sub.prop(L, "frustum_viewport")
        cam = core.active_camera(L, context.scene)
        if L.frustum_cull and cam is not None and cam.data.type == 'ORTHO':
            sub.label(text="Camera ortografica: frustum non supportato", icon='ERROR')
        col.separator()
        col.prop(L, "backface_cull")
        sub = col.column()
        sub.active = L.backface_cull
        sub.prop(L, "backface_tolerance")
        col.separator()
        col.prop(L, "occlusion_cull")
        sub = col.column()
        sub.active = L.occlusion_cull
        sub.prop(L, "occlusion_margin")
        sub.prop(L, "occlusion_surface")
        sub.prop(L, "occlusion_collection")
        sub.prop(L, "near_keep", text="Mantieni entro")
        sub.prop(L, "occlusion_viewport")
        if L.occlusion_cull and not L.occlusion_surface and L.occlusion_collection is None:
            sub.label(text="Nessun ostacolo: niente da nascondere", icon='INFO')
        col.separator()
        col.prop(L, "use_far_cull", text="Limite distanza")
        sub = col.column()
        sub.active = L.use_far_cull
        sub.prop(L, "far_distance")


class OS_PT_viewport(_Sub, Panel):
    bl_label = "Viewport & Prestazioni"
    bl_idname = "OS_PT_viewport"

    def draw_header(self, context):
        self.layout.label(text="", icon='RESTRICT_VIEW_OFF')

    def draw(self, context):
        lay = self.layout
        obj = core.active_layer(context)
        L = obj.os_layer
        col = lay.column()
        g = col.grid_flow(columns=2, align=True, even_columns=True)
        g.scale_y = 1.3
        g.prop_enum(L, "display_mode", 'POINTS')
        g.prop_enum(L, "display_mode", 'PROXY')
        g.prop_enum(L, "display_mode", 'HYBRID')
        g.prop_enum(L, "display_mode", 'LOD')
        g.prop_enum(L, "display_mode", 'LINES')
        wrap(col, context, MODE_DESC[L.display_mode])
        if L.display_mode == 'HYBRID':
            col.prop(L, "hybrid_range")
        col.prop(L, "viewport_pct", slider=True)
        col.separator()
        r = col.row()
        r.scale_y = 1.4
        if L.frozen:
            r.operator("oscatter.freeze", text="Sblocca distribuzione", icon='UNLOCKED', depress=True)
        else:
            r.operator("oscatter.freeze", text="Congela distribuzione", icon='FREEZE')
        col.prop(L, "follow_surface")
        draw_follow_status(col, L)
        box = col.box()
        wrap(box, context, "Flusso consigliato: 'Punti' per regolare la densita', 'Ibrido' mentre componi, "
                           "'LOD' per controllare il risultato finale. Congela la distribuzione per animare la camera "
                           "in tempo reale: con 'Segui superficie animata' gli oggetti restano agganciati anche a un "
                           "terreno deformato nel tempo.", 'INFO')


class OS_PT_wind(_Sub, Panel):
    bl_label = "Vento"
    bl_idname = "OS_PT_wind"
    bl_options = {'DEFAULT_CLOSED'}

    def draw_header(self, context):
        self.layout.prop(core.active_layer(context).os_layer, "wind_use", text="", icon='FORCE_WIND')

    def draw(self, context):
        lay = self.layout
        L = core.active_layer(context).os_layer
        lay.prop(L, "wind_preset", text="Preset")
        col = lay.column()
        col.use_property_split = True
        col.use_property_decorate = False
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
        r = lay.row()
        r.scale_y = 1.3
        r.prop_enum(L, "display_mode", 'LINES', text="Anteprima con linee vento")
        wrap(lay, context, "Avvia la riproduzione dell'animazione per vedere il movimento. La 'Risposta al vento' "
                           "di ogni oggetto (pannello Oggetti) lo rende piu' rigido o piu' flessibile.", 'INFO')

        box = lay.box()
        box.active = L.wind_use
        box.prop(L, "flutter_use", icon='OUTLINER_OB_FORCE_FIELD')
        col = box.column()
        col.use_property_split = True
        col.use_property_decorate = False
        col.active = L.wind_use and L.flutter_use
        col.prop(L, "flutter_amount", slider=True)
        col.prop(L, "flutter_frequency")
        col.prop(L, "flutter_size")
        col.prop(L, "flutter_variants")
        col.prop(L, "flutter_render_only")
        if L.flutter_use:
            wrap(box, context, "Deforma chioma e rami delle mesh LOD (le linee vento non lo mostrano: usa "
                               "la viewport LOD o un render). Si regola anche dopo aver generato i LOD.", 'INFO')

        box = lay.box()
        box.active = L.wind_use
        box.prop(L, "leaves_use", icon='OUTLINER_OB_POINTCLOUD')
        col = box.column()
        col.use_property_split = True
        col.use_property_decorate = False
        col.active = L.wind_use and L.leaves_use
        col.prop(L, "leaves_rate")
        col.prop(L, "leaves_lifetime")
        col.prop(L, "leaves_size")
        col.prop(L, "leaves_chaos", slider=True)
        col.prop(L, "leaves_drift", slider=True)
        col.prop(L, "leaves_fall")
        n = max(1, min(L.leaf_ncol or 6, 6))
        r = col.row(align=True)
        r.use_property_split = False
        for j in range(n):
            r.prop(L, "leaf_col%d" % j, text="")
        r.operator("oscatter.sample_leaf_colors", text="", icon='EYEDROPPER')
        if L.leaves_use:
            alive = min(int(L.leaves_rate * L.leaves_lifetime + 0.999), core.LEAF_MAX)
            wrap(box, context, "%d foglie in volo al massimo. Partono dalle chiome (altezza calcolata dalle "
                               "foglie degli oggetti) e seguono la direzione del vento." % alive, 'INFO')


classes = (OS_UL_layers, OS_UL_items, OS_MT_transform_presets, OS_PT_main, OS_PT_items,
           OS_PT_distribution, OS_PT_masks, OS_PT_lod, OS_PT_camera, OS_PT_wind, OS_PT_viewport)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
