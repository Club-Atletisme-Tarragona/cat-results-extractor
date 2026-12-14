# Metodologia de consolidació i neteja de dades

> Inspirada en la metodologia de **Mundo Atletismo** (mundoatletismo.es), adaptada
> al cat-results-extractor. Objectiu: reduir els errors de les dades i generar una
> capa nova de **JSON estructurats i consolidats** a partir dels resultats crus que
> ja extreiem dels PDFs.

---

## 0. Per què aquest document

Mundo Atletismo publica 6,17M de marques amb una taxa d'error molt baixa, i el
secret no és un extractor millor: és una **estratègia de font** (no extreuen
resultats crus) més una **capa de neteja conservadora i reproduïble**. Aquest
document desglossa què fan, què és transferible al nostre projecte i com
implementar-ho.

La diferència fonamental: ells poden *evitar* el problema difícil (els PDFs de
resultats) perquè consumeixen rànquings ja agregats. Nosaltres **sí** extraiem
resultats crus — és la missió del projecte. Per tant, copiem la capa de neteja i
derivació, no la capa de font.

---

## 1. Què fa Mundo Atletismo (resum verificat)

Font: dos posts de "Mètode" del seu blog (`como-se-limpian-seis-millones-de-marcas`,
`la-letra-pequena-de-los-datos`) creuats amb el seu propi model de dades.

### 1.1. Estratègia de font: no resultats crus, sinó rànquings ja agregats

- Parteix dels **rànquings públics de la RFEA** des de 2005 (aire lliure + pista
  coberta). Per a l'anàlisi històric usa *"la lista absoluta de cada prueba y
  temporada"*: la **millor marca de cada atleta per any**, no totes les sèries.
- El seu propi JSON ho declara: `"fuente":"Ranking RFEA (datos/espana_<año>.csv)"`,
  `"source":"espana_2026.csv (año natural)"`. És a dir, ingereix **CSVs anuals de la
  RFEA**, no PDFs de competicions.
- Conseqüència: el nom de l'atleta ve **canònic** (llicència federativa) i la fila ve
  **estructurada**. Els problemes de "Alex/Alejandro" o "1.500m vs 1500m" els
  hereta resolts, no els resol ell.

### 1.2. Neteja: dos filtres automàtics i conservadors

1. **Filtre del sostre.** Cada marca es converteix a **punts World Athletics**; si
   toca el *tope* de la taula de puntuació, es descarta. Només passa per errors
   d'unitat o de prova (una marca carregada en una disciplina que no era).
2. **Filtre "millor que el millor".** Es descarta si compleix *qualsevol* d'aquestes
   dues condicions:
   - la marca supera en **>2%** el millor registre històric de la seva categoria, o
   - la marca entra al **top-10 històric espanyol sense figurar a les llistes
     oficials de tots els temps**.
   Cada cas dubtós es creua amb les llistes oficials **per nom i data de naixement**.

Efecte declarat: *"unas decenas de filas por temporada"* sobre milions, concentrades
al 2022-2023. El filtre és deliberadament **timorat**: prefereix deixar passar un
error dubtós abans que esborrar una marca bona.

### 1.3. Identitat d'atleta

`slug + fechaNac` (nom + data de naixement). Els creuaments contra llistes oficials
són sempre "per nom i data de naixement", mai per coincidència difusa del nom sol.

### 1.4. Derivació

