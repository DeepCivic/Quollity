from quollity.eval import compare, contract


def _result(run, scores):
    return contract.EvalResult(
        model=contract.ModelIdentity(model=run), dataset=contract.DatasetIdentity(name="d", path="d", hash="h", tracking="none", n_cases=len(scores)),
        tools=[], framework=contract.FrameworkIdentity(name="inspect_ai", version="0", run_id=run),
        scorers=[contract.ScorerIdentity(name="s", version="1", dimension="task_completion")],
        samples=[contract.SampleResult(sample_id=str(i), scores={"s": v}, failure=contract.FailureClass.none) for i, v in enumerate(scores)],
        aggregates=[],
    )


def test_mcnemar_exact_known_values():
    assert compare.mcnemar_exact(0, 0) == 1.0
    assert abs(compare.mcnemar_exact(0, 5) - 2 * (1 / 32)) < 1e-9  # one-sided tail 1/32, two-sided
    assert compare.mcnemar_exact(3, 3) == 1.0


def test_compare_aligns_and_skips_not_applicable():
    a = _result("A", [1.0, 0.0, 0.0, "n/a", 1.0])
    b = _result("B", [1.0, 1.0, 1.0, 1.0, 0.0])
    c = compare.compare(a, b)
    e = c["scorers"]["s"]
    assert c["aligned_samples"] == 5 and e["n"] == 4  # the n/a pair is excluded
    assert e["discordant_a_only"] == 1 and e["discordant_b_only"] == 2
    assert abs(e["diff_b_minus_a"] - 0.25) < 1e-9 and "| s |" in compare.as_markdown(c)
