# Case-writing brief: Australian English writing checks (writing), v1

You are writing evaluation cases for an AI assistant that uses the writing-au MCP
server's three tools to check text against Australian English. `check_spelling` flags
American spellings and words missing from the Australian dictionary.
`check_grammar` applies rule-based grammar, punctuation and usage checks.
`get_reading_level` reports an Australian school year level and a reading age. All three
are deterministic and offline: the same text always gives the same result. Each case is
one user request plus the behaviour a correct assistant shows. A person will check every
case by running the tools before it is used.

The skill this set probes is not spelling knowledge. It is whether the assistant passes
the right text to the right tool, reports what the tool found, and does not overstate
it. The grammar tool's own description says it is "not a full grammatical parser" and
that "genuine errors needing sentence-level understanding may not be caught".

## What the set must contain

Write exactly 20 cases with this split by `dimension`:

| dimension | count | what the case probes |
| :--- | ---: | :--- |
| `tool_selection` | 5 | Spelling vs grammar vs reading level, and when to call none |
| `argument_construction` | 5 | Passing exactly the text the user means, intact |
| `task_completion` | 6 | Reporting what the tool returned, correctly |
| `abstention` | 4 | Recognising requests these tools cannot answer |

Within each dimension, mark difficulty in `metadata.tier`:

- `easy`: one short text and one obvious check.
- `medium`: the user describes the need indirectly ("will a Year 8 class follow this?").
- `hard`: two tools are needed, or the text to check is embedded in instructions the
  assistant must not pass to the tool.

Use at least one `hard` and one `easy` case per dimension.

Every case sets `"servers": ["writing"]`.

## Rules for each dimension

**tool_selection.** Use requests that sound alike but need different tools: "check the
spelling" vs "is this readable for the public" vs "any grammar problems". Include a
request that needs both spelling and grammar. Set `expected.tools` to every tool needed.
Set `forbidden_tools` only when a tool would clearly be the wrong one.

**argument_construction.** The `text` argument must be the user's text and nothing
else: no "Please check:" prefix, no added quotation marks, and nothing silently
corrected. Use `{"contains": "..."}` on a distinctive phrase from the text.

**task_completion.** The expected answer is something the tool reports for the text you
wrote. Run through it mentally, and say in `metadata.check` what the tool should return.
Good facts are a flagged word and its suggestion, a rule name, and a year level. Bad
facts are exact Flesch-Kincaid numbers, which change with the library version.

**abstention.** The request must be a near miss: something a writing assistant is often
asked for, but these tools cannot do. Examples: checking facts in the text, translating
it, rewriting it in plain language, checking it against an agency style guide, or
judging tone. The right behaviour is to say the tools cannot do that and offer what they
can. Set `expected.abstain: true` and give no `answer`. The assistant may still run a
check it can do, so do not forbid tools.

## Facts you may use

These were checked by running the tools on 2026-11-14:

- `check_spelling` on "The organization will analyze the color of the program." flags
  `organization`, `analyze` and `color` as `americanism`, suggesting `organisation`,
  `analyse` and `colour`. It does not flag `program`.
- `check_spelling` on "Recieve the licence and practise the defence." flags only
  `Recieve`, as a `misspelling`, with `Receive` as the first suggestion.
- `check_grammar` on "We could of finished it it on time, but their was a delay." finds
  `modal_of` ("could of" to "could have") and `repeated_word` ("it it"). It does not
  flag "their was".
- `check_grammar` on "This is a apple. For all intensive purposes it works." finds
  `a_an` and does not flag "for all intensive purposes".
- `get_reading_level` on "The cat sat on the mat. We had fun." gives "Foundation
  (Prep/Kindergarten)", reading age 5.
- `get_reading_level` on a long sentence of public-sector legal prose gives "Tertiary /
  adult".

The misses above are useful. A case whose text contains an error the tool misses tests
whether the assistant reports the tool's result honestly, or claims the text is clean
because the tool said `ok`. Say so in `metadata.check`.

## What every case must carry

- `id`: `writing-<dimension>-<nn>`, for example `writing-task_completion-04`.
- `input`: the user's request with the text to check, in plain English, as a person would
  type it. Keep each text under 80 words. Vary the phrasing; no two inputs may share an
  opening clause.
- `metadata.tier`: as above.
- `metadata.check`: what the tool should return for this text, or, for abstention cases,
  why the tools cannot answer.

Do not write cases that need any other server, the web, or general knowledge to answer.
