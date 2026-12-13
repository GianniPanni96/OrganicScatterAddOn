# SPDX-License-Identifier: GPL-3.0-or-later
import random

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy.types import Operator

from . import core, lods, presets
from .props import DISPLAY_MODES


def _layer(context):
    return core.active_layer(context)


class _LayerOp:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _layer(context) is not None


# ==========================================================================
# Layer
# ==========================================================================

class OS_OT_layer_add(Operator):
    bl_idname = "oscatter.layer_add"
    bl_label = "Nuovo scatter"
    bl_description = "Crea un nuovo layer di scatter: superficie + collezione di oggetti + pattern naturale"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        S = context.scene.os_settings
        act = context.active_object
        if act is not None and act.type == 'MESH' and not core.is_layer(act):
            S.new_surface = act
        if len(_selected_surface_meshes(context)) >= 2:
            S.new_surface_mode = 'COLLECTION'
            S.new_surface_collection = None
        col = context.collection
        if col is not None and col != context.scene.collection and len(col.all_objects) and S.new_surface not in col.all_objects[:]:
            S.new_collection = col
        else:
            # collezione del primo oggetto selezionato diverso dalla superficie
            for o in context.selected_objects:
                if o != S.new_surface and o.users_collection:
                    c = o.users_collection[0]
                    if c != context.scene.collection:
                        S.new_collection = c
                        break
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        S = context.scene.os_settings
        lay = self.layout
        col = lay.column()
        col.label(text="1. Superficie su cui distribuire", icon='MESH_GRID')
        col.row().prop(S, "new_surface_mode", expand=True)
        if S.new_surface_mode == 'OBJECT':
            col.prop(S, "new_surface", text="")
        else:
            col.prop(S, "new_surface_collection", text="")
            if S.new_surface_collection is None:
                n = len(_selected_surface_meshes(context))
                col.label(text="Vuoto = usa i %d oggetti mesh selezionati" % n, icon='INFO')
        col.separator()
        col.label(text="2. Collezione di oggetti da distribuire", icon='OUTLINER_COLLECTION')
        col.prop(S, "new_collection", text="")
        if S.new_collection is not None:
            n = len([o for o in S.new_collection.all_objects if o.type in core.SOURCE_TYPES])
            col.label(text="%d oggetti trovati" % n, icon='INFO')
        col.separator()
        col.label(text="3. Pattern di distribuzione", icon='OUTLINER_OB_POINTCLOUD')
        col.template_icon_view(S, "new_preset", show_labels=True, scale=5.0, scale_popup=5.0)
        col.prop(S, "new_density")
        col.separator()
        col.prop(S, "new_gen_lods")
        col.prop(S, "new_hide_source")

    def execute(self, context):
        S = context.scene.os_settings
        surf_coll = None
        if S.new_surface_mode == 'COLLECTION':
            surf_coll = S.new_surface_collection
            if surf_coll is None:
                objs = _selected_surface_meshes(context)
                if not objs:
                    self.report({'ERROR'}, "Scegli una collezione superficie o seleziona gli oggetti mesh")
                    return {'CANCELLED'}
                surf_coll = core.surface_collection_from(objs, "OS Superficie - %s" % objs[0].name)
        elif S.new_surface is None:
            self.report({'ERROR'}, "Scegli una superficie")
            return {'CANCELLED'}
        if S.new_collection is None:
            self.report({'ERROR'}, "Scegli una collezione di oggetti")
            return {'CANCELLED'}
        obj = core.create_layer(context, S.new_surface, S.new_collection, surface_collection=surf_coll)
        L = obj.os_layer
        with core.suspended():
            L.density = S.new_density
        presets.apply_density_preset(obj, S.new_preset, update=False)
        if S.new_gen_lods and len(L.items):
            _generate(context, obj, list(L.items), self)
        if S.new_hide_source and S.new_collection != context.scene.collection:
            lc = core.find_layer_collection(context.view_layer.layer_collection, S.new_collection)
            sources = set(S.new_collection.all_objects[:])
            if lc is not None and not any(s in sources for s in core.surface_objects(L)):
                lc.exclude = True
        core.update_layer(obj, context.scene, force=True)
        self.report({'INFO'}, "Creato %s con %d oggetti" % (obj.name, len(L.items)))
        return {'FINISHED'}


