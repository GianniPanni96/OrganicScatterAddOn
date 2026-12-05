# Organic Scatter

Add-on per Blender che distribuisce collezioni di oggetti su una superficie con
**pattern naturali**, genera **LOD per decimazione**, sceglie il LOD in base alla
**distanza dalla camera** e usa **placeholder low-poly** per mantenere reattiva la
viewport.

Tutto gira su Geometry Nodes generati dal plugin: istanze reali (non oggetti
duplicati), nessun dato realizzato, render veloce.

## Installazione

1. `Edit > Preferences > Get Extensions > ⌄ > Install from Disk…`
2. Scegli `dist/organic_scatter-1.0.0.zip`
3. Vista 3D → sidebar (`N`) → tab **Scatter**

Testato su Blender 5.0 e 5.3 (minimo dichiarato: 4.2).

## Flusso di lavoro

1. Seleziona il terreno e premi **Nuovo scatter**: scegli la collezione, il pattern
   (galleria con anteprime) e la densità. Opzionalmente genera subito LOD e
   placeholder e nasconde la collezione sorgente.
2. **Oggetti**: frequenza relativa, scala min/max, variazione per asse, aderenza
   alla normale, rotazione Z, inclinazione, affondamento per ogni oggetto.
   Gli oggetti vengono riconosciuti dal nome (rock, tree, grass, bush, leaf…, anche
   in italiano) e ricevono un preset di trasformazione adatto.
3. **Distribuzione**: pattern, metodo (Poisson naturale / casuale), densità,
   distanza minima, seed, limite di sicurezza sulle istanze, *anteprima densità*
   (heatmap sulla superficie).
4. **Mappe di densità** (combinabili, ognuna con intensità):
   Macchie (rumore) · Ammassi (nuclei/anelli, radure) · Pendenza · Altitudine ·
   Maschera dipinta (vertex group, con pulsante “Dipingi maschera”) · Prossimità
   (attrai/respingi da mesh, curve o collezioni).
5. **LOD & Placeholder**: fino a 3 LOD (Collapse, Planare+Collapse,
   Un-subdivide), distanze per livello, placeholder Involucro convesso / Scatola /
   Croce. LOD e proxy si possono anche assegnare a mano.
   **Billboard (ultimo LOD)**: renderizzati con Cycles oggetto per oggetto (vedi
   sotto), usati oltre una distanza a scelta; si attivano/disattivano per layer e
   per singolo oggetto.
6. **Camera & Culling**: camera dedicata o di scena (segue i marker), transizione
   morbida tra LOD, frustum culling con margini, culling per distanza. La focale è
   collegata via driver: gli zoom animati funzionano anche in render.
7. **Viewport & Prestazioni**:
   - *Punti* – solo punti, per regolare la distribuzione
   - *Placeholder* – tutto low-poly
   - *Ibrido* – LOD reali entro un raggio dalla camera, proxy oltre
   - *LOD (render)* – identico al render
   - *% visibili in viewport*, **Congela distribuzione** (salva i punti: muovere la
     camera costa pochi ms invece di ricalcolare tutto).
   - **Segui superficie animata** (attivo di default): i punti congelati restano
     agganciati al terreno e ne seguono le deformazioni animate (displacement,
     shape key, armature, onde, Geometry Nodes...). Vedi sotto.

## Billboard

`LOD & Placeholder > Billboard (ultimo LOD) > Genera billboard` renderizza ogni
oggetto della collezione con Cycles (camera ortografica, sfondo trasparente) da
**N angolazioni** attorno all'asse Z e compone un atlas orizzontale per mappa:

| Mappa | Origine | Uso |
|---|---|---|
| `_albedo` (sRGB + alpha) | pass Diffuse Color, alpha dal Combined, un-premoltiplicato, edge padding | colore base e ritaglio |
| `_normal` (Non-Color) | pass Normal convertito nello spazio tangente del piano (OpenGL, +Y in alto) | Normal Map del materiale |
| `_gnormal` (Non-Color) | pass Normal in spazio oggetto | motori esterni / shading personalizzato (nodo presente ma non collegato) |
| `_translucency` (Non-Color) | secondo render con una sola luce alle spalle: arriva in camera solo la luce trasmessa; normalizzata 0-1 | mix con Translucent BSDF |

Il billboard è un piano (2 triangoli) con un materiale già pronto. In Geometry
Nodes:
- ruota **solo attorno a Z** per rivolgere la faccia alla camera (resta verticale);
- per ogni istanza calcola l'angolo della camera nello spazio dell'oggetto
  (rotazione casuale inclusa) e scrive la vista dell'atlas nell'attributo
  `os_bb_view`, letto dal materiale (*Attribute › Instancer*): ogni albero
  conserva il suo orientamento anche da billboard;
