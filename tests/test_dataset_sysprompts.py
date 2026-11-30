"""The system-prompt pool (decision 48): written by models, checked by program, split into train and held-out eval prompts."""

import json

import pytest

from quollity.dataset import sysprompts as P

TOOLS = P.known_tools("tools/mcp/schemas")
GOOD = ("You check Australian entities for other agents, using the ABR tools and screening against the DFAT and ABF lists. "
        "Look an ABN up before screening. A potential match is for human review. State only what a tool returned.\n"
        "Answer in three labelled parts: Registration: ... Screening: ... Disagreements and gaps: ...")


def test_a_prompt_that_says_everything_is_accepted():
    assert P.check(GOOD, TOOLS) is None
    assert P.check(GOOD.replace("Look an ABN up", "Call lookup_abn"), TOOLS) is None
    assert P.check(GOOD.replace("Registration: ...", "Registration: [what the ABR returned]"), TOOLS) is None


@pytest.mark.parametrize("bad, why", [
    (GOOD.replace("Disagreements and gaps:", "Gaps:"), "label"),
    (GOOD.replace("potential match", "possible hit"), "potential match"),
    (GOOD + " Keep it under 200 words.", "echoes"),
    (GOOD + " For example ABN 53 741 742 648.", "identifier-length"),
    (GOOD + " Use {tool_name}.", "placeholder"),
    (GOOD + " Reply <answer>.", "placeholder"),
    (GOOD.replace("Registration:", "**Registration:**"), "markup"),
    (GOOD + " Reply in exactly three lines.", "three lines"),
    (GOOD + " Call check_sanctions first.", "check_sanctions"),
    (GOOD + " Style: plain.", "echoes"),
    (GOOD + " x" * P.MAX_CHARS, "characters"),
])
def test_a_prompt_missing_a_point_or_adding_one_is_refused(bad, why):
    assert why in (P.check(bad, TOOLS) or "")


def test_every_slot_is_filled_once_and_a_refusal_is_asked_again(tmp_path):
    path = tmp_path / "pool.jsonl"
    answers = iter(["no labels here"] * 2 + [GOOD] * 20)
    calls = []

    def fake(gen, user, n):
        calls.append(user)
        return next(answers), 100, 50

    s = P.generate(path, "tools/mcp/schemas", {"groq": 1.0, "anthropic": 1.0}, [], call=fake)
    assert (s["written"], s["failed"]) == (len(P.SLOTS) - 1, 1) and len(calls) == len(P.SLOTS) + 1
    assert all("no labels" not in c and "Style:" in c for c in calls)  # the brief, never an answer or a record
    s = P.generate(path, "tools/mcp/schemas", {"groq": 1.0, "anthropic": 1.0}, [], call=fake)
    assert (s["to_write"], s["written"]) == (1, 1)
    pool = P.load(path)
    assert [r["id"] for r in pool["train"]] == ["p1", "p2", "p3", "p4", "p5", "p6"] and [r["id"] for r in pool["eval"]] == ["e1", "e2"]
    cost = [json.loads(line) for line in (tmp_path / "pool-cost.jsonl").read_text().splitlines()]
    assert len(cost) == len(calls) and all(c["usd"] > 0 for c in cost)


def test_the_run_refuses_before_any_call_when_the_budget_would_be_passed(tmp_path):
    spent = tmp_path / "requests_cost.jsonl"
    spent.write_text(json.dumps({"provider": "anthropic", "usd": 4.999}) + "\n")
    with pytest.raises(RuntimeError, match="anthropic"):
        P.generate(tmp_path / "pool.jsonl", "tools/mcp/schemas", {"groq": 10.0, "anthropic": 5.0}, [spent],
                   call=lambda *a: pytest.fail("called"))


def test_the_brief_sends_nothing_about_an_entity():
    for _, _, _, style, detail in P.SLOTS:
        assert not P.R._digits(P.SYSTEM + P.brief(style, detail))


def test_a_prompt_the_check_now_refuses_is_asked_for_again_and_not_loaded(tmp_path):
    path = tmp_path / "pool.jsonl"
    rows = [{"id": s[0], "split": s[1], "text": GOOD} for s in P.SLOTS]
    rows[-1]["text"] = GOOD + " Keep it under 200 words."  # accepted once, refused by today's check
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert [r["id"] for r in P.load(path)["eval"]] == ["e1"]
    s = P.generate(path, "tools/mcp/schemas", {"groq": 1.0, "anthropic": 1.0}, [], call=lambda *a: (GOOD, 1, 1))
    assert (s["to_write"], s["written"]) == (1, 1) and [r["id"] for r in P.load(path)["eval"]] == ["e1", "e2"]


def test_the_brief_cannot_change_without_its_version():
    """Bump BRIEF_VERSION, then this number, when the brief, its styles or its details change."""
    assert (P.BRIEF_VERSION, P.brief_crc()) == (4, 1691424752)
    pool = [json.loads(line) for line in open("data/prompts/assemble-v1-system.jsonl")]
    assert {r["brief_version"] for r in P.load("data/prompts/assemble-v1-system.jsonl")["train"]} == {P.BRIEF_VERSION}
    assert all(isinstance(r["brief_version"], int) for r in pool)