class OS_OT_layer_remove(_LayerOp, Operator):
    bl_idname = "oscatter.layer_remove"
    bl_label = "Elimina scatter"
    bl_description = "Elimina il layer di scatter attivo (gli oggetti sorgente e i LOD restano)"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        core.remove_layer(context, _layer(context))
        return {'FINISHED'}


class OS_OT_layer_duplicate(_LayerOp, Operator):
    bl_idname = "oscatter.layer_duplicate"
    bl_label = "Duplica scatter"
    bl_description = "Duplica il layer attivo con un nuovo seed (es. per un secondo strato di vegetazione)"

    def execute(self, context):
        src = _layer(context)
        new = src.copy()
        new.data = bpy.data.meshes.new(src.name)
        for c in src.users_collection:
            c.objects.link(new)
        with core.suspended():
            new.os_layer.seed = random.randint(0, 9999)
            new.os_layer.frozen = False
            new.os_layer.anchored = False
            new.os_layer.flutter_uid = 0
        core.sync_refs(context.scene)
        S = context.scene.os_settings
        for i, r in enumerate(S.layer_refs):
            if r.obj == new:
                S.layer_index = i
        core.update_layer(new, context.scene, force=True)
        return {'FINISHED'}


class OS_OT_refresh(Operator):
    bl_idname = "oscatter.refresh"
    bl_label = "Aggiorna"
    bl_description = "Ricostruisce i nodi di tutti i layer (o solo di quello attivo)"
    bl_options = {'REGISTER', 'UNDO'}

    all_layers: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        core.sync_refs(context.scene)
        if self.all_layers:
            core.update_all(context.scene, force=True)
        elif _layer(context):
            core.update_layer(_layer(context), context.scene, force=True)
        return {'FINISHED'}


class OS_OT_select(_LayerOp, Operator):
    bl_idname = "oscatter.select"
    bl_label = "Seleziona"
    bl_description = "Seleziona l'oggetto indicato"

    what: EnumProperty(items=[('LAYER', "Scatter", ""), ('SURFACE', "Superficie", ""), ('CAMERA', "Camera", "")])

    def execute(self, context):
        obj = _layer(context)
        if self.what == 'SURFACE':
            targets = core.surface_objects(obj.os_layer)
        else:
            t = obj if self.what == 'LAYER' else core.active_camera(obj.os_layer, context.scene)
            targets = [t] if t is not None else []
        targets = [t for t in targets if t.name in context.view_layer.objects]
        if not targets:
            self.report({'WARNING'}, "Oggetto non disponibile nel view layer")
            return {'CANCELLED'}
        for o in context.selected_objects:
            o.select_set(False)
        for t in targets:
            t.select_set(True)
        context.view_layer.objects.active = targets[0]
        return {'FINISHED'}


def _selected_surface_meshes(context):
    return [o for o in context.selected_objects
            if o.type == 'MESH' and not core.is_layer(o) and not o.get("os_generated")]


class OS_OT_surface_from_selected(_LayerOp, Operator):
    bl_idname = "oscatter.surface_from_selected"
    bl_label = "Usa selezionati come superficie"
    bl_description = ("Un oggetto selezionato: diventa la superficie. Piu' oggetti: vengono raccolti in una "
                      "collezione superficie (restano nelle loro collezioni) e trattati come un'unica superficie")

    def execute(self, context):
        obj = _layer(context)
        L = obj.os_layer
        if L.frozen:
            self.report({'WARNING'}, "Sblocca la distribuzione per cambiare superficie")
            return {'CANCELLED'}
        sources = {it.obj for it in L.items}
        objs = [o for o in _selected_surface_meshes(context) if o not in sources]
        if not objs:
            self.report({'ERROR'}, "Seleziona uno o piu' oggetti mesh (non gli oggetti da distribuire)")
            return {'CANCELLED'}
        with core.suspended():
            if len(objs) == 1:
                L.surface_mode = 'OBJECT'
                L.surface = objs[0]
            else:
                L.surface_collection = core.surface_collection_from(objs, "OS Superficie - %s" % obj.name)
                L.surface_mode = 'COLLECTION'
        core.update_layer(obj, context.scene, force=True)
        self.report({'INFO'}, "Superficie: %s" % (objs[0].name if len(objs) == 1 else "%d oggetti" % len(objs)))
        return {'FINISHED'}


