# Organic Scatter

Add-on per Blender che distribuisce collezioni di oggetti su una superficie con
**pattern naturali**, genera **LOD per decimazione**, sceglie il LOD in base alla
**distanza dalla camera** e usa **placeholder low-poly** per mantenere reattiva la
viewport.

Tutto gira su Geometry Nodes generati dal plugin: istanze reali (non oggetti
duplicati), nessun dato realizzato, render veloce.

## Installazione

1. `Edit > Preferences > Get Extensions > ⌄ > Install from Disk…`
2. Scegli `dist/organic_scatter-<versione>.zip`
3. Vista 3D → sidebar (`N`) → tab **Scatter**

Testato su Blender 5.0 e 5.3 (minimo dichiarato: 4.2).

## Interfaccia

Il pannello ha una **testata fissa**, sempre visibile qualunque scheda sia aperta:

- **elenco dei layer**, con per ogni layer: modalità di visualizzazione (icona),
  anteprima densità e modifiche in sospeso (se attive), **congelamento**
  (fiocco: acceso = congelato, spento = libero; un clic congela o sblocca quel
  layer, anche se non è quello selezionato), visibilità in viewport e in render.
  A fianco: aggiungi, rimuovi, duplica, aggiorna e *Live* (aggiornamento
  automatico, play/pausa);
- **visualizzazione** del layer attivo: Punti, Placeholder, Ibrido, LOD, Linee
  vento, anteprima densità e menu per applicare una modalità a tutti i layer;
  sotto, il raggio LOD (solo in Ibrido) e la percentuale di oggetti visibili in
  viewport;
- una riga di **riepilogo** (oggetti, area, istanze massime) e, solo quando
  servono, gli avvisi (manca la superficie, nessun oggetto, limite istanze,
  nessuna camera, aggancio perso);
- le **schede**: *Oggetti*, *Distribuzione* (superficie, densità, mappe,
  congelamento), *LOD* (livelli, placeholder, billboard, assegnazione manuale),
  *Camera e culling*, *Vento* (vento, fremito chioma, foglie in volo). La scheda
  attiva mostra il nome, le altre l'icona (nome nel tooltip).

Dentro ogni scheda le sezioni sono pannelli richiudibili; le funzioni opzionali
(billboard, culling, fremito, foglie) si accendono dalla casella nel titolo
della loro sezione.

## Flusso di lavoro

1. Seleziona il terreno e premi **Nuovo scatter**: scegli la collezione, il pattern
   (galleria con anteprime) e la densità. Opzionalmente genera subito LOD e
   placeholder e nasconde la collezione sorgente.
   **Superficie**: un singolo *Oggetto* o una *Collezione* di oggetti mesh che
   insieme formano un'unica superficie (densità, maschere e distanza minima
   continue tra gli oggetti; l'area è la somma). Si cambia in ogni momento dalla
   scheda *Distribuzione › Superficie*: selettore Oggetto/Collezione, campo, pulsante
   **Usa selezionati** (contagocce): un oggetto selezionato diventa la
   superficie, più oggetti vengono raccolti in una collezione superficie
   (`OS Superficie - …`, con fake user, non collegata alla scena: gli oggetti
   restano nelle loro collezioni). Con più mesh selezionate, *Nuovo scatter*
   propone già la modalità Collezione. Per copiare uno scatter su un'altra
   superficie: *Duplica* e cambia la superficie del duplicato. Con la
   distribuzione congelata la superficie è bloccata (sblocca per cambiarla).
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
    **Fogliame e rametti** (opzione *Fogliame e rametti: sfoltisci*, attiva di
    default): la decimazione per collasso elimina per prime le card piatte delle
    foglie (gli alberi lontani restavano senza chioma) e non riesce a ridurre i
    tanti piccoli rametti separati. Per questo il LOD viene costruito in tre parti:
    - card con materiale ad alpha (texture con alpha o Transparent BSDF): se ne
      tiene una frazione pari alla radice della percentuale LOD (min 15%) e le
      rimaste vengono ingrandite fino a 1.8× per conservare la chioma;
    - pezzi separati piccoli (≤ 64 facce, se sono almeno 200): se ne tiene la
      percentuale LOD;
    - il resto (tronco, rami principali, rocce) viene decimato con l'algoritmo
      scelto.
    Le card tenute in un LOD più leggero sono un sottoinsieme di quelle del LOD
    precedente (niente salti). Il placeholder usa il materiale con la superficie
    maggiore (per un albero, le foglie).
    **Billboard (ultimo LOD)**: renderizzati con Cycles oggetto per oggetto (vedi
    sotto), usati oltre una distanza a scelta; si attivano/disattivano per layer e
    per singolo oggetto.
    **Zone LOD live**: quando modifichi le distanze LOD o billboard (drag o
    frecce +/-), nella viewport appare il frustum della camera suddiviso in bande
    colorate (LOD0 verde, LOD1 giallo, LOD2 arancio, LOD3 rosso, billboard viola)
    con anelli sulle soglie, e la superficie viene colorata per zona. Le soglie
    sono sferiche, centrate sulla camera, perché i LOD usano la distanza reale e
    non la profondità lungo l'asse di vista. La colorazione del terreno rende le
    zone leggibili anche guardando dalla camera; i raggi sulla superficie sono in
    cache e si ricalcolano solo se camera o superficie cambiano. Resta piena 2 s
    dopo l'ultima modifica e si dissolve in altri 2 s.
