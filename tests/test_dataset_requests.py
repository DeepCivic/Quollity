"""Request generation (decision 35) with a fake provider: no network, no key. Proves the program check,
the fallback, the budget refusal and that a re-run asks for nothing twice. It says nothing about what a
real model writes."""

import json

import pytest

from quollity.dataset import assemble as AS
from quollity.dataset import requests as R
from quollity.register import calls as C

ABN = "41000000000"


def frame(fid="f1", name="ALPHA TRADING", state="NSW"):
    call = C.Call.of("abr", "search_names", name=name, state=state)
    return AS._frame(fid, "partial_name", "partial_state", {"name": name, "state": state}, [C.Request(call)],
                     {"shape": "partial", "name": name, "abn": ABN, "state": state, "pending": False}, [f"abn:{ABN}"], [name], None, False)


def test_the_check_wants_every_given_value_and_no_other_long_number():
    attrs = {"identifier": "ABN 41 000 000 000", "claimed_name": "Alpha Trading"}
    assert R.check("Verify ABN 41000000000 is Alpha Trading", attrs) is None
    assert R.check("Verify ABN 41 000 000 000 is alpha  trading", attrs) is None
    assert "claimed_name" in R.check("Verify ABN 41000000000", attrs)
    assert "identifier" in R.check("Verify 41000000001 is Alpha Trading", attrs)
    assert "not given" in R.check("Verify ABN 41000000000 (Alpha Trading), ACN 000 000 019, 51824753556", attrs)
    assert R.check("Alpha Trading, 2000 NSW", {"name": "Alpha Trading", "postcode": "2000"}) is None


def test_the_generator_is_given_only_the_attributes_the_caller_holds():
    attrs, _ = R.given(frame())
    assert attrs == {"name": "ALPHA TRADING", "state": "NSW"} and ABN not in R.prompt(attrs, "x", "terse")


def fake(texts):
    seen = []

    def call(gen, user, max_tokens):
        seen.append(gen["model"])
        return texts.pop(0), 100, 20

    call.seen = seen
    return call


def test_a_failed_request_is_regenerated_once_then_falls_back_and_a_rerun_asks_nothing(tmp_path):
    frames = [frame("a"), frame("b")]
    call = fake(["Check Alpha Trading", "Check ALPHA TRADING in NSW",  # a: first fails (state missing), second passes
                 "nothing", "still nothing"])  # b: both fail
    s = R.generate(frames, tmp_path, ["gpt-oss-20b"], 0, {"groq": 1.0}, call=call)
    assert (s["written"], s["fallbacks"]) == (1, 1) and len(call.seen) == 4
    rows = {r["frame_id"]: r for r in map(json.loads, (tmp_path / "requests.jsonl").read_text().splitlines())}
    assert rows["assemble:a"]["text"] == "Check ALPHA TRADING in NSW" and rows["assemble:a"]["attempts"] == 2 and rows["assemble:b"]["fallback"] and "text" not in rows["assemble:b"]
    assert rows["assemble:a"]["generator"] == "openai/gpt-oss-20b" and rows["assemble:a"]["form"] in R.FORMS and rows["assemble:a"]["prompt_sha256"]
    costs = [json.loads(x) for x in (tmp_path / "requests_cost.jsonl").read_text().splitlines()]
    assert len(costs) == 4 and sum(c["usd"] for c in costs) == pytest.approx(s["spent_usd"])
    again = R.generate(frames, tmp_path, ["gpt-oss-20b"], 0, {"groq": 1.0}, call=fake([]))
    assert again["to_write"] == 0
    # Applying replaces only the accepted request and records where it came from.
    assert R.apply(frames, tmp_path / "requests.jsonl") == 1
    assert frames[0]["input"] == "Check ALPHA TRADING in NSW" and frames[0]["request"]["form"] in R.FORMS and "request" not in frames[1]


def test_a_run_that_could_pass_the_budget_is_refused_before_any_call(tmp_path):
    call = fake([])
    with pytest.raises(RuntimeError, match="over the"):
        R.generate([frame()], tmp_path, ["sonnet"], 0, {"anthropic": 0.0001}, call=call)
    assert call.seen == []
    (tmp_path / "requests_cost.jsonl").write_text(json.dumps({"provider": "groq", "usd": 0.99999}) + "\n")
    with pytest.raises(RuntimeError, match="left"):
        R.generate([frame()], tmp_path, ["gpt-oss-20b"], 0, {"groq": 1.0}, call=call)


def test_keys_are_read_with_spaces_around_the_equals_sign(tmp_path, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    (tmp_path / "k").write_text("# note\nGROQ_API_KEY =abc\nOTHER = x\n")
    R.load_keys(tmp_path / "k")
    import os

    assert os.environ["GROQ_API_KEY"] == "abc" and "OTHER" not in os.environ
    monkeypatch.delenv("GROQ_API_KEY")


def test_a_code_fence_is_stripped_and_an_echoed_prompt_is_refused():
    assert R.clean('```json\n{"a": 1}\n```') == '{"a": 1}' and R.clean("plain") == "plain"
    assert "echoes" in R.check("Attributes the sender holds (JSON): Alpha Trading", {"name": "Alpha Trading"})