# ==========================================================================
# Oggetti sorgente
# ==========================================================================

class OS_OT_items_sync(_LayerOp, Operator):
    bl_idname = "oscatter.items_sync"
    bl_label = "Sincronizza collezione"
    bl_description = "Aggiorna la lista con gli oggetti della collezione sorgente (le impostazioni esistenti restano)"

    def execute(self, context):
        obj = _layer(context)
        n = core.sync_items(obj)
        core.update_layer(obj, context.scene)
        self.report({'INFO'}, "%d nuovi oggetti" % n)
        return {'FINISHED'}


class OS_OT_item_add_selected(_LayerOp, Operator):
    bl_idname = "oscatter.item_add_selected"
    bl_label = "Aggiungi selezionati"
    bl_description = "Aggiunge gli oggetti selezionati nella viewport alla lista"

    def execute(self, context):
        obj = _layer(context)
        L = obj.os_layer
        have = {it.obj for it in L.items}
        n = 0
        with core.suspended():
            for o in context.selected_objects:
                if o.type in core.SOURCE_TYPES and not core.is_layer(o) and o not in have \
                        and o not in core.surface_objects(L) \
                        and not o.get("os_generated"):
                    it = L.items.add()
                    it.obj = o
                    p = core.guess_transform_preset(o.name)
                    if p:
                        presets.apply_transform_preset(it, p)
                    n += 1
            L.item_index = len(L.items) - 1
        core.update_layer(obj, context.scene)
        self.report({'INFO'}, "%d oggetti aggiunti" % n)
        return {'FINISHED'}


class OS_OT_item_remove(_LayerOp, Operator):
    bl_idname = "oscatter.item_remove"
    bl_label = "Rimuovi oggetto"
    bl_description = "Rimuove l'oggetto attivo dalla lista"

    def execute(self, context):
        obj = _layer(context)
        L = obj.os_layer
        if 0 <= L.item_index < len(L.items):
            with core.suspended():
                L.items.remove(L.item_index)
                L.item_index = max(0, L.item_index - 1)
        core.update_layer(obj, context.scene)
        return {'FINISHED'}


class OS_OT_item_copy_to_all(_LayerOp, Operator):
    bl_idname = "oscatter.item_copy_to_all"
    bl_label = "Copia a tutti"
    bl_description = "Copia scala, orientamento e randomizzazione dell'oggetto attivo su tutti gli altri"

    def execute(self, context):
        obj = _layer(context)
        L = obj.os_layer
        if not (0 <= L.item_index < len(L.items)):
            return {'CANCELLED'}
        src = L.items[L.item_index]
        keys = ("scale_min", "scale_max", "scale_jitter", "align_normal", "rot_z", "tilt", "sink", "wind_response",
                "leaves_emit")
        with core.suspended():
            for it in L.items:
                for k in keys:
                    setattr(it, k, getattr(src, k))
        core.update_layer(obj, context.scene)
        return {'FINISHED'}


class OS_OT_transform_preset(_LayerOp, Operator):
    bl_idname = "oscatter.transform_preset"
    bl_label = "Preset trasformazione"
    bl_description = "Applica valori tipici di scala e orientamento"

    preset: EnumProperty(items=[(k, v[0], v[1], v[2], i) for i, (k, v) in enumerate(presets.TRANSFORM_PRESETS.items())])
    scope: EnumProperty(items=[('ACTIVE', "Attivo", ""), ('ALL', "Tutti", "")], default='ACTIVE')

    @classmethod
    def description(cls, context, props):
        return presets.TRANSFORM_PRESETS[props.preset][1]

    def execute(self, context):
        obj = _layer(context)
        L = obj.os_layer
        targets = list(L.items) if self.scope == 'ALL' else (
            [L.items[L.item_index]] if 0 <= L.item_index < len(L.items) else [])
        for it in targets:
            presets.apply_transform_preset(it, self.preset)
        core.update_layer(obj, context.scene)
        return {'FINISHED'}