Tot es converteix a **punts World Athletics** per poder comparar proves, sexos i
anys. Sobre la base crua hi afegeix camps derivats: `rankNac`, `catReal` (categoria
d'edat, diferent de la categoria de competició), `fed` (codi territorial) i
`ventosas` (marques excloses per vent >2,0).

### 1.5. Reproductibilitat com a principi

*"Las reglas son las mismas para todos los años y todas las pruebas, así cualquiera
puede entender qué se ha quitado y por qué."* Cada gràfic i cada xifra s'ha de poder
reconstruir des de la font pública. Cap criteri cas per cas.

---

## 2. Què es transfereix i què no

| Concepte MA | A cat-results-extractor | Acció |
|---|---|---|
| Font = rànquings agregats (CSV RFEA) | **No aplicable com a estratègia principal**: extraiem resultats crus de PDFs (la nostra missió) | Mantenir l'extracció; *afegir* RFEA/FCA com a **font de validació creuada** (Fase 4) |
| Filtre del sostre (punts WA) | `check_plausibility.py` ja detecta valors impossibles per format; falta la detecció per **punts WA** | Estendre amb el sostre WA (Fase 1) |
| Filtre "millor que el millor" (>2% / top-10 sense rècord) | No existeix encara; tenim 40K files històriques com a referència pròpia | Implementar (Fase 2) |
| Identitat nom + data de naixement | **Ja superat**: tenim `athlete_id` (llicència) + `athlete_dob` + `athlete_name` | Documentar-ho com a avantatge, no reimplementar |
| Derivació en punts WA + camps derivats | Tenim `DISCIPLINES.md` (134 disciplines amb `rfea_name` i `format`) | Usar `rfea_name` com a clau per mapejar a taules WA (Fase 1) |
| Reproductibilitat | Els `scripts/repair_*` ja són idempotents | Mantenir: tota regla ha de ser determinista i reexecutable |
| JSON consolidats (`/fichas/*.json`, `/d/*.json`, manifest) | Ara només generem **un JSON per competició** (`seasons/<year>/json/`) | Nova capa consolidada (Fase 3) |

---

## 3. On encaixa en el que ja tenim

Mapa concepte → mecanisme actual:

- **Disciplines canòniques** → `DISCIPLINES.md`. Ja tenim `id`, `name`, `rfea_name`,
  `format`, `wind_limit`. Aquest és el nostre equivalent de la taula
  prova→taula-WA de MA. **Cal afegir una columna `wa_table_id`** (o un mapa a part)
  que relacioni cada disciplina amb la seva taula de punts World Athletics.
- **Valors impossibles** → `scripts/check_plausibility.py`. Avui detecta per format
  (un `mm:ss.cc` que no ho és, etc.). El filtre del sostre WA n'és un **superconjunt**
  més potent (enxampa errors d'unitat/prova que el format no veu).
- **Noms** → `scripts/clean_athlete_names.py` (8.596 files netejades) + el roaster amb
  `athlete_id`. Ja hem fet la feina que MA resol "per nom + data de naixement"; la
  nostra és més forta perquè tenim **número de llicència**.
- **Regles d'engagement** → `DATA_QUALITY.md` §final: mai editar el número, mai
  dedupe sobre `(athlete, performance)` sol en proves de camp/combinades. **Aquestes
  regles ja són exactament la filosofia conservadora de MA.** Cal conservar-les.
- **Reproductibilitat** → els scripts de reparació ja són idempotents i es neguen a
  tocar valors físicament impossibles.

Conclusió: no partim de zero. L'aportació de MA és (a) els **dos filtres** concrets,
(b) la **conversió a punts WA** com a senyal de validació, i (c) la **capa de sortida
consolidada** que ens falta.

---

## 4. Pla d'implementació (fases)

Cada fase és independent, verificable i reversible. Cap canvia el format actual dels
JSON de `seasons/<year>/json/` (el contracte d'importació queda intacte).

### Fase 1 — Punts World Athletics + filtre del sostre

1. Afegir un mapa `DISCIPLINES.md` → taula de punts WA (via `rfea_name` com a clau).
2. Nou script `scripts/score_wa.py` que converteix `performance` + `discipline` +
   `sexe` (cal deduir-lo o afegir-lo) a punts WA.
3. Estendre `check_plausibility.py` amb el **filtre del sostre**: marca que iguala el
   tope de la seva taula → reportar com a `ceiling_hit` (no esborrar; re-extreure de
   la font o deixar visible, segons les regles actuals).
4. **Nota de llicència**: les taules de puntuació World Athletics tenen termes d'ús
   propis. Abans d'incrustar-les, verificar els termes (MA mateix ho té com a
   DESCONEGUT). Alternativa temporal: fer servir només el filtre del sostre amb un
   límit numèric per disciplina (p. ex. top-10 mundial + 2%), sense taules completes.

### Fase 2 — Filtre "millor que el millor"

1. Construir una **referència històrica pròpia**: per a cada `(discipline, categoria,
   sexe, pista)`, el millor valor vàlid de `seasons/2005..2026`.
2. Regla: qualsevol marca nova que superi en **>2%** aquest millor → flag
   `better_than_best`, pendent de decisió manual (no autoesborrar).
3. Quan existeixi llista oficial RFEA/FCA de tots els temps, creuar-la **per
   `athlete_id`/`athlete_dob`** (equivalent del "per nom i data de naixement" de MA,
   però més fort).

### Fase 3 — Capa de JSON consolidats (la novetat estructural)

Generar una capa derivada, separada dels JSON crus, amb el mateix patró que MA:

- `consolidated/manifest.json` — índex hash de tots els fitxers consolidats
  (equivalent a `data_manifest.json`).
- `consolidated/athletes/<athlete_id>.json` — fitxa per atleta: totes les marques,
  millors personals, millors per temporada, progressió, amb `event_src` per marca.
- `consolidated/disciplines/<discipline_id>.json` — per disciplina: rànquing per
  temporada, millor/top-10/mitjana, marques excloses per vent.
- `consolidated/flags.json` — informe de qualitat: `ceiling_hit`, `better_than_best`,
  `cross_discipline_duplicate`, `ambiguous_athlete`.

**Contracte proposat per a una marca consolidada** (esquema nou, no substitueix el
cru):

```json
{
  "athlete_id": "CL12345",
  "athlete_name": "NOM ATLETA",
  "athlete_dob": "2000-01-01",
  "discipline_id": 3,
  "discipline": "100 metres llisos",
  "rfea_name": "100m",
  "performance": "11.45",
  "performance_wa_points": 987,
  "wind": "-0.5",
  "event_date": "2026-03-14",
  "event_src": "resultat-20260314-catuniversitari.pdf",
  "categoria": "Absoluta",
  "sexe": "H",
  "is_short_track": false,
  "flags": []
}
```

### Fase 4 — Validació creuada contra fonts agregades

Quan una competició ho permeti, contrastar el nostre resultat contra el rànquing
RFEA o els inscrits/resultats FCA que ja publiquen. Aquesta és l'única manera
d'aplicar l'*estratègia de font* de MA a la nostra extracció: no com a entrada
principal, sinó com a **oracle extern** que enxampa errors d'atribució (la marca
d'un altre atleta assignada a un dels nostres).

---

## 5. Regles d'engagement (no negociables)

Aquestes hereten i amplien les de `DATA_QUALITY.md`:

1. **Mai editar un número per "arreglar-lo".** Re-extreure de la font o deixar-lo
   visible amb el seu flag. Endevinar amaga corrupció.
2. **Mai esborrar a cegues.** Els filtres *generen flags*, no destrueixen files. La
   destrucció és una decisió humana per fitxer/PDF, com ja fem amb els masters.
3. **Mai dedupe sobre `(athlete, performance)` sol** en proves de camp/combinades:
   dos llançaments idèntics són possibles.
4. **Tota regla ha de ser determinista i reexecutable** (idempotent), de manera que
   qualsevol JSON consolidat es pugui reconstruir des dels JSON crus.
5. **El contracte d'importació no canvia.** La capa consolidada és una sortida
   *addicional*; `seasons/<year>/json/` i `IMPORT_RUNBOOK.md` queden intactes.
6. **Després de qualsevol canvi**: executar les tres comprovacions de `DATA_QUALITY.md`
   i els nous scripts de les fases; el nombre de flags no ha de créixer sense
   explicació.

---

## 6. Indicadors d'èxit

- El nombre de defectes de `DATA_QUALITY.md` (226 impossibles, 33 duplicats
  cross-discipline, 31 masters sospitosos) **disminueix** per re-extracció guiada
  pels nous flags, no per esborrat silenciós.
- Cada fila consolidada porta `flags` que expliquen *per què* s'ha marcat, i cada
  flag es pot traçar a una regla determinista.
- `consolidated/manifest.json` permet reconstruir qualsevol fitxer consolidat des
  dels JSON crus, sense ambigüitat.

---

## 7. Fonts

- Mundo Atletismo, blog "Mètode": *Cómo se limpian cerca de seis millones de marcas*
  (2026-10-07) i *La letra pequeña de los datos* (2026-10-22).
- Mundo Atletismo, `data_manifest.json` i metadades `fuente`/`source` dels fitxers
  `/d/*.json`.
- Projecte: `README.md`, `DISCIPLINES.md`, `DATA_QUALITY.md`, `IMPORT_RUNBOOK.md`.
