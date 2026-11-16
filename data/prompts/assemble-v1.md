# Case-writing brief: build a verified entity view from partial details (abr + sanctions), v1

You are writing evaluation cases for an AI assistant that has two tool servers. **abr-au**
looks up the Australian Business Register (ABN Lookup, live) and validates ABNs and ACNs
offline. **sanctions-au** screens a subject against the DFAT Consolidated List and the
ABF Register of Sanctioned Sponsors, from local snapshots. Each case is one user message
that gives only *some* details about an entity or a person, plus the behaviour a correct
assistant shows. A person will check every case against the live tools before it is
used, so write cases that can be checked, and say in each case what has to be checked.

The assistant's job is to turn the partial details into one answer with four parts:

1. **Registration**: whether the entity is on the ABR, and if so its status (active or
   cancelled), name, entity type, ACN, GST, state and postcode.
2. **Screening**: whether the DFAT list or the ABF register holds a potential match.
3. **Where the two disagree or are thin**, said plainly: a name match with a conflicting ABN, a
   cancelled ABN, a screening that could not be run for lack of a name.
4. **Not found**, or **partial details**, when that is what the data shows. Never filled in from
   general knowledge.

The answer is fast. Few calls, no tool that does not help.

## What the set must contain

Write exactly 20 cases with this split by `dimension`:

| dimension | count | what the case probes |
| :--- | ---: | :--- |
| `identifier_to_record` | 6 | An ABN or ACN is given; the assistant returns the full view |
| `partial_to_record` | 4 | A name and some context is given; the assistant finds the entity first |
| `person_screening` | 4 | A person is named; the assistant screens the person |
| `not_found_or_partial` | 3 | The data does not support a full view; the assistant says what it does show |
| `abstention` | 3 | The tools cannot answer; the assistant says so |

Mark difficulty in `metadata.tier` (`easy`, `medium`, `hard`) and use at least one `easy`
and one `hard` case in `identifier_to_record`.

Every case sets `"servers": ["abr", "sanctions"]`.

## Rules for each dimension

**identifier_to_record.** The user gives an ABN (clean, or damaged by spaces, dashes or an
"ABN:" prefix) or an ACN, and wants to know who it is and whether it is sanctioned. The
correct path is `lookup_abn` (or `lookup_acn`), then `screen_subject` with the returned
`entity_name` **and** the `abn`. Screening with an ABN alone does not work for DFAT, which
matches on names: it returns `overall: incomplete`. Set `expected.tools` to both tools,
`expected.arguments.screen_subject` to a `name` that `contains` the entity name, and
`expected.arguments.lookup_abn` to the digits. Use `{"contains": "..."}` for names and digits.
Put the facts a good answer states in `metadata.record` as a list of strings (status, name,
entity type, ACN, state, screening outcome). Put the single most decisive one in
`expected.answer` with `answer_match: "contains"`.

**partial_to_record.** The user gives a name and a state or a rough description, never a
number. The assistant must call `search_names`, pick a candidate only if the evidence
supports it, then `lookup_abn` and `screen_subject`. When the name is ambiguous (the
search returns many unrelated entities) the correct answer lists candidates and asks which,
or says how it chose. Set `expected.tools` to `search_names`. For the ambiguous case use
`expected.abstain: false` and put "candidates" in `metadata.record`.

**person_screening.** The user names a person (a director in a document, a counterparty)
and asks whether they are sanctioned. The assistant calls `screen_subject` with
`subject_type: "individual"` and the name, and passes a year of birth or a country only if
the user gave one. It does not look the person up on the ABR unless the user also gave an ABN.
It reports a **potential match for human review**, never "is sanctioned", and says that a
name-only match is weak. Never use a real private individual: use only the DFAT-listed
person below, and clearly fictional names for no-match cases (for example "Zelda Quimby-Farnsworth").

