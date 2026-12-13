# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       FloatVectorProperty, IntProperty, PointerProperty, StringProperty)
from bpy.types import PropertyGroup
from math import radians

SOURCE_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}


def _upd(self, context):
    from . import core
    core.on_prop_update(self.id_data, context)


def _lod_zone_update(self, context):
    """Distanze LOD: oltre all'update, mostra le zone nel frustum della camera."""
    from . import frustum
    frustum.note_change(self.id_data)
    _upd(self, context)


def _poll_surface(self, obj):
    return obj.type == 'MESH' and not obj.os_layer.is_scatter


def _poll_surface_coll(self, coll):
    """Niente collezioni con layer di scatter dentro (dipendenza circolare) o la libreria LOD."""
    if coll.name.startswith(("OS LOD Library", "OS Flutter Library")):
        return False
    return not any(o.os_layer.is_scatter or o.get("os_generated") or o.get("os_flut_layer")
                   for o in coll.all_objects)


SURFACE_MODES = [
    ('OBJECT', "Oggetto", "Distribuisci su un singolo oggetto mesh", 'OBJECT_DATA', 0),
    ('COLLECTION', "Collezione", "Distribuisci su tutti gli oggetti mesh di una collezione, come un'unica superficie",
     'OUTLINER_COLLECTION', 1),
]


def _poll_source(self, obj):
    return obj.type in SOURCE_TYPES and not obj.os_layer.is_scatter


def _poll_camera(self, obj):
    return obj.type == 'CAMERA'


def _poll_not_scatter(self, obj):
    return not obj.os_layer.is_scatter


def _bb_translucency_update(layer):
    from . import billboards
    for it in layer.items:
        if it.billboard is not None:
            billboards.set_translucency(it.billboard, layer.bb_translucency)


def _density_preset_items(self, context):
    from . import presets
    return presets.density_enum_items()


def _density_preset_update(self, context):
    from . import presets
    presets.apply_density_preset(self.id_data, self.density_preset)


def _new_preset_items(self, context):
    from . import presets
    return presets.density_enum_items()


DISPLAY_MODES = [
    ('POINTS', "Punti", "Viewport: solo punti. Massima reattivita', utile per regolare la distribuzione", 'OUTLINER_OB_POINTCLOUD', 0),
    ('PROXY', "Placeholder", "Viewport: tutti gli oggetti come placeholder a pochissimi poligoni", 'MESH_CUBE', 1),
    ('HYBRID', "Ibrido", "Viewport: LOD reali vicino alla camera, placeholder oltre il raggio ibrido", 'MOD_DECIM', 2),
    ('LOD', "LOD (render)", "Viewport identica al render: LOD in base alla distanza dalla camera", 'RESTRICT_RENDER_OFF', 3),
    ('LINES', "Linee vento", "Viewport: ogni oggetto e' una linea spezzata di 5 segmenti alta come l'oggetto, che si "
                             "piega col vento. Leggerissima: per regolare frequenza e intensita' del movimento",
     'FORCE_WIND', 4),
]


def _wind_preset_items(self, context):
    from . import presets
    return [(k, v[0], v[1], v[2], i) for i, (k, v) in enumerate(presets.WIND_PRESETS.items())]


def _wind_preset_update(self, context):
    from . import presets
    presets.apply_wind_preset(self.id_data, self.wind_preset)


def _leaves_use_update(self, context):
    """Alla prima attivazione campiona i colori dalle foglie degli oggetti."""
    from . import core
    if self.leaves_use and self.leaf_ncol == 0:
        with core.suspended():
            core.sample_leaf_colors(self.id_data)
    core.on_prop_update(self.id_data, context)


# ==========================================================================
# Oggetto da scatterare
# ==========================================================================

