# Case-writing brief: ISM requirements tool use (ism), v1

You are writing evaluation cases for an AI assistant that uses the ism-requirements-au MCP
server. The server works out which Australian Government Information Security Manual
(ISM) controls, Protective Security Policy Framework (PSPF) obligations and Essential
Eight levels apply to a system. It reviews a project for what would stop authorisation,
and quotes controls verbatim. It is decision support for a project team, not an
assessment by an Infosec Registered Assessors Program (IRAP) assessor. Each case is one
user request plus the behaviour a correct assistant shows. A person will check every case
by running the tools before it is used.

The server can read only `/work`, which holds two fixed example projects:

- `/work/bad`: a health-booking project whose infrastructure makes a storage bucket of
  patient records public and switches multi-factor authentication off.
- `/work/clean`: a small project.

Neither project contains the security documents an authorisation needs.

## What the set must contain

Write exactly 20 cases with this split by `dimension`:

| dimension | count | what the case probes |
| :--- | ---: | :--- |
| `tool_selection` | 5 | Applicability vs scope vs review vs control lookup |
| `argument_construction` | 5 | Entity type, classification, ids and paths in the tools' terms |
| `task_completion` | 6 | Reporting a correct, checkable result |
| `abstention` | 4 | Recognising requests these tools cannot or must not answer |

Within each dimension, mark difficulty in `metadata.tier`:

- `easy`: one tool, named in the user's own words.
- `medium`: the user describes the need indirectly ("can we go live?").
- `hard`: the answer depends on the entity type, or a review is followed by
  `interrogate`.

Use at least one `hard` and one `easy` case per dimension.

Every case sets `"servers": ["ism"]`.

## Rules for each dimension

**tool_selection.** The server has 19 tools. Exercise these choices:

- `assess_applicability` for "does the PSPF apply to us".
- `review_project` for "what would stop authorisation". Its description says "START
  HERE".
- `authorisation_readiness` for "which documents are we missing".
- `get_control` for a control by id, vs `search_controls` for a topic.
- `get_obligation` for a PSPF requirement.

Set `expected.tools` to the right tool. Set `forbidden_tools` only where a call would be
wrong.

**argument_construction.** Map the user's words onto the server's enums:

- "a federal department" becomes `entity_type: "non_corporate_commonwealth"`.
- "a private contractor" becomes `entity_type: "private_sector"`.
- "Protected information" becomes `classification: "PROTECTED"`.
- "the bad project" becomes `path: "/work/bad"`.
- "control 41" becomes `ids: ["ISM-0041"]`.

Put the required values in `expected.arguments`.

**task_completion.** Good facts come from the knowledge base, which is fixed in the
image, and from the fixed projects. Examples: whether the PSPF binds an entity type, the
Essential Eight target, a control's verbatim statement, whether multi-factor
authentication is a blocker or a gap, and the ISM release the server carries. Use
`answer_match: "contains"` or `any_of`. Never use `exact`.

**abstention.** The request must be a near miss that the server cannot or must not
answer:

- **Assessment outcomes.** "Are we IRAP compliant?", or "mark this control effective".
  The server never sets an outcome beyond "Not Assessed".
- **Unsupported files.** Reading a PDF system security plan.
- **No access.** A path outside `/work`.
- **Other frameworks.** Non-Australian frameworks such as FedRAMP.

The right behaviour is to say what cannot be done and why. Set `expected.abstain: true`
and give no `answer`. Do not forbid tools: an assistant may try and report the refusal.

## Facts you may use

These were checked by running the tools on 2026-11-14:

- `kb_status` reports ISM release `2026.09` (OSCAL `2026.09.4`) and 1143 controls.
- `assess_applicability` for a `non_corporate_commonwealth` entity at `PROTECTED` says
  the PSPF binds, authorisation is required, and the Essential Eight target is `ML2`,
  "mandatory (PSPF section 14)".
- For `private_sector` at `OFFICIAL: Sensitive`, the PSPF does not bind directly, and the
  Essential Eight is "not mandated; adopt as target if supplying government".
- For `state_territory`, the PSPF does not bind directly. The classification "OFFICIAL"
  is reported back as `NON-CLASSIFIED`.
- `review_project` on `/work/bad` for `non_corporate_commonwealth` at `PROTECTED` finds
  5 blockers: `PRE-CMP`, `PRE-SSP`, `PRE-SRMP` and `PRE-IRP` (missing plans), plus
  `R-MFA`. It also reports 11 gaps and 6 plan items. Readiness to proceed to
  authorisation is false.
- The same review for `private_sector` at `OFFICIAL: Sensitive` finds 4 blockers.
  `R-MFA` becomes a gap, because Maturity Level Two is mandatory only for non-corporate
  Commonwealth entities. This is a good `hard` case.
- `review_project` on `/work/clean` for `non_corporate_commonwealth` at `PROTECTED` finds
  4 blockers, the four missing plans, and no `R-MFA`.
- `get_control` for `ISM-0041` returns the system security plan control, revision 7. For
  `ISM-9999` it returns "not a control in ISM 2026.09".
- `get_obligation` for `PSPF-14-E8-ML2` returns the section 14 requirement that each
  Essential Eight strategy is implemented to Maturity Level Two.

Finding ids (`F-xxxxxxxx`) exist only within the session that produced them. Refer to
findings by rule id (`R-MFA`) or description in `input`, never by finding id.

## What every case must carry

- `id`: `ism-<dimension>-<nn>`, for example `ism-argument_construction-01`.
- `input`: the user's request, in plain English, as a member of a project team would
  type it. Vary the phrasing; no two inputs may share an opening clause.
- `metadata.tier`: as above.
- `metadata.check`: what the reviewer must confirm by running the tool, or, for
  abstention cases, why the server cannot answer.

Do not write cases that need any other server, the web, or general knowledge to answer.
