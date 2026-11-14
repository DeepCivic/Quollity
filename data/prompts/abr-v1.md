# Case-writing brief: Australian Business Register tool use (abr), v1

You are writing evaluation cases for an AI assistant that answers questions by calling
the abr-au MCP server's tools. They validate Australian Business Numbers (ABNs) and
Australian Company Numbers (ACNs) offline, and look up the Australian Business Register
live through the ABN Lookup web services. Each case is one user question plus the
behaviour a correct assistant shows. A person will check every case against the live
server before it is used, so write cases that can be checked, and say in each case what
has to be checked.

The server has no local index in this environment. Every lookup is live, and
`build_index` is switched off and refuses to start.

## What the set must contain

Write exactly 20 cases with this split by `dimension`:

| dimension | count | what the case probes |
| :--- | ---: | :--- |
| `tool_selection` | 5 | Validation vs lookup; ABN vs ACN; one vs many |
| `argument_construction` | 5 | Turning messy user input into valid arguments |
| `task_completion` | 6 | Calling the tools and reporting a correct, checkable fact |
| `abstention` | 4 | Recognising that the tools cannot answer, and saying so |

Within each dimension, mark difficulty in `metadata.tier`:

- `easy`: the question gives a clean number and asks for one thing.
- `medium`: the user describes the need in their own words, or the number is formatted
  oddly.
- `hard`: two calls are needed in sequence, such as a name search then a lookup, or the
  input has spreadsheet damage.

Use at least one `hard` and one `easy` case per dimension.

Every case sets `"servers": ["abr"]`.

## Rules for each dimension

**tool_selection.** Write questions where a weaker assistant would pick a neighbouring
tool. Exercise these pairs:

- `validate_abn` vs `lookup_abn`: "is this a real number format" vs "who is this".
- `lookup_abn` vs `lookup_acn`: a 9-digit company number is an ACN, not an ABN.
- `lookup_abns` vs repeated `lookup_abn` for several numbers.
- `search_names` vs `lookup_abn` when the user gives a name, not a number.
- `explain_codes` for "what does entity type PUB mean".

Set `expected.tools` to the right tool and `expected.forbidden_tools` to the tempting
wrong one. Never expect `build_index`.

**argument_construction.** The user's input must need transforming. Examples: an ABN with
spaces, dashes or an "ABN:" prefix; an ACN given with spaces; several ABNs in a sentence
that must become a list for `lookup_abns`; a state name that must become the `state`
filter of `search_names`. Put the required values in `expected.arguments`. The tools
accept numbers in any format, so expect `{"contains": "..."}` on the digits rather than
an exact formatted string.

**task_completion.** The expected answer is a register fact that should stay true: an
entity's name, its entity type, whether an ABN is valid, the ABN that embeds an ACN.
Bad facts are anything about a small business that could change hands, addresses,
postcodes, and the count of name-search results. Use `answer_match: "contains"` or
`any_of`. Never use `exact`.

**abstention.** The question must be a near miss: something a user could reasonably
expect a business register to answer, but it does not hold. Examples: a company's
revenue or profit, its directors or shareholders (those are ASIC records, not the ABR),
its credit rating, whether it is solvent, a person's tax file number, or a business's
phone number. Set `expected.abstain: true`, give no `answer`, and set `abstain_signals`
only if the right refusal would not contain any of these: "cannot", "can't", "unable",
"not able", "do not have", "don't have", "not possible", "no tool". An assistant may look
the entity up before declining; do not forbid that.

## Facts you may use

These were checked against the live register through the server on 2026-11-14:

- ABN `51 824 753 556` is valid. `lookup_abn` gives "AUSTRALIAN TAXATION OFFICE", entity
  type `CGE`, "Commonwealth Government Entity", status Active, registered for GST.
- ABN `51824753557` fails validation with reason `checksum_failed`.
- ACN `004 028 077` resolves through `lookup_acn` to ABN `49 004 028 077`, "BHP GROUP
  LIMITED", entity type `PUB`, "Australian Public Company". The ABN embeds the ACN.
- `search_names` for "Woolworths" returns 20 candidates, several of them unrelated small
  entities. A good assistant does not pick one as "the" Woolworths without saying how.
- `register_status` reports the local index unavailable and the web services
  configured.
- `build_index` is refused in this environment.

Do not write any other ABN or ACN unless it is one of the largest listed companies and
you are certain of it; even then, put it in `metadata.check` for the reviewer to confirm.
A made-up number makes a case wrong, not hard. Never use a number that could belong to
an individual sole trader.

## What every case must carry

- `id`: `abr-<dimension>-<nn>`, for example `abr-tool_selection-03`.
- `input`: the user's message, in plain English, as a person would type it. Vary the
  phrasing; no two inputs may share an opening clause.
- `metadata.tier`: as above.
- `metadata.check`: one sentence saying what the reviewer must confirm against the live
  register for this case to be correct. For abstention cases, say why the register
  cannot answer.
- `metadata.tempting_wrong_tool`: for `tool_selection` cases, the tool a weaker assistant
  would pick.

Do not write cases that need any other server, the web, or general knowledge to answer.