6. **Camera & Culling**: camera dedicata o di scena (segue i marker), transizione
   morbida tra LOD, frustum culling con margini, culling per distanza e **culling
   dei versanti nascosti**: elimina gli oggetti appoggiati su superfici rivolte
   dalla parte opposta rispetto alla camera (retro di colline e dune). Usa la
   normale del terreno, non l'orientamento dell'oggetto, e vale per tutte le
   rappresentazioni (LOD, placeholder, billboard). La *Tolleranza* (default 15°)
   tiene gli oggetti su versanti appena oltre il profilo: aumentala per oggetti
   alti che sporgono dal crinale; *Mantieni vicino* li protegge entro una distanza
   (ombre). Il **culling degli oggetti occlusi** elimina gli oggetti che la camera
   non vede perché nascosti da colline della superficie o da una collezione di
   *Ostacoli* (edifici, rocce, altri terreni): per ogni oggetto parte un raggio
   verso la camera dalla base e uno dalla cima, e l'oggetto sparisce solo se sono
   bloccati entrambi. Il *Margine* alza i due punti di controllo: aumentalo per
   tenere oggetti appena dietro un crinale, chiome larghe o oggetti che proiettano
   ombre visibili. Le istanze di scatter non fanno da ostacolo tra loro. Di default
   vale solo in render; *Anche in viewport* lo applica anche lì, sempre rispetto
   alla camera. La focale è collegata via driver: gli zoom animati funzionano anche
   in render.