# ==========================================================================
# Distribuzione
# ==========================================================================

class OS_OT_density_preset(_LayerOp, Operator):
    bl_idname = "oscatter.density_preset"
    bl_label = "Riapplica pattern"
    bl_description = "Ripristina i valori del pattern selezionato (annulla le modifiche alle maschere)"

    def execute(self, context):
        obj = _layer(context)
        presets.apply_density_preset(obj, obj.os_layer.density_preset)
        return {'FINISHED'}


class OS_OT_randomize_seed(_LayerOp, Operator):
    bl_idname = "oscatter.randomize_seed"
    bl_label = "Nuova variante"
    bl_description = "Genera una nuova variante casuale della distribuzione"

    def execute(self, context):
        _layer(context).os_layer.seed = random.randint(0, 99999)
        return {'FINISHED'}


class OS_OT_paint_mask(_LayerOp, Operator):
    bl_idname = "oscatter.paint_mask"
    bl_label = "Dipingi maschera"
    bl_description = "Crea (se serve) un vertex group sulla superficie e passa in Weight Paint per dipingere dove distribuire"

    def execute(self, context):
        obj = _layer(context)
        L = obj.os_layer
        surfs = [s for s in core.surface_objects(L) if s.name in context.view_layer.objects]
        if not surfs:
            self.report({'ERROR'}, "Superficie non disponibile")
            return {'CANCELLED'}
        # con una collezione il gruppo serve su tutti gli oggetti: dove manca la
        # maschera varrebbe 0 e lo scatter sparirebbe da quell'oggetto
        name = L.attr_name.strip() or ("os_mask_" + obj.name)
        for s in surfs:
            if s.vertex_groups.get(name) is None:
                g = s.vertex_groups.new(name=name)
                g.add(range(len(s.data.vertices)), 1.0, 'REPLACE')
        act = context.active_object
        surf = act if act in surfs else surfs[0]
        surf.vertex_groups.active_index = surf.vertex_groups[name].index
        with core.suspended():
            L.attr_name = name
            L.attr_use = True
            L.show_attr = True
        core.update_layer(obj, context.scene)
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.selected_objects:
            o.select_set(False)
        surf.select_set(True)
        context.view_layer.objects.active = surf
        bpy.ops.object.mode_set(mode='WEIGHT_PAINT')
        if len(surf.data.vertices) < 2000:
            self.report({'WARNING'}, "Superficie con pochi vertici: la maschera dipinta sara' poco dettagliata")
        return {'FINISHED'}


class OS_OT_toggle_preview(_LayerOp, Operator):
    bl_idname = "oscatter.toggle_preview"
    bl_label = "Anteprima densita'"
    bl_description = "Mostra/nasconde la mappa di densita' sulla superficie (passa in Material Preview)"

    def execute(self, context):
        L = _layer(context).os_layer
        if L.frozen and not L.preview_density:
            self.report({'WARNING'}, "Sblocca la distribuzione per vedere l'anteprima densita'")
            return {'CANCELLED'}
        L.preview_density = not L.preview_density
        sd = context.space_data
        if L.preview_density and sd is not None and sd.type == 'VIEW_3D' and sd.shading.type in {'SOLID', 'WIREFRAME'}:
            sd.shading.type = 'MATERIAL'
        return {'FINISHED'}


# ==========================================================================
# LOD
# ==========================================================================

def _generate(context, obj, items, op=None):
    L = obj.os_layer
    wm = context.window_manager
    wm.progress_begin(0, max(len(items), 1))
    done = []
    try:
        with core.suspended():
            for i, it in enumerate(items):
                if it.obj is None:
                    continue
                try:
                    done.append(lods.generate_item(context, L, it))
                except Exception as e:
                    if op:
                        op.report({'WARNING'}, "%s: %s" % (it.obj.name, e))
                wm.progress_update(i + 1)
    finally:
        wm.progress_end()
    core.update_layer(obj, context.scene)
    return done


