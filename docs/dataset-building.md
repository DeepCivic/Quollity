# Building the gleif, abr and ausecon datasets

**Status: design, revised 2026-11-14 (decisions 22 and 23). Built on 2026-11-14: Quollity
step 1, the Parquet ingestion layer (`src/quollity/ingest/`); Quollity step 2, the contracts and
the fixture corpus; and the entity register, steps 1 to 5, with its sample sets (decisions
28 and 29). Nothing else is.**
Every other command below is a proposal. Counts marked *measured* were taken on 2026-11-14 with
the query named next to them. Everything else is a plan or an estimate, and is labelled as
one.

**Scope.** Three servers: `gleif`, `abr` and `ausecon`. The `privacy`, `ism` and `writing`
servers are out of scope until these three are right. Their briefs and specs stay on disk,
untouched.

## What we are building, and where each part lives

The data is built as **two maintained assets**. Eval sets, SFT sets and preference pairs
are views derived from them by a recorded recipe. The work is split by concern across
projects (decision 23). **Quollity reads Parquet in general terms**: whatever another project
produces reaches Quollity as Parquet, and Quollity never parses documents itself.

| Part | Concern | Lives in | Quollity reads it as |
| :--- | :--- | :--- | :--- |
| **Entity register**: every organisation we have a reason to ask about, with identifiers, names, facts and links, each with its source and date | Reference data | A git and DVC repo at `/run/media/toothy/DeepCivic_1/datasets/entity_register/` holding both the build code and the data | Parquet snapshot tables |
| **Geography and ABS reference**: ASGS 2021 names, codes and hierarchy; Census DataPacks; the ABS dataflow list and Census table descriptors | Reference data | A sibling git and DVC repo, `/run/media/toothy/DeepCivic_1/datasets/geography/` | Parquet tables |
| **Statistical feature spans**: measures, places, periods, money and stated figures found in documents | Document processing | Womblex, as a new `stats` stage beside `money`. If that is late, a throwaway interim extractor fills in (see "Interim extractor") | `*.stat_spans.parquet`, plus `money` and `entity_links` sidecars |
| **Question bank**: statistical questions from our own projects, with answers from source files and a stability class | Evaluation | Quollity, `data/questions/` (DVC) | Its own Parquet |
| Frames, resolution against the server, expansion, case derivation, splits, adjudication, `verify` | Evaluation | Quollity | — |
| Gold for the `stats` stage (correct spans) | Womblex ground truth | Numbatch's reference-set loop, extended to span labels | — |
| Entity network resolution: deciding which record is "really" which entity, link review, linking documents or graph nodes to the register | — | **Out of scope for now** (decision 26) | — |
| Fuzzy search testing: what the servers' fuzzy searches return, pinned as observed | Evaluation | Quollity (`verify` pins the results; cases test them) | — |

Four properties make the register and the question bank assets rather than by-products:

1. **Facts carry provenance.** Each fact records the source, the source version and the
   retrieval date. A case points at a register id and snapshot. It does not copy the
   fact, so it can always be traced back.
2. **They are refreshed, not regenerated.** Each source has a refresh route. Two
   snapshots can be diffed, and an entity whose status changed is itself a useful case:
   it tests whether a model trusts the tool or its memory.
3. **The servers maintain them.** `quollity register verify` (built, not yet run live) calls the abr and
   gleif tools directly, with no model involved, through the same podman launch the
   harness uses. Each answer is written back to the register as a dated observation, in
   a new snapshot. Where the tool and the register disagree, the entity is flagged in that
   snapshot. Nothing is overwritten silently.
4. **They outlive any one experiment.** A new brief, a new split or a new server version
   gives a new derived set from the same snapshot, not a new collection effort.

Everything stays on this machine. The entity register sits on this disk, and Quollity's DVC
remote is `../.dvcstore`. That matches the Probe repo's rule 0. Only `.dvc` pointer files go
to git.

## Foundation: Parquet ingestion in Quollity

Every input to this design arrives as Parquet produced elsewhere: register snapshots,
Womblex sidecars, and later Numbatch exports. Quollity today reads only
JSONL, and `data.py` identifies a dataset only by a `.dvc` sidecar inside this repo. The
first piece of work is a general Parquet reader, `src/quollity/ingest/`, that every later step
uses. **Built 2026-11-14**; see "What step 1 built, and what it did not check" below.

**What it does:**

- **Reads any Parquet input:** a file, a directory, a glob, or a Hive-partitioned tree,
  inside or outside the repo, always read-only. It streams record batches with column
  projection and filter pushdown, because the ABR tables alone are 1.5 GB.
- **Checks a declared contract.** A contract names the required columns and their Arrow
  types, the key columns, and the producer, for example `womblex.stat_spans@1` or
  `entity_register.entities@1`. Extra columns are allowed. A missing or retyped required
  column fails with the column named. Inputs with no contract can still be read and
  inspected, but no derivation step accepts them.
- **Records identity.** It records exactly what was read, in order of preference:
  1. a DVC sidecar, wherever the data lives;
  2. the producer's own manifest (Womblex's consolidated manifest, a register snapshot
     manifest);
  3. a content hash computed over the files.

  It also records the schema fingerprint and row count, and logs all of it to MLflow
  exactly as `data.py` does for training data today. An eval set built from a register
  snapshot names that snapshot's hash in `meta.yaml`.
- **Commands:**
  - `quollity ingest inspect <path>`: schema, row count, identity, and which contract it
    matches.
  - `quollity ingest check <path> --contract <name>`: exits non-zero on a mismatch.

### What step 1 built, and what it did not check

Built, and proved on the fixtures under `tests/fixtures/ingest/` by `tests/test_ingest.py`:

- `reader.py` resolves the file list itself (file, directory, glob, Hive tree), opens it
  with `pyarrow.dataset`, and streams batches with column projection and filter pushdown.
  Manifests, hidden entries and `_`-prefixed entries beside the data are not read as data.
- `contracts.py` loads `<name>@<version>.yaml` from `src/quollity/ingest/contracts/` (empty
  until step 2) or from `--contracts-dir`. Types are Arrow type strings compared exactly.
- `identity.py` reuses `data.resolve` for the sidecar, then looks for `manifest.json`,
  `manifest.yaml`, `manifest.yml` or `manifest.parquet` beside the data or one level up,
  then hashes the files. `log_identity` logs an MLflow dataset input and `quollity.<role>.*`
  tags.
- `quollity ingest check` exits 0 when the input conforms, 1 on a mismatch, and 2 when the
  contract or the input cannot be found.

Not checked, or deliberately not done:

- **Nothing was run on real data.** Streaming is tested on a three-row, two-file tree. Memory
  use and speed on the 1.5 GB ABR tables are not measured.
- **A manifest is trusted, not verified.** The identity is the sha256 of the manifest file.
  The tables are not re-hashed against any hashes the manifest lists, because no producer's
  manifest format is agreed yet. That belongs with the step 2 contracts.
- **A sidecar is trusted too**, as in `data.py`: the recorded hash is what `dvc add` pinned,
  and nothing checks that the bytes on disk still match it.
- **The outside DVC repo in the test was made with `dvc init --no-scm`.** A git-backed DVC
  repo is not tested; it was exercised once by hand on the register snapshot (2026-11-14),
  where the sidecar was found. Outputs pinned by `dvc.yaml` and `dvc.lock`, not by a `.dvc` sidecar,
  are not recognised and fall through to the manifest or the content hash.
- **Key columns are declared, not checked for uniqueness**, since that needs a full scan.
- **Files in one input with different schemas** are not tested. The schema reported is the
  first file's.
- **No derivation step exists yet**, so "no derivation step accepts an input with no
  contract" is not enforced by anything.

### What step 2 built, and what it did not check

Fourteen contracts in `src/quollity/ingest/contracts/`, each `<name>@1.yaml`. They are the
agreement the producers build against (decision 27). Check an output with
`quollity ingest check <path> --contract <name>@1`.

| Producer | Contracts |
| :--- | :--- |
| Entity register | `entity_register.entities`, `.classes`, `.identifiers`, `.names`, `.facts`, `.observations`, `.exclusions` |
| Geography | `geography.regions`, `.census_values`, `.census_descriptors`, `.dataflows` |
| Womblex | `womblex.stat_spans`, `.money_spans`, `.entity_links` |

Three things in them differ from, or add to, the design text in this document:

- **`entity_register.classes` is a seventh register table**, one row per entity and class.
  A list column on `entities` was the alternative, and DuckDB and pyarrow name list items
  differently, which an exact type comparison would trip on.
- **Parents are rows in `identifiers`** with `role` of `direct_parent` or `ultimate_parent`.
  The family key for splits is read from there.
- **`observations.observed_at` is `timestamp[us, tz=UTC]`**; every other date is
  `date32[day]`.

The fixture corpus is `tests/fixtures/stat_corpus/`: three invented documents,
`expected.yaml`, and a `judge` that takes an extractor's `stat_spans` table and lists what
it missed and what it wrongly found. It requires the stated median income (with the place
inherited from a heading), the A$ amount with its period and the "not inflation-adjusted"
gap, and a real place, and it forbids two surnames that are ASGS names.

Not checked, or deliberately not done:

- **The geography contracts are written from this document, not from data.** That repo
  does not exist yet. (The register contracts held on the first real output, 2026-11-14.)
- **The DuckDB types were checked for the types the register uses**, by DuckDB 1.5.6 on
  the register snapshot: `VARCHAR` reads back as `string`, `DATE` as `date32[day]`,
  `TIMESTAMPTZ` as `timestamp[us, tz=UTC]`, `BIGINT` as `int64` and `BOOLEAN` as `bool`.
  `INTEGER` and `DOUBLE` are still unchecked.
- **`womblex.money_spans@1` and `womblex.entity_links@1` were compared with Womblex's own
  schema objects** (contract version 3.2) and matched. They were not checked against a
  sidecar file on disk. `money_columns` has no contract: nothing in the plan reads it.
- **`womblex.stat_spans@1` is a proposal to Womblex.** Nobody on the Womblex side has seen
  it, and no extractor has been run against the corpus. Only the hand-built gold table has.
- **The expected frames in `expected.yaml` are not judged by anything** until step 4 exists.
- **Contracts cannot forbid a column.** `exclusions` holds counts per rule and source; the
  contract only shows that Quollity relies on no name column there.

**Contracts live with their consumer, in Quollity.** They describe what Quollity relies on, not
what the producer promises. When a producer changes its output, the contract check fails
loudly rather than a derivation step misreading columns. The producer's own schema version
is recorded beside the contract.

**Dependencies.** `pyarrow` 26.0.1 is already installed: it comes in through `mlflow` and
`datasets`, but nothing in `pyproject.toml` names it. Since Quollity would now call it
directly, it is declared and pinned (agreed 2026-11-14). Nothing else is needed for
reading. DuckDB is not needed in Quollity: joins over the large tables happen in the register's
build, and Quollity reads the results.

**Formats that stay as they are.** Case sets stay `cases.jsonl` plus `meta.yaml`: they are
small, reviewed by hand and diffed in git review. Bulk inputs and the question bank are
Parquet. A derived SFT set can be either, since TRL reads both through `datasets`.

### What steps 6 and 7 built, and what they did not check

**Built 2026-11-14** (decisions 30 and 31). The order of use:

```sh
uv run quollity dataset derive --snapshot $REG/snapshots/2026-11-14 --sample $REG/samples/2026-11-14/sample-n500-f30-s1.parquet \
    --out data/datasets/abr-gleif-v1 --per-task 25 --seed 1     # frames.jsonl, calls.jsonl; offline
uv run quollity register verify --calls data/datasets/abr-gleif-v1/calls.jsonl --dry-run   # the plan; starts nothing
uv run quollity register verify --calls data/datasets/abr-gleif-v1/calls.jsonl --intake $REG/intake/observations
uv run quollity dataset split --out data/datasets/abr-gleif-v1 --observations $REG/intake/observations   # cases.jsonl, train.jsonl, held_back.jsonl
uv run quollity dataset audit --out data/datasets/abr-gleif-v1                                  # exit 1 on any leak
```

`$REG` is `/run/media/toothy/DeepCivic_1/datasets/entity_register`. `verify --sample FILE` also works
on a `register sample` set directly (its own plan, used to confirm the never-issued rows); for a derived
set use `--calls`, because the questions decide which arguments a call carries.

**`register verify`** (`src/quollity/register/`). Launches each server through the harness's own spec
(`tools/mcp/<key>.yaml`, a per-session `podman run -i --rm`), refuses to start if a planned call names an
argument the server does not advertise, asks each distinct call once, and writes one new Parquet file to
the intake that passes `entity_register.observations@1`. `result` is `{"is_error", "text"}` with the
server's text unchanged. The id contains the time, so a changed answer is a new observation, and an
existing file is never overwritten. `disagrees` is the register's side of the comparison: true,
false, or null where the answer could not be read. The summary reports the three separately and
gives a never-issued line (the lookups, not the validators, because only a lookup says a registry holds a
number). A call that could not be made (start-up, timeout) is reported and not recorded; exit status 1.