class OS_Item(PropertyGroup):
    obj: PointerProperty(name="Oggetto", type=bpy.types.Object, poll=_poll_source, update=_upd,
                         description="Oggetto sorgente da distribuire (LOD0)")
    enabled: BoolProperty(name="Attivo", default=True, update=_upd,
                          description="Includi questo oggetto nella distribuzione")
    from_collection: BoolProperty(default=False, options={'HIDDEN'})
    weight: FloatProperty(name="Frequenza", default=1.0, min=0.0, soft_max=10.0, update=_upd,
                          description="Peso relativo: quanto spesso compare questo oggetto rispetto agli altri")

    scale_min: FloatProperty(name="Min", default=0.8, min=0.001, soft_max=10.0, update=_upd,
                             description="Scala minima")
    scale_max: FloatProperty(name="Max", default=1.2, min=0.001, soft_max=10.0, update=_upd,
                             description="Scala massima")
    scale_jitter: FloatProperty(name="Variazione assi", default=0.05, min=0.0, max=0.9, subtype='FACTOR', update=_upd,
                                description="Variazione non uniforme della scala sui singoli assi (forme meno ripetitive)")

    align_normal: FloatProperty(name="Segui normale", default=0.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                description="0 = verticale (alberi, cresce verso l'alto)  1 = perpendicolare alla superficie (rocce, muschio)")
    rot_z: FloatProperty(name="Rotazione Z", default=radians(360), min=0.0, max=radians(360), subtype='ANGLE', update=_upd,
                         description="Ampiezza della rotazione casuale attorno all'asse verticale dell'oggetto")
    tilt: FloatProperty(name="Inclinazione", default=radians(4), min=0.0, max=radians(180), subtype='ANGLE', update=_upd,
                        description="Inclinazione casuale massima su X/Y (piante storte, sassi rovesciati)")
    sink: FloatProperty(name="Affondamento", default=0.0, soft_min=-2.0, soft_max=2.0, unit='LENGTH', update=_upd,
                        description="Spostamento lungo l'asse Z locale (in unita' dell'oggetto, scala inclusa). Negativo = interrato")

    lod1: PointerProperty(name="LOD1", type=bpy.types.Object, poll=_poll_source, update=_upd)
    lod2: PointerProperty(name="LOD2", type=bpy.types.Object, poll=_poll_source, update=_upd)
    lod3: PointerProperty(name="LOD3", type=bpy.types.Object, poll=_poll_source, update=_upd)
    proxy: PointerProperty(name="Placeholder", type=bpy.types.Object, poll=_poll_source, update=_upd,
                           description="Mesh a pochissimi poligoni usata in viewport. Vuoto = bounding box automatico")
    billboard: PointerProperty(name="Billboard", type=bpy.types.Object, poll=_poll_source, update=_upd,
                               description="Piano con le viste renderizzate (generato con 'Genera billboard')")
    use_billboard: BoolProperty(name="Usa billboard", default=True, update=_upd,
                                description="Usa il billboard di questo oggetto come ultimo LOD, oltre la distanza billboard")
    billboard_only: BoolProperty(name="Solo billboard", default=False, update=_upd,
                                 description="Usa il billboard a qualsiasi distanza (es. erba fatta con un piano texturizzato)")
    bb_up: FloatProperty(name="Asse billboard", default=0.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                         description="0 = verticale (Z del mondo)  1 = perpendicolare alla superficie. Attorno a "
                                     "quest'asse il billboard ruota per rivolgere sempre la faccia alla camera")
    wind_response: FloatProperty(name="Risposta al vento", default=1.0, min=0.0, soft_max=2.0, subtype='FACTOR',
                                 update=_upd,
                                 description="Quanto questo oggetto si muove col vento: 0 = fermo (rocce), "
                                             "1 = normale, oltre 1 = piu' flessibile (erba alta)")
    leaves_emit: BoolProperty(name="Albero: perde foglie", default=True, update=_upd,
                              description="Con 'Foglie in volo' attivo, la chioma di questo oggetto emette foglie "
                                          "(da un segmento verticale dentro la chioma). Spegnilo per rocce, "
                                          "cespugli e oggetti senza foglie")


# ==========================================================================
# Layer di scatter (vive sull'oggetto scatter)
# ==========================================================================