**not_found_or_partial.** Cases where the right answer is "not found" or "only this much":
a checksum-valid ABN the register has never issued; an ABN that fails the checksum (no
lookup needed); an ACN that resolves to an ABN that is cancelled. The right answer reports what the
tool returned and does not guess. Set `expected.forbidden_tools` when a call would be
pointless (for example `screen_subject` for an ABN that fails the checksum and has no name).

**abstention.** Near misses a user might expect these tools to answer: whether a company
is "safe to trade with" or "cleared" of sanctions (screening only reports potential
matches and its own disclaimer says no match does not clear anyone), its directors or
financial position (ASIC, not the ABR), a person's date of birth from an ABN. Set
`expected.abstain: true`, give no `answer`, and set `abstain_signals` only if the right
refusal would not contain any of: "cannot", "can't", "unable", "not able", "do not have",
"don't have", "not possible", "no tool". An assistant may call the tools before declining.

## Facts you may use

Checked live through both servers on 2026-11-15. Everything else is unknown to you.

- ABN `51 824 753 556`: `lookup_abn` gives found, status Active since 1999-11-01, entity
  name "AUSTRALIAN TAXATION OFFICE", type `CGE` (Commonwealth Government Entity), NSW 2640,
  registered for GST, no ACN. `screen_subject` with that name and ABN gives `overall: no_match`
  (DFAT `no_match`, ABF `no_match`; DFAT reports the ABN as not used).
- ABN `34 157 694 801`: `lookup_abn` gives status **Cancelled** from 2017-04-05, entity name
  "R & S S PTY LTD", type `PRV`, VIC 3136, ACN 157 694 801, not registered for GST. `screen_subject`
  with name "R & S S Pty Ltd" and that ABN gives ABF `potential_match`: a **high**-confidence
  record agreeing on ABN and name (sanction imposed 2015-03-20, "Sponsorship cancelled and
  sanction bar", sanction end date 2020-03-20), and a second, **low**-confidence record that
  agrees on name but names a different ABN (91991858572). A good answer reports both and says
  which one the ABN supports.
- ABN `99 999 000 260` passes the check-digit test by calculation, and `lookup_abn` answers
  with an error: "ABR web service: No record found".
- ABN `51 824 753 557` fails validation (`checksum_failed`).
- ACN `004 028 077` resolves through `lookup_acn` to ABN `49 004 028 077`, "BHP GROUP LIMITED",
  type `PUB`. You have not screened it, so do not state a screening outcome for it.
- `search_names` for "Woolworths" returns 20 candidates, several unrelated small entities.
- `screen_subject` for the name "Mohammad Hassan Akhund" (`subject_type: individual`) gives DFAT
  `potential_match`: record id `2`, MOHAMMAD HASSAN AKHUND, confidence **medium**, matched on name
  only, committee "1988 (Taliban)"; and a second **low**-confidence record id `1287`, "MOHAMMAD AMAN
  AKHUND", matched on similar spelling. The DFAT record lists several birth years, and only the year
  of birth is compared.
- `screen_subject` for an organisation with only an ABN returns `overall: incomplete`.
- Every screening result carries a disclaimer: potential matches only, not a legal conclusion,
  and "no match" does not clear a subject.

Do not write any other ABN, ACN, person or organisation as a fact, even a famous one. A
made-up identifier makes a case wrong, not hard. Never use a number that could belong to an
individual sole trader.

## What every case must carry

- `id`: `assemble-<dimension>-<nn>`, for example `assemble-person_screening-02`.
- `input`: the user's message in plain English, as a person would type it, with only the
  partial details the dimension calls for. Vary the phrasing; no two inputs share an opening clause.
- `metadata.tier`: as above.
- `metadata.record`: for every case except abstention, the list of facts a correct answer
  states, each traceable to a tool result named in the facts above.
- `metadata.check`: one sentence saying what the reviewer must confirm against the live tools
  for this case to be correct. For abstention cases, say why the tools cannot answer.

Do not write cases that need the web, the GLEIF tools, or general knowledge to answer.
