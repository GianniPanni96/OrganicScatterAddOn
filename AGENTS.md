# AGENTS.md — Regole del progetto Organic Scatter

Organic Scatter è un add-on Blender (extension) che distribuisce collezioni di
oggetti su una superficie con pattern naturali, LOD camera-dipendenti,
placeholder e billboard. Testato su Blender 5.0/5.3, minimo 4.2.

## Regole

1. **Packet a ogni session (regola principale)**
   - Dopo qualsiasi modifica al codice, rebuild del pacchetto in `dist/` come
     `organic_scatter-<version>.zip`.
   - La versione deve essere **coerente** fra:
     - `version` in `blender_manifest.toml`
     - `bl_info["version"]` in `__init__.py`
     - nome del file zip in `dist/`
   - Criterio semver: **major** per release con cambi di struttura/API del
     pannello, **minor** per nuove funzionalità (es. visualizzazione frustum
     LOD), **patch** per bug fix o piccoli ajustamenti.
   - Build ufficiale (Blender disponibile):
     `blender -c extension build --source-dir . --output-dir dist`
   - Build manuale (Blender non disponibile): zip flat con
     `blender_manifest.toml` alla radice e tutti i moduli `.py` al root,
     rispettando `paths_exclude_pattern` del manifest (`__pycache__/`,
     `/tests/`, `/dist/`, `/.git/`, `README.md`, `AGENTS.md`, `*.zip`). Verificare la
     struttura confrontando il zip precedente con `zipfile.infolist()`.

2. **Coerenza con l'esistente prima di scrivere**
   - Non creare nuovi moduli se la functionality può vivere in uno già
     presente (`core.py`, `handlers.py`, `lods.py`, `nodes_builder.py`,
     `props.py`, `ui.py`, `operators.py`, `presets.py`, `billboards.py`,
     `frustum.py`).
   - Gli aggiornamenti delle proprietà passano sempre per `core.on_prop_update`
     (o wrapper dedicati, es. `_lod_zone_update` in `props.py`).

3. **Compatibilità Blender 4.2+**
   - Usare i helper socket robusti di `nodes_builder.py` (`sin`, `sout`,
     `_find`) per socket rinominati o duplicati tra versioni.
   - Fallback per API incerte (es. shader GPU: `SMOOTH_COLOR` →
     `3D_SMOOTH_COLOR`, il nome pre-4.0) sempre con `try/except`. Nel modulo
     `gpu` le primitive sono `'TRIS'`/`'LINES'` e `shader.bind()` non ha argomenti.
   - Handler registrati con `@persistent` e rimovibili in `unregister()`.

4. **Verifica senza Blender**
   - Blender non è sempre installato: controllare la sintassi con
     `py -3 -m py_compile <moduli>` e, quando possibile, testare la logica
     pura (es. `_bands`) con mock e `exec` del modulo dopo aver stripato gli
     import `bpy`/`gpu`.
   - Con Blender disponibile, run dei test:
     `blender -b --factory-startup --python tests/smoke_test.py`
     (e `follow_test.py`, `perf_test.py`, `billboard_test.py`,
     `culling_frustum_test.py`, `lod_foliage_test.py`, `surface_test.py`, `billboard_orient_test.py`, `occlusion_test.py`, `wind_test.py`, `flutter_test.py`, `leaves_test.py` per le aree specifiche; `frustum_screenshot.py`
     in GUI per verificare il disegno in viewport).

5. **Documentazione**
   - Ogni feature nuova o modificata va documentata nel `README.md` nella
     sezione corrispondente (in italiano).
   - String UI, descrizioni property e label: in italiano, tono conciso.

6. **Stile codice**
   - Header `# SPDX-License-Identifier: GPL-3.0-or-later` su ogni modulo.
   - Nessun commento superfluo; commentare solo logica non ovvia (es. trick
     dei driver, ancoraggio `rest_position`).
   - `update=_upd` per le property; `use_property_split/decorate` dove già
     usato nel pannello.

7. **Git**
   - Commit solo su richiesta. Commit piccoli e focalizzati; non committare
     `dist/` se il repo non lo contiene già (verificare con `git status`
     prima).