class OS_OT_generate_lods(_LayerOp, Operator):
    bl_idname = "oscatter.generate_lods"
    bl_label = "Genera LOD + placeholder"
    bl_description = "Crea i livelli di dettaglio decimati e i placeholder low-poly per gli oggetti"

    scope: EnumProperty(items=[('ALL', "Tutti", ""), ('ACTIVE', "Attivo", "")], default='ALL')

    def execute(self, context):
        obj = _layer(context)
        L = obj.os_layer
        if self.scope == 'ACTIVE':
            items = [L.items[L.item_index]] if 0 <= L.item_index < len(L.items) else []
        else:
            items = list(L.items)
        res = _generate(context, obj, items, self)
        for r in res:
            print("[Organic Scatter]", r)
        self.report({'INFO'}, "LOD generati per %d oggetti" % len(res))
        return {'FINISHED'}


class OS_OT_generate_billboards(_LayerOp, Operator):
    bl_idname = "oscatter.generate_billboards"
    bl_label = "Genera billboard"
    bl_description = ("Renderizza con Cycles le viste di ogni oggetto (albedo, normale tangente, normale globale, "
                      "traslucenza) e crea un billboard usato come ultimo LOD")

    scope: EnumProperty(items=[('ALL', "Tutti", ""), ('ACTIVE', "Attivo", "")], default='ALL')

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=340)

    def draw(self, context):
        L = _layer(context).os_layer
        n = len([i for i in L.items if i.enabled and i.obj]) if self.scope == 'ALL' else 1
        col = self.layout.column(align=True)
        col.label(text="%d oggetti x %d viste x 2 render Cycles" % (n, L.bb_views), icon='RENDER_STILL')
        col.label(text="%d px, %d campioni. Puo' richiedere qualche minuto." % (L.bb_resolution, L.bb_samples))
        col.label(text="Blender resta bloccato durante il render.", icon='INFO')

    def execute(self, context):
        from . import billboards
        obj = _layer(context)
        L = obj.os_layer
        if self.scope == 'ACTIVE':
            items = [L.items[L.item_index]] if 0 <= L.item_index < len(L.items) else []
        else:
            items = [it for it in L.items if it.enabled]
        items = [it for it in items if it.obj is not None]
        wm = context.window_manager
        wm.progress_begin(0, max(len(items), 1))
        done = 0
        try:
            with core.suspended():
                for i, it in enumerate(items):
                    try:
                        bb = billboards.bake(context, it.obj, res=L.bb_resolution, views=L.bb_views,
                                             samples=L.bb_samples, translucency=L.bb_translucency)
                        it.billboard = bb
                        done += 1
                    except Exception as e:
                        self.report({'WARNING'}, "%s: %s" % (it.obj.name, e))
                    wm.progress_update(i + 1)
        finally:
            wm.progress_end()
        core.update_layer(obj, context.scene)
        self.report({'INFO'}, "Billboard generati: %d/%d" % (done, len(items)))
        return {'FINISHED'}


class OS_OT_clear_billboards(_LayerOp, Operator):
    bl_idname = "oscatter.clear_billboards"
    bl_label = "Rimuovi billboard"
    bl_description = "Scollega e cancella i billboard generati (immagini e materiali inclusi, se non usati altrove)"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        from . import billboards
        obj = _layer(context)
        with core.suspended():
            for it in obj.os_layer.items:
                billboards.clear_item(it)
        core.update_layer(obj, context.scene)
        return {'FINISHED'}


class OS_OT_clear_lods(_LayerOp, Operator):
    bl_idname = "oscatter.clear_lods"
    bl_label = "Rimuovi LOD"
    bl_description = "Scollega e cancella i LOD e placeholder generati (non quelli assegnati a mano)"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        obj = _layer(context)
        with core.suspended():
            for it in obj.os_layer.items:
                lods.clear_item(it)
        core.update_layer(obj, context.scene)
        return {'FINISHED'}


# ==========================================================================
# Viewport / performance
# ==========================================================================

