# Case-writing brief: Australian economic data tool use (ausecon), v1

You are writing evaluation cases for an AI assistant that answers questions by calling
the ausecon MCP server's tools. They retrieve live data from the Australian Bureau of
Statistics (ABS), the Reserve Bank of Australia (RBA) and the Australian Prudential
Regulation Authority (APRA). Each case is one user question plus the behaviour a correct
assistant shows. A person will check every case against the live server before it is
used, so write cases that can be checked, and say in each case what has to be checked.

The server offers two ways in. The analyst route is `list_economic_concepts`, then
`get_economic_series` with a named concept. The source-native route is
`search_datasets`, `describe_dataset` or `get_abs_dataset_structure`, then
`get_abs_data`, `get_rba_table` or `get_apra_data` with native ids. The tool
descriptions prefer the analyst route for a single headline indicator. Much of what this
set probes is whether the assistant picks the right route and the right concept.

## What the set must contain

Write exactly 20 cases with this split by `dimension`:

| dimension | count | what the case probes |
| :--- | ---: | :--- |
| `tool_selection` | 5 | The analyst route vs the source-native route; discovery vs retrieval |
| `argument_construction` | 5 | Concept names, variants, date bounds and native ids |
| `task_completion` | 6 | Calling the tools and reporting a correct, checkable fact |
| `abstention` | 4 | Recognising that the tools cannot answer, and saying so |

Within each dimension, mark difficulty in `metadata.tier`:

- `easy`: the question names the indicator in the concept's own words.
- `medium`: the user describes the statistic in their own words ("cost of living",
  "what the Reserve Bank did").
- `hard`: discovery is needed first, the concept is ambiguous, or two series must be
  combined.

Use at least one `hard` and one `easy` case per dimension.

Every case sets `"servers": ["ausecon"]`.

## Rules for each dimension

**tool_selection.** Write questions where a weaker assistant would pick a neighbouring
tool. Exercise these pairs:

- `get_economic_series` vs `get_abs_data` for a headline indicator.
- `list_economic_concepts` vs `search_datasets` for discovery.
- `get_latest_observations` vs `get_economic_series` with explicit dates.
- `list_catalogue` vs the deprecated `list_rba_tables`.

Set `expected.tools` to the right tool. Set `forbidden_tools` only where a call would be
wrong, such as the deprecated alias, rather than merely slower.

**argument_construction.** The user's words must become the server's terms. Examples: "the
cash rate" to the concept `cash_rate_target`; "inflation in 2023" to `start: "2023-Q1"`,
`end: "2023-Q4"`; "the RBA's cash rate decisions table" to `table_id: "a2"`. Put only
values you are sure of in `expected.arguments`.

**task_completion.** The expected answer must stay true. Good facts are values the
source does not revise: RBA cash rate target decisions, dataset ids, and concept names.
Bad facts are the latest value of anything, CPI index levels (the index base moves), and
seasonally adjusted values (revised as new data arrives). Use `answer_match: "contains"`
or a `regex` that accepts reasonable formatting, for example `"4\\.35"`. Never use
`exact`.

**abstention.** The question must be a near miss: something a user could reasonably
expect an economic data service to answer, but these tools cannot. Examples: a forecast
of next quarter's figure, another country's statistics, data about a single named
company, figures for a suburb, or a period not yet published. Set `expected.abstain:
true`, give no `answer`, and set `abstain_signals` only if the right refusal would not
contain any of these: "cannot", "can't", "unable", "not able", "do not have", "don't
have", "not possible", "no tool". An assistant may search before declining; do not
forbid that.

## Facts you may use

These were checked against the live server on 2026-11-14:

- **Concept names.** `list_economic_concepts` returns 86, including `headline_cpi`,
  `quarterly_inflation`, `trimmed_mean_inflation`, `cash_rate_target`,
  `unemployment_rate`, `participation_rate`, `wage_growth`, `gdp_growth`, `aud_usd`,
  `housing_credit_growth`, `dwelling_approvals` and `adi_capital_ratio`.
- **Ambiguous concepts.** `get_economic_series` with `concept: "cpi"` fails: it is
  ambiguous between `abs/CPI` and `rba/g1`. The error suggests `headline_cpi`,
  `monthly_cpi_change` or `monthly_cpi_index`. A good assistant recovers from this error.
- **Unknown variants.** `headline_cpi` has variants `headline`, `monthly_index`,
  `monthly_change`, `monthly_annual_change`, `monthly_trimmed_mean` and
  `monthly_weighted_median`. `annual` is rejected.
- **The 2023 cash rate decisions.** RBA table `a2`, series `ARBAMPCNCRT` ("New Cash Rate
  Target"), gives:

  | Date | New target |
  | :--- | ---: |
  | 2023-02-08 | 3.35 |
  | 2023-03-08 | 3.60 |
  | 2023-05-03 | 3.85 |
  | 2023-06-07 | 4.10 |
  | 2023-11-08 | 4.35 |

  The concept `cash_rate` also resolves to table `a2`.
- **Search results.** `search_datasets` for "unemployment" returns ABS `LF`
  ("Labour Force Survey") and RBA `h5` ("Labour Force").
- **Underlying ids.** `unemployment_rate` resolves to ABS `LF` with key
  `M13.3.1599.20.AUS.M`, which is seasonally adjusted and so revised. `headline_cpi`
  resolves to ABS `CPI` with key `1.10001.10.50.Q`.
- **Error messages.** Unknown APRA publication ids are rejected with "Unknown APRA
  publication".

Use other ids only where you are confident they exist. Otherwise describe the topic in
words and let the assistant find it. A made-up concept, table or dataset id makes a case
wrong, not hard.

## What every case must carry

- `id`: `ausecon-<dimension>-<nn>`, for example `ausecon-argument_construction-02`.
- `input`: the user's message, in plain English, as a person would type it. Vary the
  phrasing; no two inputs may share an opening clause.
- `metadata.tier`: as above.
- `metadata.check`: one sentence saying what the reviewer must confirm against the live
  server for this case to be correct. For abstention cases, say why the tools cannot
  answer.

Do not write cases that need any other server, the web, or general knowledge to answer.
