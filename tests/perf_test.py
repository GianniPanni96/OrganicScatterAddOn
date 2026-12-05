"""blender -b --factory-startup --python tests/perf_test.py
Misura i tempi di valutazione per varie densita' e modalita' viewport."""
import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smoke_test  # noqa: E402
import organic_scatter  # noqa: E402
from organic_scatter import core  # noqa: E402

organic_scatter.register()
sc, terrain, assets, cam = smoke_test.build_scene()
obj = core.create_layer(bpy.context, terrain, assets)
L = obj.os_layer
L.density_preset = 'CLUMPED_FOREST'
bpy.ops.oscatter.generate_lods(scope='ALL')


def timed(label):
    dg = bpy.context.evaluated_depsgraph_get()
    obj.update_tag()
    t = time.perf_counter()
    dg.update()
    print("%-34s %7.1f ms" % (label, (time.perf_counter() - t) * 1000))


def animated_terrain_bench():
    """Terreno con displacement animato: dal vivo vs congelato + aggancio."""
    tex = bpy.data.textures.new("clouds", 'CLOUDS')
    disp = terrain.modifiers.new("Disp", 'DISPLACE')
    disp.texture, disp.direction, disp.mid_level = tex, 'Z', 0.0
    disp.strength = 0.0
    disp.keyframe_insert("strength", frame=1)
    disp.strength = 6.0
    disp.keyframe_insert("strength", frame=40)
    L.display_mode = 'HYBRID'
    for dens in (10, 40):
        L.density = dens
        for frozen in (False, True):
            if frozen:
                bpy.context.scene.frame_set(1)
                core.freeze(bpy.context, obj)
            t = time.perf_counter()
            for f in range(2, 22):
                bpy.context.scene.frame_set(f)
            ms = (time.perf_counter() - t) * 1000 / 20
            print("%-34s %7.1f ms" % ("animato %2d/m2 %s" % (dens, "congelato+aggancio" if frozen else "dal vivo"), ms))
            if frozen:
                core.unfreeze(bpy.context, obj)
    terrain.modifiers.remove(disp)


for dens in (1, 10, 50):
    L.density = dens
    L.min_distance = 0.05
    for mode in ('POINTS', 'PROXY', 'HYBRID', 'LOD'):
        L.display_mode = mode
        timed("dens %3d/m2  %-7s" % (dens, mode))
    n = core.freeze(bpy.context, obj)
    L.display_mode = 'HYBRID'
    timed("dens %3d/m2  HYBRID congelato (%d pt)" % (dens, n))
    core.unfreeze(bpy.context, obj)
animated_terrain_bench()