class OS_OT_display_all(Operator):
    bl_idname = "oscatter.display_all"
    bl_label = "Modalita' per tutti"
    bl_description = "Imposta la stessa modalita' viewport su tutti i layer della scena"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(items=DISPLAY_MODES)

    @classmethod
    def description(cls, context, props):
        for m in DISPLAY_MODES:
            if m[0] == props.mode:
                return "Tutti i layer: " + m[2]
        return cls.bl_description

    def execute(self, context):
        for o in core.scene_layers(context.scene):
            o.os_layer.display_mode = self.mode
        return {'FINISHED'}


class OS_OT_freeze(_LayerOp, Operator):
    bl_idname = "oscatter.freeze"
    bl_label = "Congela distribuzione"
    bl_description = ("Salva i punti calcolati: muovere la camera o cambiare LOD non ricalcola piu' la "
                      "distribuzione (molto piu' reattivo). Scongela per modificarla")

    layer: StringProperty(options={'HIDDEN', 'SKIP_SAVE'},
                          description="Oggetto layer su cui agire (vuoto = layer attivo)")

    @classmethod
    def poll(cls, context):
        return len(context.scene.os_settings.layer_refs) > 0

    @classmethod
    def description(cls, context, properties):
        obj = bpy.data.objects.get(properties.layer) if properties.layer else _layer(context)
        if core.is_layer(obj) and obj.os_layer.frozen:
            return "Distribuzione congelata: clic per sbloccarla e poterla modificare"
        return cls.bl_description

    def execute(self, context):
        obj = bpy.data.objects.get(self.layer) if self.layer else _layer(context)
        if not core.is_layer(obj):
            return {'CANCELLED'}
        if obj.os_layer.frozen:
            core.unfreeze(context, obj)
            self.report({'INFO'}, "Distribuzione sbloccata")
        else:
            L = obj.os_layer
            if L.preview_density:
                self.report({'WARNING'}, "Disattiva l'anteprima densita' prima di congelare")
                return {'CANCELLED'}
            missing = [s.name for s in core.surface_objects(L) if not getattr(s, "add_rest_position_attribute", False)]
            n = core.freeze(context, obj)
            msg = "Congelati %d punti" % (n or 0)
            if L.follow_surface:
                if L.anchored:
                    msg += ", agganciati alla superficie"
                    if missing:
                        msg += " (attivata 'Rest Position' su %s)" % ", ".join(missing[:3] + (["..."] if len(missing) > 3 else []))
                else:
                    msg += " (aggancio non disponibile per questa superficie)"
            self.report({'INFO'}, msg)
        return {'FINISHED'}


class OS_OT_sample_leaf_colors(_LayerOp, Operator):
    bl_idname = "oscatter.sample_leaf_colors"
    bl_label = "Campiona colori"
    bl_description = ("Ricava i colori delle foglie in volo dalle texture dei materiali foglia degli oggetti "
                      "(materiali con 'leaf/foglia' nel nome o con trasparenza)")

    def execute(self, context):
        obj = _layer(context)
        n = core.sample_leaf_colors(obj)
        if n == 0:
            self.report({'WARNING'}, "Nessun materiale foglia con colori leggibili: palette invariata")
            return {'CANCELLED'}
        core.on_prop_update(obj, context)
        self.report({'INFO'}, "%d colori campionati" % n)
        return {'FINISHED'}


classes = (
    OS_OT_sample_leaf_colors,
    OS_OT_layer_add, OS_OT_layer_remove, OS_OT_layer_duplicate, OS_OT_refresh, OS_OT_select,
    OS_OT_items_sync, OS_OT_item_add_selected, OS_OT_item_remove, OS_OT_item_copy_to_all,
    OS_OT_transform_preset, OS_OT_density_preset, OS_OT_randomize_seed, OS_OT_paint_mask,
    OS_OT_toggle_preview, OS_OT_generate_lods, OS_OT_clear_lods, OS_OT_display_all, OS_OT_freeze,
    OS_OT_generate_billboards, OS_OT_clear_billboards, OS_OT_surface_from_selected,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