- sostituisce LOD e mesh oltre la *distanza billboard* (con la stessa
  transizione morbida dei LOD); in viewport i placeholder hanno la precedenza.

Impostazioni: viste (1 = billboard classico, 8 consigliato), risoluzione per
vista, campioni Cycles, intensità traslucenza (aggiornabile dopo il bake).
Se il .blend è salvato le mappe vanno in `//os_billboards/` (PNG, percorsi
relativi), altrimenti vengono impacchettate nel file. "Rimuovi" cancella
oggetti, materiali e immagini, ma non i PNG su disco.

Limiti: l'albedo viene dal pass Diffuse Color (materiali emissivi, metallici o
solo-vetro risultano scuri); le ombre proiettate dai billboard sono quelle di un
piano rivolto alla camera, non al sole; i billboard sono pensati per oggetti
verticali (alberi, arbusti), non per oggetti allineati al terreno.

## Terreno animato: congela e aggancia

Ridistribuire a ogni frame su un terreno che si deforma fa "ribollire" gli
oggetti (cambiano numero e posizione). Con la distribuzione congelata, invece:

1. al congelamento ogni punto memorizza la sua posizione sulla superficie
   *a riposo* (`os_rest`, dall'attributo `rest_position` di Blender, prima di
   modificatori e shape key). Il plugin attiva da solo **Rest Position** sulla
   superficie (Proprietà oggetto) se serve;
2. a ogni frame la superficie deformata viene riportata in posizione di riposo
   portandosi dietro posizione e normale correnti; il campionamento nel punto di
   ancoraggio restituisce la stessa faccia, nello stesso punto, con la posizione
   e la normale del frame corrente.

Gli oggetti restano gli stessi, nello stesso punto del terreno, senza tremolii;
LOD, placeholder e culling continuano a seguire la camera. Le maschere
(pendenza, altitudine...) sono calcolate una sola volta, al congelamento.
Nel test (40 oggetti/m², terreno animato) un frame passa da ~58 ms a ~4 ms.

Note:
- si può congelare a qualsiasi frame;
- modificatori che cambiano topologia in modo non interpolabile (Remesh,
  Boolean) possono rendere imprecisa la posizione di riposo;
- su un terreno statico l'aggancio costa ~1-2 ms per valutazione: si può
  disattivare "Segui superficie animata".

Il render usa sempre i LOD in base alla camera, a prescindere dalla modalità
viewport.

## Preset di distribuzione

Uniforme, Prato naturale, Bosco a nuclei, Radure, Macchia a chiazze, Colonie,
Anelli, Ghiaione, Pianori, Limite del bosco, Fondovalle, Ripariale, Lungo i
sentieri, Steppa rada. I preset impostano solo le mappe di densità (non la
densità): il pulsante ↺ ripristina il preset dopo eventuali modifiche.

## Come funziona

Ogni layer è un oggetto in `OS Scatter` con due modificatori Geometry Nodes:

- **OS Distribuzione**: superficie → punti con `os_n` (normale), `os_mask`
  (densità locale) e `id`. Le maschere vengono valutate per punto (rejection
  sampling), quindi la risoluzione non dipende dai poligoni della superficie.
- **OS Istanze**: punti → istanze. Calcola distanza/frustum dalla camera,
  sceglie LOD0-3 o placeholder, applica scala e rotazione per oggetto.

Gli alberi di nodi vengono ricostruiti solo quando cambia la struttura (oggetti,
maschere attivate); muovere uno slider aggiorna i valori in-place.
LOD e proxy generati finiscono nella collezione nascosta `OS LOD Library`.

## Limiti noti

- I LOD seguono la **camera**, non il punto di vista della viewport (scelta voluta:
  la viewport mostra ciò che verrà renderizzato).
- Senza congelamento, muovere la camera ricalcola anche la distribuzione.
- Distribuzioni congelate con versioni precedenti all'aggancio vanno sbloccate e
  ricongelate per seguire la superficie (il pannello lo segnala).
- La maschera dipinta dipende dalla densità di vertici della superficie.
- I LOD sono condivisi per oggetto sorgente tra più layer (rigenerarli in un layer
  li aggiorna anche negli altri).
- Frustum culling non disponibile per camere ortografiche.

## Test

```
blender -b --factory-startup --python tests/smoke_test.py      # test funzionali
blender -b --factory-startup --python tests/follow_test.py     # terreno animato
blender -b --factory-startup --python tests/billboard_test.py -- <cartella>  # billboard + render di confronto
blender -b --factory-startup --python tests/perf_test.py       # tempi
blender --factory-startup --python tests/ui_screenshot.py -- <cartella>
blender -c extension build --source-dir . --output-dir dist   # pacchetto
```
