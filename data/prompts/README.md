# data/prompts/

Generation briefs for `quollity generate`. Each file is sent to the generating model word for
word, ahead of the registered tool definitions and the case schema, so it is written as
instructions to that model. Notes for people go here, not in the briefs.

| Brief | Server | Cases | Status |
| :--- | :--- | ---: | :--- |
| `assemble-v1.md` | abr + sanctions | 20 | Draft by Claude, 2026-11-15 (decision 33). Not yet reviewed by the owner |
| `gleif-v1.md` | gleif | 20 | Draft by Claude, 2026-11-14. Not yet reviewed by the owner |
| `ausecon-v1.md` | ausecon | 20 | Draft by Claude, 2026-11-14. Not yet reviewed by the owner |
| `abr-v1.md` | abr | 20 | Draft by Claude, 2026-11-14. Not yet reviewed by the owner |
| `writing-v1.md` | writing | 20 | Descoped 2026-11-14 (decision 22). Kept, not in use |
| `privacy-v1.md` | privacy | 20 | Descoped 2026-11-14 (decision 22). Kept, not in use |
| `ism-v1.md` | ism | 20 | Descoped 2026-11-14 (decision 22). Kept, not in use |

Every fact a brief offers the generator was taken from a sample run of that server, in
its container, on 2026-11-14. One brief and one case set per server: the servers are
different enough that a model may need tuning for each separately, and per-server sets
let you evaluate, tune and compare them one at a time.

These are the "Route 1" method: a brief you review, then drafts you adjudicate. A brief is
small and committed to git; the case sets it produces go under `data/evalsets/` and are
DVC-tracked like any other set.

## Use

```sh
# 1. Read the brief and change it. Bump the version in the filename when you change one
#    that has already produced a set, so meta.yaml's prompt hash still names a real file.
# 2. Draft the cases. meta.yaml records the model, this file's hash and the tool digests.
uv run quollity generate --prompt data/prompts/gleif-v1.md --servers gleif --n 20 \
    --model <provider>/<model id> --out data/evalsets/gleif-v1
# 3. Structural checks, then your verdicts, then finalise.
uv run quollity adjudicate check data/evalsets/gleif-v1
uv run quollity adjudicate accept data/evalsets/gleif-v1 --reviewer <you> <ids...>
uv run quollity adjudicate finalise data/evalsets/gleif-v1 --reviewer <you>
```

`quollity eval` refuses the set until it is finalised.

## What the briefs ask for

- **A fixed split.** Five tool-selection, five argument-construction, six
  task-completion and four abstention cases per server. Each dimension has easy, medium
  and hard cases.
- **Near misses for abstention.** Each one is a question a user would plausibly put to
  that server but that its tools cannot answer. An abstention case written like this
  measures judgement, not refusal of nonsense.
- **Only checked facts.** The briefs list identifiers, codes and tool results that were
  checked by running each server on 2026-11-14, and forbid the generator from inventing
  others. Invented identifiers are the weakest point of this method.
- **Behaviour the tools get wrong.** Some briefs point at results that are wrong or easy
  to misread: gleif's misleading "not found" for an entity with no parent, and writing's
  grammar checker missing "their was". A case built on one tests whether the assistant
  reports the tool honestly.
- **A check note on every case.** Each case's `metadata.check` says what you have to
  confirm against the live API to accept it. That note is the review checklist.

## Known limits

- **Answers can go stale.** gleif, ausecon and abr query live services. The briefs ask for facts
  that should stay true, but an accepted case can still go stale. Re-check before a run
  you intend to report.
- **One model drafts the whole set.** If it misunderstands a tool, every case built on
  that tool shares the mistake. A large share of drafts with wrong or unverifiable
  answers is the signal to seed cases from real API records ("Route 3"). Route 3 needs
  new code and its own decision record.

## System prompts (`assemble-v1-system.jsonl`)

Not a brief: the pool of system prompts the assemble model is trained and evaluated under
(decision 48). `quollity dataset prompts` has the request generators write one per slot from
the brief in `src/quollity/dataset/sysprompts.py`, and a program checks each one. Slots `p*`
are for training rows, `e*` only for evaluation cases, so no training row shows an eval
prompt. Every line is kept, refusals included, with the reason; the latest passing line
of a slot is the one in use. `-cost.jsonl` logs every call. `-pilot.jsonl` is the first
run, under an earlier brief, kept for the record and not used. Read every prompt in use
before re-running `quollity dataset split --prompts`.