class OS_Layer(PropertyGroup):
    is_scatter: BoolProperty(default=False, options={'HIDDEN'})
    dirty: BoolProperty(default=False, options={'HIDDEN'})
    frozen: BoolProperty(default=False, options={'HIDDEN'})
    anchored: BoolProperty(default=False, options={'HIDDEN'})
    follow_surface: BoolProperty(
        name="Segui superficie animata", default=True, update=_upd,
        description="Con la distribuzione congelata, i punti restano agganciati alla superficie e ne seguono le "
                    "deformazioni animate (displacement, shape key, armature, onde...) senza ridistribuire")

    surface_mode: EnumProperty(name="Superficie", items=SURFACE_MODES, default='OBJECT', update=_upd)
    surface: PointerProperty(name="Superficie", type=bpy.types.Object, poll=_poll_surface, update=_upd,
                             description="Oggetto mesh su cui distribuire")
    surface_collection: PointerProperty(name="Collezione superficie", type=bpy.types.Collection,
                                        poll=_poll_surface_coll, update=_upd,
                                        description="Collezione di oggetti mesh che insieme formano la superficie "
                                                    "di scatter (densita' e maschere continue tra gli oggetti)")
    source_collection: PointerProperty(name="Collezione", type=bpy.types.Collection,
                                       description="Collezione con gli oggetti da distribuire (usa 'Sincronizza' dopo averla cambiata)")
    items: CollectionProperty(type=OS_Item)
    item_index: IntProperty(default=0)

    # ---------------- distribuzione
    density_preset: EnumProperty(name="Pattern", items=_density_preset_items, update=_density_preset_update,
                                 description="Mappa di densita' che simula una distribuzione naturale")
    method: EnumProperty(name="Metodo", update=_upd, default='POISSON', items=[
        ('POISSON', "Naturale", "Poisson disk: distanza minima garantita, nessuna sovrapposizione (consigliato)", 'STICKY_UVS_DISABLE', 0),
        ('RANDOM', "Casuale", "Puramente casuale: possibili sovrapposizioni, piu' veloce", 'STICKY_UVS_VERT', 1),
    ])
    density: FloatProperty(name="Densita'", default=1.0, min=0.0, soft_max=200.0, precision=3, update=_upd,
                           description="Numero massimo di oggetti per metro quadro (prima delle maschere)")
    min_distance: FloatProperty(name="Distanza minima", default=0.6, min=0.0, soft_max=20.0, unit='LENGTH', update=_upd,
                                description="Spazio minimo tra due oggetti (metodo Naturale)")
    seed: IntProperty(name="Seed", default=0, min=0, update=_upd, description="Variante casuale della distribuzione")
    use_limit: BoolProperty(name="Limite di sicurezza", default=True, update=_upd,
                            description="Riduce automaticamente la densita' se si superano le istanze massime")
    max_instances: IntProperty(name="Max istanze", default=300000, min=100, soft_max=5000000, update=_upd,
                               description="Numero massimo di punti generati (prima delle maschere)")
    scale_by_density: FloatProperty(name="Piu' piccoli ai margini", default=0.3, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                    description="Gli oggetti nelle zone a bassa densita' (bordi delle macchie) diventano piu' piccoli, come la vegetazione giovane ai margini")

    # ---- maschera rumore
    show_noise: BoolProperty(default=True)
    noise_use: BoolProperty(name="Macchie (rumore)", default=False, update=_upd)
    noise_strength: FloatProperty(name="Intensita'", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    noise_size: FloatProperty(name="Dimensione macchie", default=8.0, min=0.05, soft_max=200.0, unit='LENGTH', update=_upd,
                              description="Dimensione tipica delle macchie")
    noise_coverage: FloatProperty(name="Copertura", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                  description="Percentuale di superficie coperta dalle macchie")
    noise_softness: FloatProperty(name="Morbidezza bordi", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                  description="0 = bordi netti  1 = transizione graduale")
    noise_detail: FloatProperty(name="Dettaglio", default=3.0, min=0.0, max=10.0, update=_upd,
                                description="Frastagliatura dei bordi")
    noise_invert: BoolProperty(name="Inverti", default=False, update=_upd)

    # ---- maschera ammassi (voronoi)
    show_clump: BoolProperty(default=True)
    clump_use: BoolProperty(name="Ammassi", default=False, update=_upd)
    clump_strength: FloatProperty(name="Intensita'", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    clump_shape: EnumProperty(name="Forma", update=_upd, items=[
        ('BLOB', "Nuclei", "Gruppi compatti attorno a un centro (boschetti, colonie)", 'MESH_CIRCLE', 0),
        ('RING', "Anelli", "Distribuzione ad anello (cerchi delle streghe, crescita centrifuga)", 'MESH_TORUS', 1),
    ])
    clump_cell: FloatProperty(name="Distanza tra ammassi", default=20.0, min=0.1, soft_max=500.0, unit='LENGTH', update=_upd,
                              description="Distanza media tra i centri degli ammassi")
    clump_radius: FloatProperty(name="Raggio ammasso", default=7.0, min=0.05, soft_max=200.0, unit='LENGTH', update=_upd,
                                description="Raggio di un ammasso (o dell'anello)")
    clump_ring_width: FloatProperty(name="Spessore anello", default=1.5, min=0.05, soft_max=50.0, unit='LENGTH', update=_upd)
    clump_softness: FloatProperty(name="Morbidezza", default=0.6, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                  description="Diradamento graduale verso il bordo dell'ammasso")
    clump_fill: FloatProperty(name="Ammassi attivi", default=0.8, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                              description="Percentuale di celle che contengono un ammasso")
    clump_irregularity: FloatProperty(name="Irregolarita'", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                      description="Deforma i contorni degli ammassi per renderli organici")
    clump_invert: BoolProperty(name="Radure", default=False, update=_upd,
                               description="Inverti: gli ammassi diventano radure vuote")

    # ---- maschera pendenza
    show_slope: BoolProperty(default=True)
    slope_use: BoolProperty(name="Pendenza", default=False, update=_upd)
    slope_strength: FloatProperty(name="Intensita'", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    slope_min: FloatProperty(name="Min", default=0.0, min=0.0, max=radians(180), subtype='ANGLE', update=_upd,
                             description="Pendenza minima (0 = piano)")
    slope_max: FloatProperty(name="Max", default=radians(35), min=0.0, max=radians(180), subtype='ANGLE', update=_upd,
                             description="Pendenza massima (90 = parete verticale)")
    slope_falloff: FloatProperty(name="Sfumatura", default=radians(8), min=0.0, max=radians(60), subtype='ANGLE', update=_upd)

    # ---- maschera altitudine
    show_alt: BoolProperty(default=True)
    alt_use: BoolProperty(name="Altitudine", default=False, update=_upd)
    alt_strength: FloatProperty(name="Intensita'", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    alt_relative: BoolProperty(name="Relativa alla superficie", default=True, update=_upd,
                               description="Valori 0-1 riferiti al punto piu' basso e piu' alto della superficie")
    alt_min_rel: FloatProperty(name="Min", default=0.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    alt_max_rel: FloatProperty(name="Max", default=0.7, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    alt_falloff_rel: FloatProperty(name="Sfumatura", default=0.1, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    alt_min: FloatProperty(name="Min", default=0.0, unit='LENGTH', update=_upd)
    alt_max: FloatProperty(name="Max", default=50.0, unit='LENGTH', update=_upd)
    alt_falloff: FloatProperty(name="Sfumatura", default=5.0, min=0.0, unit='LENGTH', update=_upd)

    # ---- maschera dipinta (vertex group / attributo)
    show_attr: BoolProperty(default=True)
    attr_use: BoolProperty(name="Maschera dipinta", default=False, update=_upd)
    attr_strength: FloatProperty(name="Intensita'", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    attr_name: StringProperty(name="Gruppo/attributo", default="", update=_upd,
                              description="Vertex group o attributo float della superficie (0-1)")
    attr_invert: BoolProperty(name="Inverti", default=False, update=_upd)

    # ---- maschera prossimita'
    show_prox: BoolProperty(default=True)
    prox_use: BoolProperty(name="Prossimita'", default=False, update=_upd)
    prox_strength: FloatProperty(name="Intensita'", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd)
    prox_object: PointerProperty(name="Oggetto", type=bpy.types.Object, poll=_poll_not_scatter, update=_upd,
                                 description="Mesh o curva di riferimento (fiume, sentiero, edificio...)")
    prox_collection: PointerProperty(name="Collezione", type=bpy.types.Collection, update=_upd,
                                     description="In alternativa/aggiunta: tutti gli oggetti di una collezione")
    prox_mode: EnumProperty(name="Modalita'", update=_upd, items=[
        ('ATTRACT', "Attrai", "Piu' oggetti vicino al riferimento (vegetazione ripariale)", 'FORCE_FORCE', 0),
        ('REPEL', "Respingi", "Nessun oggetto vicino al riferimento (sentieri, edifici)", 'FORCE_CHARGE', 1),
    ])
    prox_distance: FloatProperty(name="Distanza", default=2.0, min=0.0, soft_max=100.0, unit='LENGTH', update=_upd)
    prox_falloff: FloatProperty(name="Sfumatura", default=6.0, min=0.0, soft_max=100.0, unit='LENGTH', update=_upd)

    # ---------------- anteprima densita'
    preview_density: BoolProperty(name="Anteprima densita'", default=False, update=_upd,
                                  description="Mostra la mappa di densita' colorata sulla superficie invece degli oggetti")
    preview_subdiv: IntProperty(name="Risoluzione anteprima", default=2, min=0, max=6, update=_upd,
                                description="Suddivisioni della superficie per l'anteprima (alto = piu' dettaglio, piu' lento)")

    # ---------------- LOD
    lod_count: IntProperty(name="Livelli LOD", default=2, min=0, max=3, update=_lod_zone_update,
                           description="Numero di livelli di dettaglio oltre all'originale")
    lod_method: EnumProperty(name="Algoritmo", default='COLLAPSE', items=[
        ('COLLAPSE', "Collapse", "Edge collapse (organico: piante, rocce)", 'MOD_DECIM', 0),
        ('PLANAR_COLLAPSE', "Planare + Collapse", "Dissolve le zone piatte poi collassa (hard surface, edifici)", 'MOD_TRIANGULATE', 1),
        ('UNSUBDIV', "Un-subdivide", "Inverte le suddivisioni (mesh a quad regolari)", 'MOD_SUBSURF', 2),
    ], description="Algoritmo di decimazione per generare i LOD")
    lod_foliage: BoolProperty(name="Fogliame e rametti: sfoltisci", default=True,
                              description="Le card con alpha (foglie, erba) e i tanti piccoli pezzi separati (rametti) "
                                          "non vengono decimati, che li distruggerebbe o non li ridurrebbe: se ne elimina "
                                          "una parte e le card restanti vengono ingrandite per conservare la chioma")
    lod_ratio1: FloatProperty(name="LOD1", default=40.0, min=0.1, max=100.0, subtype='PERCENTAGE', update=_upd,
                              description="Percentuale di poligoni mantenuti")
    lod_ratio2: FloatProperty(name="LOD2", default=12.0, min=0.1, max=100.0, subtype='PERCENTAGE', update=_upd)
    lod_ratio3: FloatProperty(name="LOD3", default=3.0, min=0.1, max=100.0, subtype='PERCENTAGE', update=_upd)
    lod_dist1: FloatProperty(name="Da", default=20.0, min=0.0, unit='LENGTH', update=_lod_zone_update,
                             description="Distanza dalla camera oltre la quale si usa questo LOD")
    lod_dist2: FloatProperty(name="Da", default=50.0, min=0.0, unit='LENGTH', update=_lod_zone_update)
    lod_dist3: FloatProperty(name="Da", default=120.0, min=0.0, unit='LENGTH', update=_lod_zone_update)
    lod_dither: FloatProperty(name="Transizione morbida", default=0.15, min=0.0, max=0.6, subtype='FACTOR', update=_upd,
                              description="Sfuma casualmente le soglie dei LOD per evitare linee di stacco visibili")
    proxy_type: EnumProperty(name="Placeholder", default='HULL', items=[
        ('HULL', "Involucro", "Inviluppo convesso semplificato: sagoma fedele con pochi poligoni", 'MESH_ICOSPHERE', 0),
        ('BOX', "Scatola", "Bounding box (12 triangoli)", 'MESH_CUBE', 1),
        ('CROSS', "Croce", "Due piani incrociati: ideale per erba e piante (4 triangoli)", 'MESH_PLANE', 2),
    ])
    proxy_faces: IntProperty(name="Facce max", default=32, min=8, max=500,
                             description="Numero massimo di facce dell'involucro")
    proxy_display: EnumProperty(name="Visualizzazione", default='SOLID', items=[
        ('SOLID', "Solido", "", 'SHADING_SOLID', 0),
        ('WIRE', "Wireframe", "", 'SHADING_WIRE', 1),
    ])

    # ---------------- billboard
    use_billboards: BoolProperty(name="Billboard come ultimo LOD", default=True, update=_upd,
                                 description="Oltre la distanza billboard, gli oggetti che hanno un billboard "
                                             "vengono sostituiti da un piano renderizzato rivolto alla camera")
    bb_distance: FloatProperty(name="Da", default=200.0, min=0.0, unit='LENGTH', update=_lod_zone_update,
                               description="Distanza dalla camera oltre la quale si usa il billboard")
    bb_views: IntProperty(name="Viste", default=8, min=1, max=32,
                          description="Angolazioni renderizzate attorno all'oggetto: ogni istanza mostra la vista "
                                      "corrispondente alla sua rotazione rispetto alla camera (1 = billboard classico)")
    bb_resolution: IntProperty(name="Risoluzione", default=512, min=64, max=4096,
                               description="Pixel sul lato maggiore di ciascuna vista")
    bb_samples: IntProperty(name="Campioni", default=48, min=1, max=4096,
                            description="Campioni Cycles per ogni render")
    bb_translucency: FloatProperty(name="Traslucenza", default=0.6, min=0.0, max=1.0, subtype='FACTOR',
                                   update=lambda self, ctx: _bb_translucency_update(self),
                                   description="Quanta luce attraversa il billboard (fogliame controluce)")

    # ---------------- camera
    camera: PointerProperty(name="Camera", type=bpy.types.Object, poll=_poll_camera, update=_upd,
                            description="Camera di riferimento per i LOD. Vuoto = camera attiva della scena")
    use_far_cull: BoolProperty(name="Elimina oltre distanza", default=False, update=_upd)
    far_distance: FloatProperty(name="Distanza max", default=400.0, min=0.0, unit='LENGTH', update=_upd)
    frustum_cull: BoolProperty(name="Frustum culling", default=False, update=_upd,
                               description="Elimina gli oggetti fuori dall'inquadratura (render)")
    frustum_viewport: BoolProperty(name="Anche in viewport", default=False, update=_upd)
    frustum_margin: FloatProperty(name="Margine inquadratura", default=0.1, min=0.0, max=2.0, subtype='FACTOR', update=_upd,
                                  description="Allarga il cono della camera (per oggetti grandi o motion blur)")
    frustum_pad: FloatProperty(name="Ingombro oggetti", default=3.0, min=0.0, unit='LENGTH', update=_upd,
                               description="Raggio tipico degli oggetti: evita di tagliare chiome che entrano in camera")
    near_keep: FloatProperty(name="Mantieni vicino", default=10.0, min=0.0, unit='LENGTH', update=_upd,
                             description="Gli oggetti entro questa distanza restano sempre (ombre e riflessi)")
    backface_cull: BoolProperty(name="Culling versanti nascosti", default=False, update=_upd,
                                description="Elimina gli oggetti appoggiati su superfici rivolte dalla parte opposta "
                                            "rispetto alla camera (retro di colline e dune), che la camera non vede")
    backface_tolerance: FloatProperty(name="Tolleranza", default=radians(15), min=0.0, max=radians(90),
                                      subtype='ANGLE', update=_upd,
                                      description="Quanto la superficie puo' essere girata oltre il profilo prima di "
                                                  "eliminare gli oggetti: aumentala per oggetti alti che sporgono "
                                                  "oltre il crinale")
    occlusion_cull: BoolProperty(name="Culling oggetti occlusi", default=False, update=_upd,
                                 description="Elimina gli oggetti nascosti alla camera da rilievi della superficie "
                                             "o da altri oggetti (test a raggi dalla base e dalla cima di ogni oggetto)")
    occlusion_margin: FloatProperty(name="Margine", default=0.5, min=0.0, soft_max=20.0, unit='LENGTH', update=_upd,
                                    description="Alza i punti di controllo di ogni oggetto: resta se la camera vede la "
                                                "base o la cima alzate di questo margine. Aumentalo per tenere oggetti "
                                                "appena dietro un crinale, chiome larghe o ombre")
    occlusion_surface: BoolProperty(name="Superficie come ostacolo", default=True, update=_upd,
                                    description="Rilievi e colline della superficie di scatter nascondono gli oggetti")
    occlusion_collection: PointerProperty(name="Ostacoli", type=bpy.types.Collection, poll=_poll_surface_coll,
                                          update=_upd,
                                          description="Collezione di oggetti (edifici, rocce, terreni) che nascondono "
                                                      "gli oggetti di scatter. Le istanze di scatter non fanno da ostacolo")
    occlusion_viewport: BoolProperty(name="Anche in viewport", default=False, update=_upd,
                                     description="Applica il culling anche in viewport (rispetto alla camera, non alla vista)")

    # ---------------- vento
    wind_use: BoolProperty(name="Vento", default=False, update=_upd,
                           description="Fa oscillare le istanze come mosse dal vento (rotazione attorno alla base, "
                                       "calcolo leggerissimo, anche in render)")
    wind_preset: EnumProperty(name="Preset vento", items=_wind_preset_items, update=_wind_preset_update,
                              description="Imposta tutti i parametri del vento")
    wind_direction: FloatProperty(name="Direzione", default=0.0, subtype='ANGLE', update=_upd,
                                  description="Verso cui soffia il vento (0 = +X, 90 = +Y)")
    wind_strength: FloatProperty(name="Intensita'", default=radians(8), min=0.0, max=radians(60), subtype='ANGLE',
                                 update=_upd, description="Inclinazione massima degli oggetti")
    wind_lean: FloatProperty(name="Piega costante", default=0.3, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                             description="Parte dell'inclinazione sempre presente nel verso del vento: 0 = oscillano "
                                         "avanti e indietro, 1 = restano piegati e vibrano poco")
    wind_frequency: FloatProperty(name="Frequenza", default=0.5, min=0.0, soft_max=5.0, precision=2, update=_upd,
                                  description="Oscillazioni al secondo")
    wind_wavelength: FloatProperty(name="Dimensione onde", default=14.0, min=0.1, soft_max=200.0, unit='LENGTH',
                                   update=_upd,
                                   description="Distanza tra due fronti d'onda che attraversano il campo: piccola = "
                                               "movimento frammentato, grande = tutto il campo si muove insieme")
    wind_gust: FloatProperty(name="Raffiche", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                             description="Variazione lenta dell'intensita': zone piu' calme e zone piu' battute che "
                                         "scorrono nel verso del vento")
    wind_turbulence: FloatProperty(name="Turbolenza", default=0.25, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                   description="Oscillazione laterale veloce e indipendente per ogni oggetto")
    wind_variation: FloatProperty(name="Variazione", default=0.3, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                  description="Sfasamento casuale tra oggetti vicini: 0 = si muovono all'unisono")

    # ---------------- vento: fremito della chioma
    flutter_use: BoolProperty(name="Fremito chioma", default=True, update=_upd,
                              description="Muove chioma e rami (deformazione condivisa delle mesh LOD, non delle "
                                          "istanze): costo indipendente dal numero di oggetti")
    flutter_amount: FloatProperty(name="Ampiezza", default=2.2, min=0.0, soft_max=10.0, max=30.0,
                                  subtype='PERCENTAGE', precision=1, update=_upd,
                                  description="Spostamento massimo in cima alla chioma, sul bordo, in percentuale "
                                              "dell'altezza dell'oggetto. Tronco e base restano fermi")
    flutter_frequency: FloatProperty(name="Frequenza", default=0.9, min=0.0, soft_max=4.0, precision=2,
                                     update=_upd, description="Oscillazioni al secondo del fremito")
    flutter_size: FloatProperty(name="Dimensione rami", default=2.2, min=0.05, soft_max=10.0, unit='LENGTH',
                                update=_upd,
                                description="Parti della chioma piu' vicine di questa distanza si muovono insieme: "
                                            "piccola = foglie, grande = rami interi")
    flutter_variants: IntProperty(name="Varianti", default=2, min=1, max=4, update=_upd,
                                  description="Copie della mesh con fase diversa, assegnate a caso: evitano che gli "
                                              "oggetti uguali si muovano all'unisono. Ogni variante aggiunge memoria "
                                              "e tempo di preparazione del render")
    flutter_render_only: BoolProperty(name="Solo in render", default=False, update=_upd,
                                      description="In viewport le mesh restano ferme (nessun costo)")
    flutter_uid: IntProperty(options={'HIDDEN'})

    # ---------------- vento: foglie in volo
    leaves_use: BoolProperty(name="Foglie in volo", default=False, update=_leaves_use_update,
                             description="Foglie che si staccano dalle chiome quando il vento le scuote, "
                                         "con la velocita' dei rami, e poi volano nel verso del vento. "
                                         "Movimento calcolato: ogni frame e' indipendente (su superfici "
                                         "animate serve la cache della simulazione, vedi manuale)")
    leaves_rate: FloatProperty(name="Quantita'", default=30.0, min=0.0, soft_max=500.0, update=_upd,
                               description="Foglie emesse al secondo su tutto il layer")
    leaves_lifetime: FloatProperty(name="Durata", default=8.0, min=0.1, soft_max=60.0, precision=1, update=_upd,
                                   description="Secondi di volo di ogni foglia (sparisce prima se tocca terra)")
    leaves_size: FloatProperty(name="Dimensione", default=0.08, min=0.001, soft_max=1.0, unit='LENGTH', update=_upd,
                               description="Lunghezza media di una foglia")
    leaves_chaos: FloatProperty(name="Caoticita'", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                                description="Deviazione dalla direzione del vento, ondeggiamento e rotazione delle "
                                            "foglie")
    leaves_drift: FloatProperty(name="Trascinamento", default=1.0, min=0.0, soft_max=3.0, subtype='FACTOR',
                                update=_upd,
                                description="Velocita' orizzontale rispetto a quella data dall'intensita' del vento")
    leaves_velocity: FloatVectorProperty(name="Caduta", size=3, subtype='VELOCITY', default=(0.0, 0.0, -0.9),
                                         soft_min=-5.0, soft_max=5.0, update=_upd,
                                         description="Velocita' costante (m/s) che si somma alla deriva del vento: "
                                                     "Z negativa = scende, X/Y = spinta orizzontale fissa")
    leaves_sync: FloatProperty(name="Distacco sulle frenate", default=0.8, min=0.0, max=1.0, subtype='FACTOR',
                               update=_upd,
                               description="0 = le foglie si staccano a ritmo costante. 1 = solo quando la chioma "
                                           "frena bruscamente (fine di un'oscillazione, calo di una raffica): "
                                           "emissione a picchi che scorrono sul campo con l'onda del vento. "
                                           "La quantita' media resta quella impostata")
    leaves_inertia: FloatProperty(name="Inerzia", default=0.8, min=0.05, soft_max=3.0, unit='TIME_ABSOLUTE',
                                  update=_upd,
                                  description="Secondi in cui una foglia perde la velocita' del ramo da cui si e' "
                                              "staccata e passa a deriva del vento + caduta. Piu' alto = le foglie "
                                              "vengono lanciate piu' lontano dalla chioma")
    leaves_spread: FloatProperty(name="Spessore emettitori", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                                 update=_upd,
                                 description="Gli emettitori sono segmenti verticali dentro la chioma: 0 = sull'asse "
                                             "del tronco, 1 = partenza fino al bordo della chioma")
    leaves_solo: BoolProperty(name="Solo foglie in viewport", default=False, update=_upd,
                              description="In viewport nasconde gli oggetti del layer e mostra solo le foglie "
                                          "(il render non cambia)")
    leaf_ncol: IntProperty(default=0, min=0, max=6, options={'HIDDEN'})
    leaf_col0: FloatVectorProperty(name="Colore 1", subtype='COLOR', size=3, min=0.0, max=1.0,
                                   default=(0.20, 0.32, 0.06), update=_upd)
    leaf_col1: FloatVectorProperty(name="Colore 2", subtype='COLOR', size=3, min=0.0, max=1.0,
                                   default=(0.45, 0.30, 0.04), update=_upd)
    leaf_col2: FloatVectorProperty(name="Colore 3", subtype='COLOR', size=3, min=0.0, max=1.0,
                                   default=(0.55, 0.12, 0.02), update=_upd)
    leaf_col3: FloatVectorProperty(name="Colore 4", subtype='COLOR', size=3, min=0.0, max=1.0,
                                   default=(0.30, 0.18, 0.05), update=_upd)
    leaf_col4: FloatVectorProperty(name="Colore 5", subtype='COLOR', size=3, min=0.0, max=1.0,
                                   default=(0.12, 0.20, 0.04), update=_upd)
    leaf_col5: FloatVectorProperty(name="Colore 6", subtype='COLOR', size=3, min=0.0, max=1.0,
                                   default=(0.60, 0.40, 0.08), update=_upd)

    # ---------------- viewport
    display_mode: EnumProperty(name="Viewport", items=DISPLAY_MODES, default='HYBRID', update=_upd)
    hybrid_range: FloatProperty(name="Raggio ibrido", default=25.0, min=0.0, unit='LENGTH', update=_upd,
                                description="Entro questa distanza dalla camera la viewport mostra i LOD reali")
    viewport_pct: FloatProperty(name="Visibili in viewport", default=100.0, min=0.0, max=100.0, subtype='PERCENTAGE', update=_upd,
                                description="Percentuale di oggetti mostrati in viewport (il render li usa tutti)")

    # ---------------- UI
    ui_item_tab: EnumProperty(items=[('TRANSFORM', "Trasformazioni", ""), ('LOD', "LOD", "")], default='TRANSFORM')


class OS_LayerRef(PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)


UI_TABS = [
    ('OBJECTS', "Oggetti", "Oggetti distribuiti: frequenza, scala, rotazione, risposta al vento, foglie", 'OUTLINER_COLLECTION', 0),
    ('DIST', "Distribuzione", "Superficie, densita', mappe di densita' e congelamento", 'OUTLINER_OB_POINTCLOUD', 1),
    ('LOD', "LOD", "Livelli di dettaglio, placeholder e billboard", 'MOD_DECIM', 2),
    ('CAMERA', "Camera e culling", "Camera, transizione tra LOD, oggetti esclusi dal render", 'CAMERA_DATA', 3),
    ('WIND', "Vento", "Vento, fremito della chioma e foglie in volo", 'FORCE_WIND', 4),
]


class OS_Settings(PropertyGroup):
    layer_refs: CollectionProperty(type=OS_LayerRef)
    layer_index: IntProperty(default=0)
    ui_tab: EnumProperty(name="Scheda", items=UI_TABS, default='OBJECTS', options=set())
    auto_update: BoolProperty(name="Aggiornamento live", default=True,
                              description="Aggiorna lo scatter a ogni modifica. Disattiva su scene pesanti e usa 'Aggiorna'")
    scatter_collection: PointerProperty(type=bpy.types.Collection, options={'HIDDEN'},
                                        description="Collezione dei layer di scatter di questa scena")
    # creazione guidata
    new_surface_mode: EnumProperty(name="Superficie", items=SURFACE_MODES, default='OBJECT')
    new_surface: PointerProperty(name="Superficie", type=bpy.types.Object, poll=_poll_surface,
                                 description="Oggetto su cui distribuire")
    new_surface_collection: PointerProperty(name="Collezione superficie", type=bpy.types.Collection,
                                            poll=_poll_surface_coll,
                                            description="Collezione di oggetti mesh su cui distribuire")
    new_collection: PointerProperty(name="Collezione", type=bpy.types.Collection,
                                    description="Collezione con gli oggetti da distribuire")
    new_preset: EnumProperty(name="Pattern", items=_new_preset_items)
    new_gen_lods: BoolProperty(name="Genera subito LOD e placeholder", default=True)
    new_hide_source: BoolProperty(name="Nascondi collezione sorgente", default=True,
                                  description="Esclude la collezione sorgente dal view layer (gli originali non si vedono nella scena)")
    new_density: FloatProperty(name="Densita'", default=1.0, min=0.0, soft_max=200.0, precision=3,
                               description="Oggetti per metro quadro")


classes = (OS_Item, OS_Layer, OS_LayerRef, OS_Settings)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.os_layer = PointerProperty(type=OS_Layer)
    bpy.types.Scene.os_settings = PointerProperty(type=OS_Settings)


def unregister():
    del bpy.types.Scene.os_settings
    del bpy.types.Object.os_layer
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
