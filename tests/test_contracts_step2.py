"""The shipped contracts (dataset plan, Quollity step 2) and the statistical fixture corpus."""

from pathlib import Path

import pyarrow.parquet as pq

from quollity import cli
from quollity.ingest import contracts
from tests.fixtures import stat_corpus

EXPECTED = {
    "entity_register": {"classes", "entities", "exclusions", "facts", "identifiers", "names", "observations"},
    "geography": {"census_descriptors", "census_values", "dataflows", "regions"},
    "womblex": {"entity_links", "money_spans", "stat_spans"},
}


def test_every_shipped_contract_loads_and_the_set_is_the_agreed_one():
    shipped = contracts.load_all()
    by_producer: dict[str, set[str]] = {}
    for c in shipped:
        assert c.version == 1 and c.columns and c.name.split(".")[0] == c.producer
        by_producer.setdefault(c.producer, set()).add(c.name.split(".", 1)[1])
    assert by_producer == EXPECTED


def test_facts_carry_provenance_and_exclusions_carry_no_name():
    for table in ("facts", "identifiers"):
        cols = contracts.load(f"entity_register.{table}@1").columns
        assert {"source", "source_version", "retrieved_at", "label_source"} <= set(cols)
    assert not any("name" in c for c in contracts.load("entity_register.exclusions@1").columns)


def test_contracts_written_from_an_existing_womblex_schema_record_its_version():
    assert contracts.load("womblex.money_spans@1").producer_schema == "3.2"
    assert contracts.load("womblex.entity_links@1").producer_schema == "3.2"
    assert contracts.load("womblex.stat_spans@1").producer_schema is None  # the stage does not exist yet


def test_gold_spans_conform_to_the_contract_through_the_cli(tmp_path: Path, capsys):
    out = tmp_path / "fixture.stat_spans.parquet"
    pq.write_table(stat_corpus.gold_table(), out)
    assert cli.main(["ingest", "check", str(out), "--contract", "womblex.stat_spans@1"]) == 0
    assert cli.main(["ingest", "inspect", str(out)]) == 0
    assert '"womblex.stat_spans@1"' in capsys.readouterr().out


def test_gold_spans_pass_the_judge_and_sit_where_the_documents_say():
    gold = stat_corpus.gold_table()
    assert stat_corpus.judge(gold) == [] and gold.num_rows == 7
    texts = {stat_corpus.source_hash(d["file"]): (stat_corpus.HERE / d["file"]).read_text() for d in stat_corpus.expected()}
    for row in gold.to_pylist():
        assert texts[row["source_hash"]][row["char_start"]:row["char_end"]] == row["text"]


def test_judge_names_a_missed_figure_and_a_surname_tagged_as_a_place():
    gold = stat_corpus.gold_table().to_pylist()
    notes = stat_corpus.source_hash("committee-notes.md")
    wrong = [r for r in gold if r["feature"] != "stated_value"]            # drops the stated median income
    wrong.append({**gold[0], "source_hash": notes, "feature": "place", "text": "Grant"})
    problems = stat_corpus.judge(stat_corpus.gold_table().from_pylist(wrong, schema=stat_corpus.gold_table().schema))
    assert len(problems) == 2
    assert "childcare-districts.md: missing" in problems[0] and "1480" in problems[0]
    assert "committee-notes.md: found forbidden" in problems[1] and "Grant" in problems[1]


def test_the_restatement_is_expected_with_its_amount_currency_and_period():
    (doc,) = [d for d in stat_corpus.expected() if d["file"] == "contract-values.md"]
    assert doc["frames"] == [{"kind": "restate", "amount": "250000", "currency": "AUD", "period": "2025-S1"}]
