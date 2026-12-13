"""blender --factory-startup --python tests/ui_screenshot.py -- <out_dir>

Apre Blender con una scena di prova e salva screenshot della sidebar Scatter
(verifica che tutti i pannelli si disegnino senza errori).
"""
import os
import sys
import traceback

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else HERE

import smoke_test  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core  # noqa: E402

STATE = {"step": 0}


def view3d():
    win = bpy.context.window_manager.windows[0]
    for area in win.screen.areas:
        if area.type == 'VIEW_3D':
            region = next(r for r in area.regions if r.type == 'UI')
            return win, area, region
    return win, None, None


def setup():
    # il tab attivo della sidebar non e' impostabile da script: per lo
    # screenshot mettiamo i pannelli nel tab "Tool" (attivo di default)
    from organic_scatter import ui
    ui._Base.bl_category = "Tool"
    organic_scatter.register()
    for name in ("VIEW3D_PT_active_tool", "VIEW3D_PT_active_tool_duplicate", "VIEW3D_PT_tools_object_options",
                 "VIEW3D_PT_workspace", "VIEW3D_PT_tools_meshedit_options"):
        cls = getattr(bpy.types, name, None)
        if cls is not None:
            try:
                bpy.utils.unregister_class(cls)
            except Exception:
                pass
    sc, terrain, assets, cam = smoke_test.build_scene(reset=False)
    ctx = bpy.context
    obj = core.create_layer(ctx, terrain, assets)
    L = obj.os_layer
    L.density_preset = 'CLUMPED_FOREST'
    L.density = 0.6
    with ctx.temp_override(scene=sc):
        bpy.ops.oscatter.generate_lods(scope='ALL')
    L.noise_use = True
    obj.os_layer.bb_resolution = 64
    obj.os_layer.bb_views = 2
    obj.os_layer.bb_samples = 4
    with ctx.temp_override(scene=sc):
        bpy.ops.oscatter.generate_billboards("EXEC_DEFAULT", scope="ALL")
    core.freeze(ctx, obj)
    win, area, region = view3d()
    sp = area.spaces[0]
    sp.show_region_ui = True
    sp.shading.type = 'SOLID'
    try:
        region.active_panel_category = "Scatter"
    except Exception as e:
        print("category:", e)
    with ctx.temp_override(window=win, area=area, region=next(r for r in area.regions if r.type == 'WINDOW')):
        bpy.ops.view3d.view_camera()
        bpy.ops.screen.screen_full_area()


def tick():
    try:
        s = STATE["step"]
        STATE["step"] += 1
        if s == 0:
            setup()
            return 2.0
        win, area, region = view3d()
        # una schermata per scheda, con tutti i pannelli aperti
        from organic_scatter.props import UI_TABS
        tabs = [t[0] for t in UI_TABS]
        if 1 <= s <= 2 * len(tabs):
            k, phase = divmod(s - 1, 2)
            S = bpy.context.scene.os_settings
            if phase == 0:
                S.ui_tab = tabs[k]
                with bpy.context.temp_override(window=win, area=area, region=region):
                    bpy.ops.view2d.scroll_up(page=True)
                    for _ in range(4):
                        bpy.ops.view2d.scroll_up(page=True)
                region.tag_redraw()
                return 0.6
            path = os.path.join(OUT, "ui_%d_%s.png" % (k + 1, tabs[k].lower()))
            with bpy.context.temp_override(window=win, area=area):
                bpy.ops.screen.screenshot_area(filepath=path)
            print("SCREENSHOT", path)
            return 0.3
        bpy.ops.wm.quit_blender()
        return None
    except Exception:
        traceback.print_exc()
        bpy.ops.wm.quit_blender()
        return None


bpy.app.timers.register(tick, first_interval=1.5)
