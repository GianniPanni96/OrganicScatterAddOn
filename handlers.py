# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.app.handlers import persistent

from . import core

_obj_count = {}
_scene_cam = {}


@persistent
def on_load(_dummy=None):
    _obj_count.clear()
    _scene_cam.clear()
    migrated = False
    for sc in bpy.data.scenes:
        try:
            migrated |= core.migrate_scatter_pointer(sc)
            core.sync_refs(sc)
            for o in core.scene_layers(sc):
                core.update_layer(o, sc)
        except Exception as e:  # mai bloccare il caricamento di un file
            print("[Organic Scatter] load:", e)
    if migrated:
        core.rebuild_relations()


@persistent
def on_depsgraph(scene, depsgraph=None):
    n = len(scene.objects)
    if _obj_count.get(scene.name) != n:
        _obj_count[scene.name] = n
        try:
            _, new = core.sync_refs(scene)
            for o in new:  # es. Shift+D: il duplicato riceve alberi propri
                core.update_layer(o, scene)
        except Exception as e:
            print("[Organic Scatter] sync:", e)
    on_frame(scene)


@persistent
def on_frame(scene, depsgraph=None):
    """Segue i cambi di camera della scena (marker, Ctrl+Num0) per i layer senza camera fissa."""
    cam = scene.camera
    if _scene_cam.get(scene.name) == (cam.name if cam else None):
        return
    _scene_cam[scene.name] = cam.name if cam else None
    for o in core.scene_layers(scene):
        if o.os_layer.camera is None:
            try:
                core.update_layer(o, scene)
            except Exception as e:
                print("[Organic Scatter] frame:", e)


def register():
    bpy.app.handlers.load_post.append(on_load)
    bpy.app.handlers.depsgraph_update_post.append(on_depsgraph)
    bpy.app.handlers.frame_change_pre.append(on_frame)
    bpy.app.handlers.frame_change_post.append(on_frame)


def unregister():
    for lst, fn in ((bpy.app.handlers.load_post, on_load),
                    (bpy.app.handlers.depsgraph_update_post, on_depsgraph),
                    (bpy.app.handlers.frame_change_pre, on_frame),
                    (bpy.app.handlers.frame_change_post, on_frame)):
        while fn in lst:
            lst.remove(fn)
