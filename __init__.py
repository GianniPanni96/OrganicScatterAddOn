# SPDX-License-Identifier: GPL-3.0-or-later
"""Organic Scatter - distribuzione naturale di oggetti con LOD camera-dipendenti."""

bl_info = {
    "name": "Organic Scatter",
    "description": "Scatter con pattern naturali, LOD per distanza dalla camera e placeholder per una viewport reattiva",
    "author": "Organic Scatter",
    "version": (2, 0, 0),
    "blender": (4, 2, 0),
    "location": "Vista 3D > Sidebar (N) > Scatter",
    "category": "Object",
}

from . import frustum, handlers, operators, presets, props, ui  # noqa: E402

_modules = (presets, props, operators, ui, handlers, frustum)


def register():
    for m in _modules:
        m.register()


def unregister():
    for m in reversed(_modules):
        m.unregister()