7. **Visualizzazione** (testata del pannello) e **Congelamento** (scheda
   *Distribuzione*, o il fiocco nell'elenco dei layer):
   - *Punti* – solo punti, per regolare la distribuzione
   - *Placeholder* – tutto low-poly
   - *Ibrido* – LOD reali entro un raggio dalla camera, proxy oltre
   - *LOD (render)* – identico al render
   - *Linee vento* – ogni oggetto è una linea spezzata di 5 segmenti uguali, alta
     come l'oggetto, che si piega col vento (vedi *Vento*). Non va generata: è la
     stessa per tutti gli oggetti, costruita nei nodi. Il render usa sempre gli
     oggetti veri
   - *% visibili in viewport*, **Congela distribuzione** (salva i punti: muovere la
     camera costa pochi ms invece di ricalcolare tutto).
   - **Segui superficie animata** (attivo di default): i punti congelati restano
     agganciati al terreno e ne seguono le deformazioni animate (displacement,
     shape key, armature, onde, Geometry Nodes...). Vedi sotto.

## Vento

Movimento iper semplificato, pensato per la velocità: ogni istanza ruota
rigidamente attorno alla sua base, con un'inclinazione calcolata da pochi seni
(nessuna simulazione, nessun rumore). Vale in viewport e in render, per LOD,
placeholder e billboard.

- **Preset**: *Aria calma*, *Brezza*, *Vento moderato*, *Raffiche*, *Tempesta*.
  Impostano tutti i parametri e attivano il vento.
- **Direzione**: verso cui soffia (0° = +X).
- **Intensità**: inclinazione massima. **Piega costante**: quanto resta piegato
  nel verso del vento invece di oscillare avanti e indietro.
- **Frequenza**: oscillazioni al secondo. **Dimensione onde**: distanza tra due
  fronti d'onda che attraversano il campo nel verso del vento.
- **Raffiche**: zone più calme e più battute che scorrono lentamente sul campo.
- **Turbolenza**: oscillazione laterale veloce, diversa per ogni oggetto.
- **Variazione**: sfasamento casuale tra oggetti vicini.
- **Risposta al vento** (per oggetto, scheda *Oggetti*): 0 = fermo, oltre 1 più
  flessibile. I preset di trasformazione la impostano (rocce 0, alberi 0.6,
  erba 1.2).

Per regolare il movimento usa la modalità viewport **Linee vento** e avvia la
riproduzione: le linee si piegano ad arco e la loro corda segue esattamente
l'inclinazione dell'oggetto vero. Con circa 7.000 oggetti il calcolo costa pochi
millisecondi per frame, con circa 190.000 circa 75 ms.

### Fremito chioma

Oltre all'inclinazione rigida, rami e foglie fremono. Per ogni mesh usata
(originale e LOD 1-3) il layer crea alcune **varianti**: copie dell'oggetto che
condividono la stessa mesh, con un modificatore *OS Flutter* che la deforma con
fasi diverse. Ogni istanza ne usa una a caso. Le varianti stanno nella collezione
nascosta *OS Flutter Library* e vengono create, aggiornate ed eliminate dal
layer: gli oggetti originali e i LOD generati non vengono toccati, e rigenerare i
LOD aggiorna le varianti.

- **Ampiezza**: spostamento massimo della cima, in % dell'altezza dell'oggetto
  (Brezza 2.2%, Tempesta 6.6%). La base resta ferma, la cima e i rami esterni si
  muovono di più. Scalata dalla *Risposta al vento* dell'oggetto (0 = niente
  fremito).
- **Frequenza**: fremiti al secondo. **Dimensione rami**: distanza entro cui le
  foglie si muovono insieme.
- **Varianti** (1-4): più varianti = istanze vicine meno sincronizzate, ma ogni
  variante è una mesh in più da preparare per il render (Cycles: circa 0.4 s e
  170 MB di VRAM per albero ad alta risoluzione per variante).
- **Solo in render**: in viewport le mesh restano ferme (si risparmia il ricalcolo a
  ogni frame).

Ampiezza, frequenza e dimensione rami si aggiornano senza ricostruire i nodi.
Il costo non dipende dal numero di istanze ma dal numero di vertici delle mesh.
Placeholder e billboard non fremono.

### Foglie in volo

Foglie che si staccano dalle chiome quando il vento le scuote, partono con la
velocità del ramo e poi si lasciano portare dal vento. Le istanze restano
istanze: il movimento delle chiome viene ricalcolato per ogni foglia con la
stessa formula del vento che inclina gli alberi. Nessuna simulazione: ogni
foglia è un rombo di 2 triangoli la cui posizione dipende solo dal tempo, quindi
ogni frame si calcola da solo (scrubbing e render su più macchine danno lo
stesso risultato).

Come si stacca una foglia:

1. **Emettitori**: un segmento verticale per ogni albero, dentro la chioma
   (dall'altezza a cui inizia a quella a cui finisce, scalato come l'istanza).
   Emettono solo gli oggetti con **Albero: perde foglie** (scheda Oggetti,
   attivo di default; il preset di trasformazione *Alberi* lo accende, gli altri
   lo spengono). Sono i punti dello scatter anche fuori camera.
2. **Quando**: alla nascita di ogni foglia si guarda come si sta muovendo il suo
   albero in quell'istante. Se la chioma frena (accelerazione contraria alla
   velocità: fine di un'oscillazione, calo di una raffica), la foglia si stacca;
   altrimenti, con *Distacco sulle frenate* a 1, no. Le frenate sottovento
   contano di più di quelle controvento. Le raffiche viaggiano sul campo, quindi
   i picchi di emissione scorrono da un albero all'altro con l'onda del vento.
3. **Da dove e a che velocità**: dal punto del segmento ruotato come l'albero in
   quel momento, con la velocità di quel punto della chioma (più alta in cima).
4. **Poi**: la velocità ereditata si smorza in *Inerzia* secondi verso quella di
   regime (deriva del vento + caduta), come una foglia frenata dall'aria.

Limiti: si usa l'oscillazione rigida dell'albero, non il *Fremito chioma*
(piccolo e diverso per ogni variante); su terreni animati la foglia non eredita
la velocità del terreno. Tutte le foglie formano una sola mesh
(4 vertici per foglia): per Cycles migliaia di istanze separate costerebbero
decine di secondi per frame, una mesh piccola quasi nulla.

**Terreno animato** (layer congelato e agganciato, vedi sotto): gli alberi si
muovono con la superficie, ma una foglia staccata non deve seguirli. In questo
caso il punto di partenza di ogni foglia viene fissato alla sua nascita da una
*Simulation Zone* nel modificatore *OS Istanze*; il resto del moto resta
calcolato. Conseguenze:

- il risultato è corretto riproducendo la timeline o renderizzando l'animazione
  in sequenza (il render usa la cache della viewport e prosegue da lì);
- su un frame isolato senza cache (salto in avanti, un singolo frame su una render
  farm) le foglie nate prima partono dalla posizione attuale degli alberi: per le
  render farm fai il *Bake* della simulazione nel modificatore *OS Istanze*;
- la cache occupa circa 20 byte per foglia per frame (48.000 foglie, 500 frame:
  circa 500 MB di RAM).

Su superfici ferme la Simulation Zone non viene creata.

- La **chioma** (altezza del segmento e raggio) si stima dalle facce con
  materiale foglia (altrimenti la parte alta della mesh). Gli oggetti con
  *Risposta al vento* 0 restano fermi e con *Distacco sulle frenate* a 1 non
  perdono foglie.
- **Quantità** (foglie al secondo, in media) e **Durata**: il numero di
  particelle è foglie/s x durata diviso la probabilità media di distacco
  (calcolata dalle impostazioni del vento), con un limite di 100.000: il pannello
  mostra particelle e foglie/s effettive e avvisa se il limite le riduce.
  Comparsa e scomparsa sono sfumate.
- **Distacco sulle frenate**: 0 = ritmo costante, 1 = solo sulle frenate
  (default 0.8). La quantità media non cambia, cambia come è distribuita nel tempo.
- **Inerzia** (secondi, default 0.8): quanto a lungo la foglia conserva la
  velocità del ramo. Valori alti la lanciano più lontano dalla chioma.
- **Spessore emettitori**: 0 = partenza sull'asse del tronco, 1 = fino al bordo
  della chioma (default 0.5).