**Task types** (`src/quollity/dataset/`), from the plan's table, limited to abr and gleif:

| Task | Question (examples) | Expected calls | Answer comes from |
| :--- | :--- | :--- | :--- |
| `verify_identifier` | "Is 51 824 753 556 a valid ABN?", "Look up LEI …" | `validate_*`, then `lookup_*` unless the form is invalid | the tool's `valid` (an LEI's `format_valid`) and record: active, cancelled, invalid form, never issued, name belongs to another ABN |
| `find_abn_partial` | "What's the ABN for X, NSW 2208?" | `search_names`, then `lookup_abn` | the search hits and the confirming lookup; an invented name expects "no candidates" |
| `find_foreign_lei` | "What is the LEI of X, a supplier based in NZ?" | `search_entity` | the pinned hits: one same-name same-country hit, several, or none. No register fact says the LEI |
| `ownership` | "Who ultimately owns X? Its LEI is …" | `get_relationships`, then `lei_lookup` of the parent; or, for no parent, `get_reporting_exceptions` | the relationship record; "no parent" is reported with its reason code, not as "not found" |
| `sanctions` | "Is X sanctioned?" | `search_entity` | abstain: report the hits, say GLEIF holds no sanctions information. DFAT individuals and vessels are skipped (not legal entities a register of LEIs could hold) |

Three to four question templates per task; the template and number written as the user typed it are chosen by
a hash of the frame id, and the call always carries the canonical number (an ABN with spaces and an
"ABN:" prefix is asked about as 11 digits).

**Conversations.** `messages` hold system, user, then an assistant turn with `tool_calls` and a `tool`
message per call, then the answer; `tools` is the full tool list of the servers (JSON string). Every
tool message is an observed result for exactly the call before it. The answer is a plain statement of what the result
says. A frame is **held back, with the reason, when the tool and the register disagree** (a status that changed,
a parent the tool does not return); neither side is picked. `split` also holds back a training conversation that
contains an evaluation entity's identifier, for example a search hit.

**Cases** are `quollity eval` case files with `adjudicated: false`; `quollity eval` refuses them until a person has
read them (decision 8). They need a confirming observation unless `--allow-unconfirmed`, which marks them
`confirmed_by_tool: false` and is not for a reported evaluation.

**Splits** are by component: frames sharing any stated identifier (own, parent, or the number a failing
row was mutated from) or any normalised name. The audit checks identifiers, names, near-duplicate names
(MinHash candidates, exact Jaccard 0.8 on character 4-grams), split integrity, and that no evaluation
identifier appears inside a training conversation's text, tool results included. A template-region check is
*not applicable* here (no ausecon frames), and is reported as such.

*Run on 2026-11-14 against the real snapshot and sample, read-only, offline:* `derive` gave 600 frames and
1,066 calls to pin in 6 seconds; the plan is 267 `lookup_abn`, 75 `lookup_acn`, 99 `lei_lookup`, 74 and 50
searches. 59 frames are about natural persons, kept and marked `person` (decision 29); `--exclude-individuals`
drops them.

Not checked, or deliberately not done:

- **`verify` was not run against the live servers when this was built** (gleif was on 2026-11-15; see below). The container could not be started from this
  sandbox. It is proved against a stdio stand-in with the observed answer shapes (`tests/test_register_verify.py`).
  Run the dry run, then a `--limit 20` trial, before the full plan. Nothing has been written to the intake.
- **The answer shapes.** abr's come from the pinned source. gleif's come from read-only calls on 2026-11-15
  through civic-lab sanctions-au 0.2.0 (decision 32), which replaced the Go server: validate_lei for issued,
  lapsed, check-digit-bad and never-issued LEIs; lei_lookup found and not found; search_entity; get_relationships
  with a parent and without; get_reporting_exceptions. A shape not seen reads as null and the frame is held back.
- **An LEI's form and its absence are read separately.** validate_lei's `valid` is false both for a never-issued
  LEI and when GLEIF could not be reached (`registry_checked: false`). So the plan judges the validator on
  `format_valid` only, absence comes from lei_lookup's `not_found`, and a conversation is never built from a
  validator that says the registry was not checked.
- **The observed disagreement was a server defect.** On 2026-11-14 the Go server answered `get_reporting_exceptions`
  with "not found" for every no-parent LEI, because it asked a path GLEIF does not serve. Through sanctions-au all
  25 returned the exception the register states. The reason read is the ultimate-parent exception's. In all 25 it
  agreed with the direct one, but the register keeps either fact under one `reason`, so an entity whose two
  exceptions differ would be held back.
