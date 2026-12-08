"""blender --factory-startup --python tests/frustum_screenshot.py -- <out_dir>

Screenshot delle zone LOD in viewport: vista esterna e vista dalla camera.
"""
import math
import os
import sys
import traceback

import bpy
from mathutils import Euler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else HERE

import smoke_test  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core, frustum  # noqa: E402

STATE = {"step": 0, "obj": None}


def view3d():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == 'VIEW_3D')
    return win, area


def setup():
    organic_scatter.register()
    sc, terrain, assets, cam = smoke_test.build_scene(reset=False)
    obj = core.create_layer(bpy.context, terrain, assets)
    L = obj.os_layer
    L.density = 0.3
    L.display_mode = 'PROXY'
    L.lod_count = 3
    L.lod_dist2, L.lod_dist3 = 40.0, 70.0
    L.lod_dist1 = 20.0  # passa dall'update: avvia la visualizzazione
    STATE["obj"] = obj
    win, area = view3d()
    sp = area.spaces[0]
    sp.shading.type = 'SOLID'
    sp.overlay.show_overlays = True
    r3d = sp.region_3d
    r3d.view_perspective = 'PERSP'
    r3d.view_location = (-5, -5, 0)
    r3d.view_distance = 170
    r3d.view_rotation = Euler((math.radians(58), 0, math.radians(-110))).to_quaternion()
    with bpy.context.temp_override(window=win, area=area):
        bpy.ops.screen.screen_full_area()


def shot(name):
    win, area = view3d()
    frustum.note_change(STATE["obj"])
    path = os.path.join(OUT, name)
    with bpy.context.temp_override(window=win, area=area):
        bpy.ops.screen.screenshot_area(filepath=path)
    print("SCREENSHOT", path, "errore draw:", frustum.last_error)


def tick():
    try:
        s = STATE["step"]
        STATE["step"] += 1
        if s == 0:
            setup()
            return 1.5
        if s == 1:
            shot("frustum_esterno.png")
            win, area = view3d()
            area.spaces[0].region_3d.view_perspective = 'CAMERA'
            frustum.note_change(STATE["obj"])
            return 1.0
        if s == 2:
            shot("frustum_camera.png")
            return 3.0
        if s == 3:
            # dopo SHOW+FADE deve essere sparito
            win, area = view3d()
            area.spaces[0].region_3d.view_perspective = 'PERSP'
            return 4.5
        if s == 4:
            win, area = view3d()
            path = os.path.join(OUT, "frustum_svanito.png")
            with bpy.context.temp_override(window=win, area=area):
                bpy.ops.screen.screenshot_area(filepath=path)
            print("SCREENSHOT", path, "timer attivo:", bpy.app.timers.is_registered(frustum._tick))
        bpy.ops.wm.quit_blender()
        return None
    except Exception:
        traceback.print_exc()
        bpy.ops.wm.quit_blender()
        return None


bpy.app.timers.register(tick, first_interval=1.5)