- **Dimensione**: lunghezza della foglia (±30% a caso).
- **Caoticità**: varietà di velocità, deriva laterale, ondeggiamento e rotazione.
- **Trascinamento**: moltiplica la velocità nel verso del vento (che cresce con
  l'*Intensità*).
- **Caduta** (X, Y, Z in m/s): velocità costante che si somma alla deriva del
  vento, variata dalla *Caoticità*. Z negativa = scende (default 0, 0, -0.9);
  X/Y danno una spinta orizzontale fissa, indipendente dalla direzione del vento.
  Le foglie spariscono quando scendono sotto la quota del loro emettitore.
- **Colori**: alla prima attivazione vengono campionati dalle texture colore dei
  materiali foglia (k-means, colori in proporzione all'area); il contagocce li
  ricampiona. Il materiale *OS Leaf* legge il colore per foglia.
- **Solo foglie in viewport**: nasconde gli oggetti del layer (anche nella
  modalità *Punti*) e mostra solo le foglie; il render non cambia. Gli oggetti
  nascosti non vengono calcolati, quindi la viewport è anche più leggera.

Le foglie sono visibili in viewport in tutte le modalità di visualizzazione
tranne *Punti* (lì solo con *Solo foglie in viewport*): avvia la riproduzione
per vederle muoversi. Sono piccole (8 cm di default): da lontano conviene
attivare *Solo foglie*, oppure alzare temporaneamente la *Dimensione*.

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
- ruota **solo attorno al proprio asse** per rivolgere la faccia alla camera.
  L'asse si sceglie per oggetto con **Asse billboard**: 0 = verticale (Z del
  mondo, default: erba e alberi restano dritti anche sui pendii), 1 =
  perpendicolare alla superficie (segue la normale, anche se la pendenza cambia
  nel tempo con la distribuzione congelata e agganciata);
- **Solo billboard** (per oggetto): usa il billboard a qualsiasi distanza, senza
  la mesh vicino alla camera; utile per erba fatta con piani texturizzati;
- si può assegnare a mano un billboard proprio (un piano texturizzato): deve
  avere la faccia verso −Y e l'alto verso +Z *come appare in scena*. La
  rotazione e la scala dell'oggetto vengono rispettate, quindi va bene anche un
  piano modellato disteso e ruotato di 90° su X;
- per ogni istanza calcola l'angolo della camera nello spazio dell'oggetto
  (rotazione casuale inclusa) e scrive la vista dell'atlas nell'attributo
  `os_bb_view`, letto dal materiale (*Attribute › Instancer*): ogni albero
  conserva il suo orientamento anche da billboard;
- sostituisce LOD e mesh oltre la *distanza billboard* (con la stessa
  transizione morbida dei LOD) e ha la precedenza sui placeholder: in modalità
  *Placeholder* e *Ibrido* gli oggetti oltre la distanza restano billboard
  (2 triangoli, più leggeri di un placeholder); solo la modalità *Punti* li
  nasconde;
- gli oggetti senza billboard (non generato, non assegnato o disattivato)
  restano sull'ultimo LOD disponibile anche oltre la distanza billboard.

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

Ogni layer è un oggetto nella collezione di scatter **della propria scena**
(`OS Scatter [<scena>]`, riconosciuta da un marcatore sulla collezione): le scene
non condividono mai la collezione, quindi gli scatter di una scena non compaiono
nelle altre e ogni scena ha la sua lista di layer. Nei file creati prima, la
collezione `OS Scatter` viene riusata se appartiene a una sola scena.

Un layer disattivato in viewport (icona monitor) o in una collezione esclusa non
viene calcolato e non rallenta il playback. Fino alla 1.9.0 la collezione era un
puntatore nelle impostazioni della scena e Blender valutava a ogni frame tutti i
layer che conteneva, anche quelli disattivati: all'apertura dei file il puntatore
viene rimosso.

Con una superficie a collezione, ogni oggetto riceve un indice (`os_src`):
le posizioni di riposo sono nello spazio locale di ciascun oggetto, quindi
l'aggancio alla superficie animata cerca solo dentro lo stesso oggetto
(*Group ID* di *Sample Nearest Surface*), anche se gli oggetti hanno la stessa
forma a riposo.

Ogni layer ha due modificatori Geometry Nodes:

- **OS Distribuzione**: superficie → punti con `os_n` (normale), `os_mask`
  (densità locale) e `id`. Le maschere vengono valutate per punto (rejection
  sampling), quindi la risoluzione non dipende dai poligoni della superficie.
- **OS Istanze**: punti → istanze. Calcola distanza/frustum dalla camera,
  sceglie LOD0-3 o placeholder, applica scala e rotazione per oggetto.

Gli alberi di nodi vengono ricostruiti solo quando cambia la struttura (oggetti,
maschere attivate); muovere uno slider aggiorna i valori in-place.
LOD e proxy generati finiscono nella collezione nascosta `OS LOD Library`.

## Limiti noti

- Le istanze rispettano rotazione e scala degli oggetti sorgente (anche per LOD,
  placeholder e billboard generati, che usano quelle della sorgente). I
  billboard generati prima della 1.5.0 da sorgenti ruotate o scalate vanno
  rigenerati.

- Superficie a collezione: la *Maschera dipinta* va dipinta su ogni oggetto
  (il pulsante crea il gruppo su tutti; dove il gruppo manca la maschera vale 0).
  Aggiungere, togliere o rinominare oggetti della collezione con la distribuzione
  congelata cambia gli indici: sblocca e ricongela.
- Scatter già creati in una collezione `OS Scatter` condivisa tra più scene non
  vengono spostati automaticamente: spostali nella collezione della scena giusta.

- I LOD seguono la **camera**, non il punto di vista della viewport (scelta voluta:
  la viewport mostra ciò che verrà renderizzato).
- Senza congelamento, muovere la camera ricalcola anche la distribuzione.
- Distribuzioni congelate con versioni precedenti all'aggancio vanno sbloccate e
  ricongelate per seguire la superficie (il pannello lo segnala).
- La maschera dipinta dipende dalla densità di vertici della superficie.
- I LOD sono condivisi per oggetto sorgente tra più layer (rigenerarli in un layer
  li aggiorna anche negli altri).
- Frustum culling non disponibile per camere ortografiche.
- Il culling degli oggetti occlusi controlla solo base e cima: un oggetto largo
  visibile solo di lato può sparire (aumenta il *Margine*). Oggetti eliminati non
  proiettano ombre né compaiono nei riflessi: usa *Mantieni entro* vicino alla
  camera.
- Fremito chioma: le istanze che usano la stessa variante fremono in fase (con 2
  varianti, metà degli alberi si muove insieme; l'inclinazione rigida resta
  diversa per ognuno). Cycles non permette uno spostamento diverso per istanza
  senza realizzare le mesh.

## Test

```
blender -b --factory-startup --python tests/smoke_test.py      # test funzionali
blender -b --factory-startup --python tests/follow_test.py     # terreno animato
blender -b --factory-startup --python tests/billboard_test.py -- <cartella>  # billboard + render di confronto
blender -b --factory-startup --python tests/culling_frustum_test.py  # culling versanti + geometria zone LOD
blender -b --factory-startup --python tests/occlusion_test.py  # culling oggetti occlusi
blender -b --factory-startup --python tests/wind_test.py      # vento e linee vento
blender -b --factory-startup --python tests/flutter_test.py   # fremito chioma
blender -b --factory-startup --python tests/leaves_test.py    # foglie in volo
blender -b --factory-startup --python tests/lod_foliage_test.py  # LOD di alberi: foglie e rametti
blender -b --factory-startup --python tests/surface_test.py  # superficie a collezione, cambio superficie, scene
blender -b --factory-startup --python tests/billboard_orient_test.py  # orientamento billboard e oggetti ruotati
blender --factory-startup --python tests/frustum_screenshot.py -- <cartella>  # zone LOD disegnate (GUI)
blender -b --factory-startup --python tests/perf_test.py       # tempi
blender --factory-startup --python tests/ui_screenshot.py -- <cartella>
blender -c extension build --source-dir . --output-dir dist   # pacchetto
```