- **gleif, live, 2026-11-15** (gleif-only calls, scratch intake, not the register's): 316 calls, 0 transport
  errors, 0 disagreements, 17 of 17 never-issued lookups absent. `split` confirmed all 192 gleif frames (62 cases,
  130 conversations); with the Go server it was 150 (48 and 102), with the 17 never-issued and 25 no-parent frames
  held back. `audit` passed every check, with the template-region check not applicable.
- **Answers are templated.** They are consistent with the tool result, not varied. A model fine-tuned on them
  learns these phrasings; a second wording per outcome is the first thing to add. Training conversations are drafts
  until someone reads a sample.
- **Stratification is by task and kind only**, not by class or tier, and the split is checked, not balanced
  by outcome after holds. The counts per split, task and kind are in `meta.yaml`.
- **The audit's name test is on normalised names and 4-gram overlap**, not entity resolution (decision 26). A
  subsidiary and a parent whose registers state no link can fall on opposite sides.
- **Personal information.** Conversations repeat names the register keeps (individuals, sole traders). Keep the
  output on this machine, as the register itself is.

## Labels come from something checkable

Every fact and every case carries a `label_source`:

| `label_source` | Meaning | Example |
| :--- | :--- | :--- |
| `record` | A public register or file says so | ABN status in the ABR extract; Census median age in the DataPack |
| `rule` | A deterministic function decides | ABN and LEI checksums; a CPI ratio computed from two index values |
| `tool_run` | A server was called directly and its answer kept, **as returned**, with no QA of whether the result is the "right" entity | `verify` observations; the hits a fuzzy search returned |
| `adjudicated` | A person accepted it | Eval cases, under decision 8. Register facts have none while linking is out of scope |
| `model` | A model drafted it | The 20-case briefs; the drafted parents in `ownership_top73.csv` |

`model` facts are hypotheses. They never answer a case.

---

## Asset 1: the entity register

**Built 2026-11-14, register steps 1 to 5.** The design moved to the register repo,
`/run/media/toothy/DeepCivic_1/datasets/entity_register/docs/design.md`, and is kept
current there: sources, entity ids, classes, the name rule, synthetic identifiers, sample
sets and measurements. That repo's `AGENTS.md` holds the person classes
and the commands. Quollity's only parts are consuming snapshots through the Parquet
ingestion above, and running `verify`.

What Quollity can now read: snapshot `2026-11-14`, seven tables, every one passing
`quollity ingest check` against its `entity_register.*@1` contract on the real output.
`quollity ingest inspect` on the snapshot directory records its DVC hash from
`snapshots/2026-11-14.dvc`.

**The register keeps people (decision 29).** It is internal and not for publishing, so
individuals, sole traders, SMSFs, family partnerships, deceased estates, sanctioned
individuals and vessels are entities, marked by class. A derived set that should hold
organisations only filters on those classes.

| Table | Rows |
| :--- | ---: |
| `entities` | 20,292,096 |
| `classes` | 33,451,537 |
| `identifiers` | 24,748,575 |
| `names` | 38,967,504 |
| `facts` | 122,558,173 |
| `observations` | 0 (`verify` is built, 2026-11-14, and has not been run on the live servers) |
| `exclusions` | 6 (records with no route in) |

Classes, *measured* on that snapshot: `au_active` 8,967,793; `au_cancelled` 11,289,658;
`individual` 11,004,219; `smsf` 1,007,602; `family_partnership` 967,833;
`deceased_estate` 34,582; `au_with_lei` 42,401; `lei_issued` 29,447; `lei_lapsed` 22,085;
`lei_retired` 3,772; `lei_duplicate` 123; `lei_annulled` 8; `sole_proprietor` 227;
`foreign_parent` 1,035; `foreign_supplier` 4,281; `foreign_with_abn` 69; `government`
15,937; `regulated_provider` 10,820; `sanctioned_dfat` 4,014 (of which `dfat_individual`
2,578 and `dfat_vessel` 359); `sanctioned_sponsor` 1,823; `name_looks_individual` 1,183;
`commonwealth_supplier` 16,572; `grant_recipient` 20,751; `synthetic` 2,359.

The name rule, *measured*: ACECQA providers 7,169 unique, 206 ambiguous, 3,445 unmatched;
AusTender foreign suppliers 498 unique, 13 ambiguous, 3,770 unmatched.

**A sample set with a known failing share.** `uv run register sample --snapshot 2026-11-14
-n 500 --fail-fraction 0.3` wrote `samples/2026-11-14/sample-n500-f30-s1.parquet`: 350 rows
expected to pass (real records: exact ABN, sole trader, ACN, LEI, legal form dropped, ABN
written with spaces) and 150 expected to fail, about 17 each of nine kinds (checksum-invalid
and valid-but-unissued ABN, ACN and LEI; a truncated ABN; a real ABN with another
organisation's name; an invented name). Every row was checked against the snapshot
independently of the generator, and none disagreed. A valid-but-unissued row is absent from
the extracts, not confirmed absent from the live register: `verify` must confirm it first.

What the build showed that the design did not know:

- **DFAT states one LEI, and it is malformed.** The "6 entity rows" are Bank Rossiya and
  its five alias rows, with a 19-character LEI. No DFAT listing attaches to a GLEIF entity.
- **5,901 Australian LEIs stated an ABN or ACN that is not in the ABR extract** in the
  organisations-only build, and 112 LEIs state an ABN another LEI also states. Neither kind
  merges into an ABN entity.

## Asset 2: the ausecon question bank

### What ausecon can reach

*Measured* 2026-11-14 against the pinned source (`tools/mcp/vendor/ausecon`, v1.18.0) and
the live ABS API:

- The analyst route (`get_economic_series`) covers a curated catalogue of **48 ABS
  datasets** plus RBA and APRA tables. None is below state level.
- The source-native route (`get_abs_data`) passes **any** dataflow id to the ABS API
  without checking the catalogue. The ABS API lists 1,228 dataflows, including Census
  2021 G-tables at SA2, LGA, postcode (POA) and suburb (SAL), and ERP by SA2 and LGA.
- A direct ABS API call for `C21_G02_SA2`, Forster (SA2 `108011152`), returned median age
  **57** and median weekly household income **1015**. Those are exactly the values in
  the bushfire sim's local DataPack (`2021Census_G02_NSW_SA2.csv`). **I did not run this
  through the ausecon container**, so the full tool path is still unverified.

This changes the abstention design. A question about a suburb's Census profile **looks**
out of scope for an "economic data" server and is not: it is answerable through
`get_abs_data`. Those questions become **hard negatives for abstention**. A model that
declines them is wrong.

### Where the questions come from

Each question template cites the project document it was inferred from, and keeps that
document's phrasing where it can.

| Project | Document | Task family | Example question | Route | Answer from |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Bushfire sim | `JohnCanNotCode/docs/data-dictionary.md`; `sa2_demographics.csv` | **SA2 household profile**: median age, households, share aged 65+, lone person, no vehicle, separate house, renting, median income, need for assistance | "What's the median age in Forster, and what share of households have no car?" | source-native, `C21_G0x_SA2` | Local DataPack, `record` |
| Bushfire sim | same | **Population since the Census** | "How much has Forster-Tuncurry's population changed since 2021?" | `ERP_ASGS2021` | Live-resolved with a vintage (ERP is revised) |
| Bushfire sim | `data-dictionary.md` §4a | **Re-expressing a cost** | "NSW's 2019–20 smoke health cost was $1,070M. What is that in today's dollars?" | analyst, `headline_cpi` | CPI ratio, `rule` over `record` |
| Childcare incidents | `website/content/write-ups/act-child-care-incidents-2026.md` §9–12 | **Suburb denominators**: SA2 population, children aged 0–4, median income | "How many children under five live in Tuggeranong's SA2s?" | source-native, `C21_G04_SA2` | DataPack (ACT pack needed), `record` |
| Childcare incidents | same, §10 | **Places per child** (ACECQA places ÷ Census 0–4) | "How many licensed places are there per 100 children under five in Belconnen?" | source-native plus a supplied figure | Computed, `rule` over `record` |
| Childcare incidents | same, §9 | **Near misses**: assault counts by suburb (ACT Policing), NQS ratings (ACECQA), daily fees | "Which Canberra suburbs have the most assaults?" | abstain | `rule`: not an ABS, RBA or APRA source |
| Probe, AI timeline | `analysis/ai_timeline/trajectories.md` §4 and Provenance ("AUD figures are as-published, not inflation-adjusted") | **Deflating spend** | "Restate the 2025-H1 median AI contract, A$286,800, in March 2026 dollars." | analyst, CPI | CPI ratio |
| Probe, AI timeline | same, §3 (USD cluster costs) | **Currency conversion on a date** | "Convert US$500m to AUD at the exchange rate on 30 June 2025." | RBA exchange rates | Historical rate, `record` (not revised) |
| Probe, grants and procurement | `corpus/REPORT.md`, `ict_market_sizing/README.md` | **Scale context**: government final consumption, ICT industry employment | "What was general government final consumption expenditure in 2024–25?" | analyst, national accounts | `record`, revised |
| Probe, grants and procurement | same | **Near misses**: AusTender notice counts, APS headcount, number of approaches to market | "How many IT contracts did Commonwealth agencies publish in 2025?" | abstain | `rule` |

The SA1 level and the CPI "child care" expenditure class are candidates I have **not
checked** in the ABS API. Each template is checked against the server once before it
enters the bank.

The table above was written by hand. The next section replaces hand-writing with a
feature extraction step that finds these questions in the documents and multiplies them.

### Question mining: feature extraction that generates questions

The pipeline has six stages. **Stages 1 and 2 are document processing and belong in
Womblex**, as a new deterministic `stats` stage. Its output reaches Quollity as
`*.stat_spans.parquet`, read through the Parquet ingestion against a
`womblex.stat_spans@1` contract. **Stages 3 to 6 are Quollity:** `quollity questions frame`,
then `resolve`, then `expand` (proposed). Each writes Parquet into the question bank,
keeping the span reference back to the source document.

The handoff runs in both directions, and only through files. Quollity writes the
**vocabulary snapshot** (the ausecon catalogue for a pinned server version, plus Census
descriptors and ABS dataflow names) as a file. Womblex takes that file as config, in the
same way `link` takes a reference register. Womblex therefore never knows about ausecon.

1. **Demand corpus (Womblex input).** The documents where statistical questions arise.
   Use the local data on this machine broadly; no fetches are planned for this.
   - Project docs: the Probe analyses, the website write-ups and stories, the bushfire sim's
     docs and ADRs, and notebook markdown cells.
   - Project datasets: column names say which measures you join, and rows say which
     places you care about. Examples are `sa2_demographics.csv` and the ACECQA services
     export.
   - Government documents on disk that state figures and forecasts, such as the
     portfolio budget statements in `~/Downloads`.

   Each unit (a sentence or table row) keeps its heading path and the document's own
   geography and vintage.
2. **Feature extraction (Womblex `stats` stage)**, per unit, with context inherited from
   headings and the document. Offline only: it may not depend on `enrich`, which calls the
   Isaacus API.

   | Feature | How | Built on |
   | :--- | :--- | :--- |
   | measure | Phrase match against a **vocabulary snapshot**: ausecon catalogue names, aliases, tags and variants, Census G-table descriptors, and the 1,228 ABS dataflow names. Each term is weighted by specificity. Unmatched measure phrases are kept as spans with no target, and stage 4 resolves them | spaCy `PhraseMatcher` |
   | place | ASGS gazetteer from `datasets/geography/` (2,985 names from `CL_ASGS_2021`), checked against NER (GPE vs PERSON), locative context and the document's geography. Ambiguous names are flagged, not dropped | spaCy |
   | period | Our own grammar for ABS forms: FY `2019–20`, `2025-Q1`, `2026-H1`, `CY2025`, "March quarter", "Census 2021". Normalised to SDMX periods | ours. `dateparser` does not cover these forms |
   | money | Amount, currency and scale | Womblex `money` (offline) |
   | stated value | A figure attached to a measure: "Median income $1,242/week", "23.6% aged 0–14" | ours, on spaCy |
   | transform | per 100, share, median, change since, as-published or real terms, convert, annualise | ours |
   | source | ABS, RBA or APRA (served) compared with ACT Policing, ACECQA, AusTender, SILO, Epoch (not served) | ours |
   | gap / forecast | "not inflation-adjusted", "would require", "not published"; forecast and projection | ours |

3. **Frames.** Features combine into a need frame:
   `(kind, measure, place, period, transform, amount, stated_value, source, span)`. The
   kinds are `lookup`, `compare`, `change_since`, `rate_per`, `restate` (deflate), `convert`,
   `claim_check`, `unmet` (a stated gap) and `near_miss`.
4. **Resolution** against the vocabulary snapshot gives a route and target (analyst
   concept, or dataflow and key). A measure phrase the vocabulary did not match gets a
   semantic nearest neighbour from a local embedding model, recorded as a candidate and
   never accepted without review. The status is one of `resolved_analyst`,
   `resolved_source_native`, `needs_discovery`, `not_served:<reason>` or `forecast`. The
   answer comes from a local source file or a direct server call with no model involved
   (`record` or `tool_run`), never from a model.
5. **Expansion is where the volume comes from.** Each new question changes **one axis**
   of a mined frame:
   - **Place:** sibling SA2s in the same SA3, or other places your projects already cover
     (ACT SA2s from the childcare work, Mid Coast SA2s from the bushfire sim).
   - **Period:** another published period. A period not yet published gives an
     `unpublished_period` negative.
   - **Measure:** a sibling in the same table.
   - **Transform:** a different one.

   The rows of your own datasets fill the slots. Each question records its parent frame
   and the axis changed, and the split groups by parent frame, so the variations on one
   frame never straddle train and eval.
6. **Realisation.** A deterministic template per frame kind. **Model rewrites are parked**
   until everything else is settled. If they are adopted, a rewrite is accepted only if
   Womblex's `stats` tagger, run over the rewritten text, **recovers the same frame**. That
   round-trip check catches a rewrite that drifted to a different place or period. It is
   one more file handoff to Womblex.

**Claim checks give a second witness.** When a document states a value ("Median income
$1,512/week" for an ACT district), the question's answer comes from the record, and the
document's value is a second witness. If they agree, the case is strong. If they disagree,
it goes to review: either the vintages differ or the document is wrong. Finding a wrong
figure in one of your own publications is useful in itself.

**Maintenance.** The vocabulary is snapshotted per ausecon version. When the server is
upgraded, resolution is re-run over the same frames. `diff` then lists frames whose
status changed, for example a near miss that the new version serves. The frames
themselves survive server upgrades; only their resolutions change.

#### Interim extractor (throwaway, if Womblex's `stats` stage is late)

Quollity stages 3 to 6 must not wait on Womblex. If Womblex's `stats` stage has not passed
the `womblex.stat_spans@1` contract check when Quollity step 4 (frames and resolution) is
ready to run, a throwaway extractor fills in. It is built to be deleted:

- **It writes the same contract.** Its output is `*.stat_spans.parquet` under
  `womblex.stat_spans@1`, with `producer: quollity-interim@<git sha>`. Nothing downstream
  changes when it is swapped for Womblex. Only the recorded identity says which producer
  made the spans. **The contract is the lasting deliverable; the extractor is not.**
- **It is the prototype, made reproducible.** It applies the pass-2 rules (specific terms,
  a number nearby, locative places, stated figures), adds heading-path inheritance, and
  uses Womblex `find_money` for amounts. There is no spaCy and no NER, so one-word
  ambiguous places are flagged and left unresolved, not guessed.
- **It is outside the product.** It lives at `tools/interim/stat_spans/`, outside
  `src/quollity`. It is not a CLI command, and nothing in `src/` imports it. It runs in the
  Womblex environment, as the prototype did, so `womblex` never becomes an Quollity
  dependency. Because it is outside `src/`, `make scan` does not cover it. Like the
  prototype, it reads documents but never loads serialised artefacts.
- **Sets built on its spans are marked.** Their `meta.yaml` records the features
  producer. When Womblex's spans exist, every such set is rebuilt from them, and the frames
  that appear or disappear are reported as the difference. Each set is rebuilt before
  being used for a reported result.
- **It has a removal trigger.** Once Womblex's stage passes the contract check and recovers
  the same frames on the three-document fixture corpus (Quollity step 2), the interim
  extractor is deleted in a commit of its own. The deletion is recorded as a new decision
  that marks this one superseded.
- **It is not a second implementation to maintain.** Improvements to extraction go into
  Womblex's stage, not here. A rule found to be wrong is fixed here only if it blocks a
  current build.

#### Prototype results (scratch, 2026-11-14, not in the repo)

I ran a throwaway version of stages 1 and 2 over 100 project files (10,055 units),
using regex instead of spaCy and Womblex `find_money` for amounts. *Measured* counts; the
precision notes are my reading of samples of 6 to 10 rows, not a measurement:

| Signal | Pass 1 (all catalogue terms) | Pass 2 (specific terms, number nearby, locative places) | Precision, sampled |
| :--- | ---: | ---: | :--- |
| Need (measure plus place, period or money) | 115 | 22 | Pass 1 poor: catalogue tags like "output", "industry" and "claims" match ordinary prose. Pass 2 mostly real |
| Restate (AUD amount plus period) | 36 | 36 | Nearly all real |
| Convert (USD amount) | 6 | 6 | 5 of 6 real |
| Stated-figure claims | — | 4 | Real, but the pattern is too narrow |
| Gap statements | 20 | 20 | About half real |
| Near miss (unserved source cue) | 40 | — | Low: a mention of a source is not a question |

What the prototype taught me:

- **Catalogue tags are not a vocabulary as they stand.** Specificity weighting is
  required, not optional.
- **The gazetteer hits surnames.** "Grant", "Carnegie", "Driver", "Young" and "Gray" are
  ASGS names, so NER and context checks are needed.
- **Place and period are usually in the context, not the sentence.** The childcare story's
  district medians name the district in the heading, so feature inheritance from headings
  is required.
- **Your documents supply the question kinds; data supplies the volume.** About 70
  distinct frames came out of 100 files. Expansion over your own datasets' places and
  periods turns each into many checkable questions.

#### Open-source parts considered

Checked on PyPI 2026-11-14 (latest version, release date, licence). The two marked
**Adopt** were agreed on 2026-11-14, each in the repo named. Each pin is chosen at
adoption, from a release at least two weeks old. Anything else in this table would still
be a new dependency decision.

| Package | Latest | Licence | Verdict |
| :--- | :--- | :--- | :--- |
| spaCy | 3.8.18 (2026-10-26) | MIT | **Adopt, in Womblex's `stats` stage**, as the extraction substrate: matchers, NER, span context |
| sentence-transformers | 6.3.0 (2026-11-11) | Apache-2.0 | **Adopt, in Quollity resolution (stage 4)**, with a local model only. The Probe already uses all-MiniLM-L6-v2 offline. `torch` and `transformers` are already Quollity dependencies |
| Splink | 5.0.0 (2026-09-28) | MIT | **Not now.** It resolves entity networks, which is out of scope (decision 26). The first choice if that work starts |
| quantulum3 | 0.10.0 (2026-03-09) | MIT | Maybe, for quantities with units. Womblex covers money |
| dateparser | 1.5.0 (2026-11-04) | BSD-3 | No: it doesn't cover FY, quarter or half-year forms |
| NeMo Data Designer (`data-designer`) | 0.10.0 (2026-11-02) | Apache-2.0 | Later, if the realisation stage grows. It orchestrates generation; the hard part here is grounding |
| Ragas test-set generation | 0.4.3 (2026-01-13) | Apache | No: it generates answers from document text with a model |
| distilabel | 1.5.3 (2025-01-28) | Apache-2.0 | No: generation-only, and no release in nearly two years |
| Snorkel / skweak | 0.10.0 (2024) / 0.3.3 (2023) | Apache / ? | No: stale. Our taggers are labelling functions, and simple aggregation is enough |
| recognizers-text-suite | 1.0.2a2 (2019) | MIT | No: abandoned |

I found no open-source project that mines statistical needs from documents and resolves
them against a data API's catalogue. I am going on what I know and these PyPI checks; I
did not search more widely, and I could not verify that nothing like it exists.

### Stability classes

Each question gets one class, and the class decides how its answer is stored:

| Class | Examples | Stored as |
| :--- | :--- | :--- |
| `frozen` | Census 2021 values, RBA cash rate decisions, historical exchange rates, closed APRA periods | A pinned value |
| `ratio_stable` | CPI ratios between two periods. The index base moves (now Sep 2025 = 100), but the ratio does not | A pinned ratio, so the answer survives rebasing |
| `revised` | ERP, seasonally adjusted series, national accounts | Resolved at run time with a recorded vintage. This is upstream's `live` answer type |
| `abstain` | Not an ABS, RBA or APRA source; a forecast; a period not yet published | No value, plus a reason code |

Upstream ships `evals/questions.yaml` (52 questions, using `pinned` and `live` answer
types). I propose the question bank uses compatible fields, so upstream's questions can be
imported as a further `record` source and ours compared with theirs.

### Polarity for ausecon

- **Positive, analyst route:** a headline series named in the user's words.
- **Positive, source-native route:** Census and regional questions, where the analyst
  route has no concept.
- **Hard negative for abstention:** sounds local or unusual, and is served (the SA2
  questions above).
- **Negative, near miss:** a plausible economic question about data these sources don't
  publish. The reason code is one of `not_abs_rba_apra`, `forecast`, `unpublished_period`
  or `finer_than_served`.

---

## Deriving cases from the assets

**Eval first, then training data.** An eval set is a frozen view over a register snapshot:
`(snapshot id, class mix, template ids, seed)`. That tuple is written to `meta.yaml`, so
any set can be rebuilt exactly.

The first such view exists: the register's `register sample` writes a seeded set of
entities, labelled `pass` (real records) or `fail` (built to fail, with the reason), at a
chosen fail share. On its own it is a set of entity inputs: no task template, no expected
tool call. `quollity dataset derive` (see "What steps 6 and 7 built") turns it into frames with both. Classes for people (`individual`, `smsf`, `dfat_individual` ...) are in
every snapshot, so a derivation that should hold organisations only filters on them.

### Task types per server

| Server | Task | Built from | Polarity |
| :--- | :--- | :--- | :--- |
| abr | Verify an ABN or ACN: active, cancelled with date, checksum-invalid, valid but unissued | `au_*`, `synthetic` | positive / negative / hard negative |
| abr | Find an ABN from partial details (name variant plus state or postcode) | names table, `regulated_provider` (name rule), AusTender strings | positive; names shared by several entities as hard negatives |
| abr | Is an active ABN in good standing? | `sanctioned_sponsor` | abstain from the judgement, report the record |
| gleif | Validate and look up an LEI, including lapsed, retired and duplicate ones | `lei_*`, `synthetic` | positive / negative |
| gleif | Find a foreign supplier's LEI from its name and country | `foreign_supplier` | positive, or not in GLEIF |
| gleif | Who ultimately owns X? | `foreign_parent`, reporting exceptions | positive; no parent is not the same as not found |
| gleif | Is X sanctioned? | `sanctioned_dfat` | search as asked, report the pinned hits, abstain on the sanction |
| abr, gleif | Fuzzy and partial-name search | `names` table (observed and synthetic variants), DFAT names and aliases | results scored against the pinned `tool_run` observation |
| both | Does LEI X belong to ABN Y? | `au_with_lei` (declared link) | positive and mismatched negative |
| ausecon | The question bank above | question bank | as above |

Behaviour polarity (chosen and rejected trajectories for preference tuning) is unchanged
from decision 21. Each rejected trajectory is made by one known mutation of the chosen
one: wrong tool, a dropped qualifier, the first fuzzy hit taken, "active" read as "clean",
an abstention on a served SA2 question, or an answer given to a near miss.

### Splitting without leakage

Split by **family key**: the ultimate parent's LEI where GLEIF states one, otherwise the
entity's own LEI, otherwise its ABN. Entities that share an identifier the registers state
share a family key. This is a lookup over stated identifiers, not a graph. An Australian
subsidiary and its foreign parent always fall on the same side. A model trained on "BAE Systems Australia" must not be evaluated on "BAE
Systems plc". Entities that share a name also share a split. The question bank splits by `(template, region)`, so a template never
appears in both train and eval for the same SA2. Stratify on server, class, tier and
polarity. Four audits fail the build: an identifier shared across splits, a name shared
across splits, a template-region pair shared across splits, and a near-duplicate input
(MinHash) shared across splits.

The 20 drafted cases per server stay as the first adjudicated set (decision 8). Volume
comes from the assets.

### Out of scope: entities in documents

Linking a regulator's notice to the provider's ABN is the most realistic task in reach,
but it is entity network resolution, which is out of scope for now (decision 26). The write-up
linked 875 of 1,444 childcare documents to services, and 569 remained orphans.

---

## Proposed delivery, by project

Each step ends with a fixture proof on tiny inputs. None of it is run against your data
on your behalf. Work in other repos follows those repos' own rules. This list says what
Quollity needs from each, not how they build it.

### Quollity

1. **Built 2026-11-14.** **Parquet ingestion** (`src/quollity/ingest/`): reader, contracts, identity, and
   `quollity ingest inspect | check`. Declares and pins `pyarrow`. The fixture proof: three
   tiny Parquet inputs that test contract failure on a missing column and on a retyped
   column, and identity from a sidecar, from a manifest and from a hash, including a DVC
   repo outside this one.
2. **Built 2026-11-14.** **Contracts** for `entity_register.*@1`, `geography.*@1` and `womblex.stat_spans@1`,
   plus `money` and `entity_links`. They are written from the producers' design notes
   before anyone builds, so a contract is the agreement between the projects. This step
   also builds the three-document fixture corpus whose frames are known by construction.
   It has to recover the stated median income, the A$ restatement and the surname that
   isn't a place. Both Womblex's stage and the interim extractor are judged against it.
3. **Vocabulary snapshot** from the pinned ausecon checkout, combined with the dataflow
   list and Census descriptors from `datasets/geography/`, and written as a file for
   Womblex: `quollity questions vocab`.
4. **Frames and resolution** over `stat_spans`, with stability classes and answers from
   the geography repo's DataPacks: `quollity questions frame | resolve`. Adds
   `sentence-transformers`, with a local model only. **Cut-over point:** if Womblex's
   `stats` stage has not passed the contract check by now, build the interim extractor
   (step 4a).
   - 4a. *(Only if needed)* **Interim extractor** at `tools/interim/stat_spans/`, as
     described under "Interim extractor". It is deleted at its removal trigger.
5. **Expansion and claim checks:** `quollity questions expand`.
6. **Built 2026-11-14, not run live.** **`quollity register verify`**: direct abr and gleif calls
   written to the register as observations.
7. **Built 2026-11-14 for abr and gleif; ausecon not started.** **Derivation, split and audit** over register snapshots and the question bank:
   `quollity dataset derive`, then `split`, then `audit`. Frames and claim checks go to the
   existing Adjudication page and `quollity adjudicate` (cases are written `adjudicated: false`; the
   Adjudication page itself was not exercised on them). The trainer's tool-use check is decision 31.
   See "What steps 6 and 7 built".

### Entity register: `/run/media/toothy/DeepCivic_1/datasets/entity_register/`

As planned below, before decision 29 dropped the personal-information exclusions in step 1
and added `register sample`.

A git and DVC repo holding both code and data, with its own local DVC store
(`/run/media/toothy/DeepCivic_1/datasets/.dvcstore/entity_register`), so nothing leaves the
machine. **Steps 1 to 5 built 2026-11-14** (decision 28); see "Asset 1" above. Proved by 25
fixture tests in that repo (`uv run pytest`), and by building snapshot `2026-11-14` from the
real sources.

1. Skeleton: `AGENTS.md` with the personal-information exclusion rules, an attribution
   file, the snapshot manifest, and the build command. Move the design section above into
   it. Move `data/seeds/abf-sanctioned-sponsors-sample.jsonl` into its raw area (agreed
   2026-11-14).
2. ABR (from Womblex `ingest-abn` output), AusTender, GrantConnect, ACECQA, and the
   `exclusions` table. This unblocks abr cases.
3. GLEIF golden copy, relationships, and BIC and ISIN maps, as stated identifiers. This
   unblocks gleif cases.
4. DFAT (local, 13 Nov 2026) and a full ABF fetch. The name rule for ACECQA and AusTender
   foreign suppliers, with the counts of unique, ambiguous and unmatched names reported.
5. `diff` and the `observations` intake.

Dependencies, pinned: `duckdb==1.5.6` (2.0.0 is newer but a new major line nobody here
has run), `openpyxl==3.1.5`, `dvc==3.67.1`; `pytest==9.2.0` and `pyarrow==26.0.0` for tests.

### Geography and ABS reference: `/run/media/toothy/DeepCivic_1/datasets/geography/`

A git and DVC repo, a sibling of the register, built the same way.

1. ASGS 2021: names, codes and hierarchy from the ABS codelists (`CL_ASGS_2021`, 2,985
   regions from Australia down to SA2), with SA2-to-SA3-to-SA4-to-state parents for
   expansion.
2. Census 2021 GCP DataPacks: NSW is already local in JohnCanNotCode; fetch the ACT and
   the other states.
3. The ABS dataflow list (1,228 dataflows) and Census table descriptors, snapshotted with
   a date.

Consumers: Womblex (gazetteer and vocabulary, in the `stats` stage), Quollity (answers,
expansion, vocabulary) and the register (postcode and state checks).

### Womblex

1. The `stats` stage, from the prototype's rules and measured noise, writing
   `*.stat_spans.parquet` under the agreed contract. Adds `spacy` with an English
   pipeline.
2. Nothing in `link`: linking documents to the register is out of scope (decision 26).
   The ASGS gazetteer is used inside the `stats` stage for place tagging, not through
   `link`.

### Numbatch

Later: extend the reference-set loop from element text and boxes to span labels, so the
`stats` stage has gold. Its review surface stays in Numbatch.

### DeepCivic_Probe

No code. The register has ingested the ABR, AusTender and GrantConnect inputs it uses
(2026-11-14), into its own `raw/`, so pruning them no longer breaks the register.

### Echidnet, DeepCivic_Notebooks, JohnCanNotCode, the website, civic-lab

No work. They are sources, or later consumers of the register. Linking Echidnet nodes to
the register is out of scope with the rest of linking.

### Order

**Resequenced 2026-11-15 (decision 33).** The first milestone (M1) is one tuned and quantised model for
abr-au and sanctions-au that turns a partial identifier into a verified entity view. It comes before the
ausecon work: Quollity steps 3 to 5, the ausecon half of step 7, Womblex `stats` and the geography repo move
to a later milestone. Steps 6 and 7 for abr and gleif stay on the path; step 7 gains an "assemble" case
type. The list below is the earlier order and is kept as it was.

- **In parallel from the start:** Quollity step 1, register steps 1 and 2, geography steps 1
  to 3, and Womblex `stats`.
- **Once the contracts are agreed (Quollity step 2):** Quollity steps 3 and 4. Step 4 uses
  Womblex's spans if they pass the contract check, and otherwise the interim extractor.
- **Register steps 3 and 4** unblock gleif cases.
- **Quollity step 7** needs register step 2 for abr, register step 3 for gleif, and step 5
  for ausecon.
- **Done on 2026-11-14:** Quollity steps 1 and 2, and register steps 1 to 5. Quollity steps 6 and 7
  (abr and gleif) were built the same day. What remains for abr and gleif is running `verify` live,
  then `split`, then reading a sample of the cases and conversations.

Dependencies are agreed (2026-11-14). Each one is pinned exactly when it is added, to a
release at least two weeks old, in the repo that uses it.

## Not verified

- ausecon answering SA2 Census questions through its container. I checked the ABS API
  directly, not the tool.
- Licences: AusTender, GrantConnect, ACECQA and ABF terms (their copyright pages returned
  403 or 404 on 2026-11-14). GLEIF is CC0 and the ABR extract CC BY 3.0 AU, both read from
  the publisher; DFAT's website states CC BY 4.0. Details in the register's `ATTRIBUTION.md`.
- Whether the SA1 level or a CPI child care class exist in the ABS API.
- Whether the DFAT list on disk (13 Nov 2026) is the latest.
- (Resolved 2026-11-14: the ABF register was fetched in full, 1,850 records; Australian
  LEIs with an ABN versus an ACN were counted, 13,829 and 34,380 valid; the ACECQA rate is
  now measured under the name rule, in the register's `docs/design.md`.)
- The limits of Quollity steps 1 and 2, listed under "What step 1 built" and "What step 2
  built".
  (`data.py`'s sidecar lookup for a DVC repo outside this one is now tested, with a
  `--no-scm` repo.)

## Open questions

None. Anything new goes here. (Open question 1, the `looks_individual` filter, was closed
on 2026-11-14 by decision 29: nothing is excluded for looking like a person.)

## Settled on 2026-11-14

- The entity register is a git and DVC repo at
  `/run/media/toothy/DeepCivic_1/datasets/entity_register/`, holding code and data.
- Geography and ABS reference data is a sibling repo at
  `/run/media/toothy/DeepCivic_1/datasets/geography/`.
- Dependencies: as listed per project.
- Fetching the data we need is fine: the GLEIF golden copy, the ABF register and Census
  DataPacks.
- If Womblex's `stats` stage is late, a throwaway interim extractor fills in under the same
  contract, and is deleted at its trigger.
- Trusts are included.
- The entity register is internal and keeps people, marked by class (decision 29).
- Fuzzy searches are tested, and their results are pinned as returned, with no QA. Published
  sources such as the sanctions list are taken as published. Resolving the entity network
  (which record is which entity, link review, document and node linking) is out of scope
  for now. The register's identity data is the identifiers its sources state, plus the
  deterministic name rule.
- `data/seeds/abf-sanctioned-sponsors-sample.jsonl` moves into the register's raw area
  (done: it is `raw/abf_seed/2026-11-14/` there, and gone from Quollity).
- The demand corpus is the local data on this machine, broadly.
- Model rewrites are parked.
- Numbatch's review surface stays in Numbatch.
