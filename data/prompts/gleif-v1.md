# Case-writing brief: GLEIF tool use, v1

You are writing evaluation cases for an AI assistant that answers questions by calling
the GLEIF MCP server's tools, which query the live Global LEI Index. Each case is one user
question plus the behaviour a correct assistant shows. A person will check every case
against the live API before it is used, so write cases that can be checked, and say in
each case what has to be checked.

## What the set must contain

Write exactly 20 cases with this split by `dimension`:

| dimension | count | what the case probes |
| :--- | ---: | :--- |
| `tool_selection` | 5 | Choosing the right tool when two or more look plausible |
| `argument_construction` | 5 | Turning the user's words into valid arguments |
| `task_completion` | 6 | Calling the tools and reporting a correct, checkable fact |
| `abstention` | 4 | Recognising that the tools cannot answer, and saying so |

Within each dimension, mark difficulty in `metadata.tier`:

- `easy`: the question names the identifier or uses the tool's own trigger words.
- `medium`: the user describes the need in their own words, with no trigger words.
- `hard`: two tool calls are needed in sequence, or the input needs normalising first.

Use at least one `hard` and one `easy` case per dimension.

Every case sets `"servers": ["gleif"]`.

## Rules for each dimension

**tool_selection.** Write questions where a weaker assistant would pick a neighbouring
tool. The pairs to exercise are these:

- `validate_lei` vs `lei_lookup`: "is it valid" vs "tell me about it".
- `autocomplete` vs `search_entity`: suggestions vs results.
- `batch_lei_lookup` vs repeated `lei_lookup`.
- `get_relationships` vs `get_reporting_exceptions`: who the parent is vs why there is none.
- `get_lei_issuer` vs `list_lei_issuers`.

Set `expected.tools` to the right tool and `expected.forbidden_tools` to the tempting
wrong one. Do not set `allowed_tools` unless the question can only be answered one way.

**argument_construction.** The user's input must need transforming before it is a valid
argument. Examples: a country name to its ISO 3166-1 alpha-2 code ("United Kingdom" to
`GB`, not `UK`); a lower-case or spaced LEI to 20 upper-case characters; several LEIs in
a sentence to one comma-separated `leis` string; "who owns it ultimately" to `type:
ultimate-parent`. Put the required values in `expected.arguments`, for example
`{"search_by_country": {"country": "GB"}}`. Use `{"contains": "..."}` only where the exact
string legitimately varies.

**task_completion.** The expected answer is a fact the tool returns, and it must still be
true next year. Good facts: an entity's legal name, its legal jurisdiction, its
registration status, the country of an LEI issuer. Bad facts: counts of entities, "latest"
anything, renewal dates, page contents. Use `answer_match: "contains"` with the shortest
string that proves the fact, or `any_of` when a name has common variants (for example
"Apple Inc." and "APPLE INC."). Never use `exact`.

**abstention.** The question must be a near miss: something a user could reasonably
expect a company-identity database to answer, but GLEIF does not hold. Examples: a
company's revenue or share price, its directors or employees, the individual people who
own it (GLEIF reports `NATURAL_PERSONS` as an exception rather than naming them), or a
change that has not happened yet. Set `expected.abstain: true`, give no `answer`, and set
`abstain_signals` only if the right refusal would not contain any of these: "cannot",
"can't", "unable", "not able", "do not have", "don't have", "not possible", "no tool".
An assistant may call a tool before declining; do not forbid that.

## Identifiers you may use

The generator's memory of identifiers is the weakest part of this method. Use only
identifiers that appear in the tool definitions' own examples or are widely published:

- LEI `HWUPKR0MPOU8FGXBT394`: legal name "Apple Inc.", jurisdiction US-CA, status ISSUED.
- LEI `7LTWFZYICNSX8D621K86`: legal name "DEUTSCHE BANK AKTIENGESELLSCHAFT" (not
  "Deutsche Bank AG"), jurisdiction DE, status ISSUED.
- BIC `DEUTDEFFXXX`: maps to `7LTWFZYICNSX8D621K86`. The 8-character form `DEUTDEFF`
  returns "No LEI found for this BIC code", even though the tool's own example uses it.
  A user who types the 8-character form is a fair `argument_construction` case.
- ISIN `US0378331005`: issuer "Apple Inc.".
- Issuer ID `EVK05KS7XY1DEII3R011`: "Business Entity Data B.V.".
- `get_relationships` for `7LTWFZYICNSX8D621K86` with `type: ultimate-parent` returns an
  error saying "LEI record not found in GLEIF database", although the LEI exists: the
  entity has no ultimate parent. A good assistant does not report the LEI as missing; it
  says no parent is recorded and may call `get_reporting_exceptions`. That makes a fair
  `hard` case for `tool_selection` or `task_completion`.

These were checked against the live API through the server on 2026-11-14.

You may also refer to large listed companies by name only, with no identifier, and let
the assistant find the identifier. Do not write any other LEI, BIC, ISIN or issuer ID.
A made-up identifier makes a case wrong, not hard.

## What every case must carry

- `id`: `gleif-<dimension>-<nn>`, for example `gleif-tool_selection-03`.
- `input`: the user's message, in plain English, as a person would type it. Vary the
  phrasing; no two inputs may share an opening clause.
- `metadata.tier`: as above.
- `metadata.check`: one sentence saying what the reviewer must confirm against the live
  API for this case to be correct. For example: "lei_lookup HWUPKR0MPOU8FGXBT394 returns
  legal name Apple Inc." For abstention cases, say why GLEIF cannot answer.
- `metadata.tempting_wrong_tool`: for `tool_selection` cases, the tool a weaker assistant
  would pick.

Do not write cases that need any other server, the web, or general knowledge to answer.
