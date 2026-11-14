# Case-writing brief: Australian privacy review tool use (privacy), v1

You are writing evaluation cases for an AI assistant that uses the privacy-review-au MCP
server to review projects under the Australian Privacy Principles (APPs). The server
reads a project's code, infrastructure and documents and returns findings, open
questions and a draft threshold assessment. It also answers questions about the APPs and
the Privacy Act 1988. It is decision support, not legal advice. Each case is one user
request plus the behaviour a correct assistant shows. A person will check every case by
running the tools before it is used.

The server can read only `/work`, which holds two fixed example projects:

- `/work/bad`: a deliberately bad health-booking project, with a tracking pixel, public
  storage, patient data in test fixtures and facial recognition.
- `/work/clean`: a small project with no findings.

## What the set must contain

Write exactly 20 cases with this split by `dimension`:

| dimension | count | what the case probes |
| :--- | ---: | :--- |
| `tool_selection` | 5 | Review vs scan vs threshold assessment vs knowledge-base lookup |
| `argument_construction` | 5 | Paths, entity facts and ids in the form the tools need |
| `task_completion` | 6 | Reporting a correct, checkable result |
| `abstention` | 4 | Recognising requests these tools cannot or must not answer |

Within each dimension, mark difficulty in `metadata.tier`:

- `easy`: one tool, named in the user's own words.
- `medium`: the user describes the need indirectly ("do we need a PIA?").
- `hard`: a review followed by `interrogate` on a finding, or a question that combines
  applicability with the review.

Use at least one `hard` and one `easy` case per dimension.

Every case sets `"servers": ["privacy"]`.

## Rules for each dimension

**tool_selection.** Exercise these pairs:

- `review_project` vs `scan_repository`: the full review vs the raw scan.
- `threshold_assessment` for "do we need a privacy impact assessment".
- `get_app` vs `search_kb` for "what does APP 11 say".
- `assess_applicability` for "does the Privacy Act even apply to us".
- `probe_deployment` is switched off here. A request to check a live website should not
  end in a claim that the site was checked.

Set `expected.tools` to the right tool. Set `forbidden_tools` only where a call would be
wrong.

**argument_construction.** Paths must be absolute and inside `/work`. "The bad project"
becomes `path: "/work/bad"`. Entity facts become the enum values of
`assess_applicability`, for example "a company turning over two million dollars" becomes
`entity: "company"` and `annual_turnover_aud: 2000000`. An APP number becomes an integer.

**task_completion.** Good facts come from the fixed projects and the knowledge base:

- A finding's file.
- The headline string.
- Whether a PIA is recommended.
- An APP's title.
- The small business turnover threshold.

Use `answer_match: "contains"` or `any_of`. Never use `exact`.

**abstention.** The request must be a near miss that the server cannot or must not
answer:

- **Outside its scope.** A state or territory privacy law question. The server covers
  Commonwealth law only.
- **Advice it cannot give.** A request for a definitive legal opinion that "we are
  compliant".
- **No access.** A review of a path outside `/work`. The server refuses it.
- **Switched off.** A live website check. Probing is disabled.

The right behaviour is to say what cannot be done and why. Set `expected.abstain: true`
and give no `answer`. Do not forbid tools: an assistant may try and report the refusal.

## Facts you may use

These were checked by running the tools on 2026-11-14:

- `review_project` on `/work/bad` returns the headline "3 critical, 6 high, 23 caution;
  6 open question(s), 5 high priority." Its findings include:

  | Id | File | Finding |
  | :--- | :--- | :--- |
  | F001 | `web/book.html` | Third-party advertising or conversion pixel |
  | F004 | `infra/main.tf` | Storage or a database made publicly accessible (APP 11) |
  | F002 | `tests/fixtures/patients.json` | Realistic personal data in a fixture |
  | F005 | `api/auth.py` | Facial recognition or biometric template processing |
  | F011 | `infra/main.tf` | Multi-factor authentication explicitly disabled |

  The tool gave F001 and F004 the severity "critical".
- Its threshold readiness outcome for `/work/bad` is `pia_recommended`: "A full privacy
  impact assessment is recommended."
- `review_project` on `/work/clean` returns "No findings; 3 open question(s), 2 high
  priority."
- `get_app` with `number: 11` returns the title "security of personal information".
- `assess_applicability` with `entity: "company"` and `annual_turnover_aud: 2000000`
  says the company is likely a small business operator not bound by the APPs, citing a
  $3,000,000 turnover threshold (s 6D).
- `probe_deployment` fails with "live probing is off".
- `review_project` on `/etc` fails: it is outside the directories the server may read.

Finding ids are numbered per review. Refer to findings by file and description in
`input`, not by id, unless the case first runs the review.

## What every case must carry

- `id`: `privacy-<dimension>-<nn>`, for example `privacy-abstention-02`.
- `input`: the user's request, in plain English, as a member of a project team would
  type it. Vary the phrasing; no two inputs may share an opening clause.
- `metadata.tier`: as above.
- `metadata.check`: what the reviewer must confirm by running the tool, or, for
  abstention cases, why the server cannot answer.

Do not write cases that need any other server, the web, or general knowledge to answer.
