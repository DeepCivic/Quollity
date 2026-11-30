"""`quollity register verify` against a stand-in stdio server. Proves the plumbing and the judging; says
nothing about what the real registers hold (see docs/dataset-building.md, "What step 6 built")."""

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mcp import StdioServerParameters

from quollity import cli
from quollity.register import calls as C
from quollity.register import verify as V

FAKE = Path(__file__).parent / "fixtures" / "register" / "fake_server.py"
REAL_ABN, UNISSUED_ABN, BAD_ABN = "51824753556", "49004028077", "51824753557"
REAL_LEI, UNISSUED_LEI = "HWUPKR0MPOU8FGXBT394", "7LTWFZYICNSX8D621K86"


def row(kind, expected="pass", **kw):
    base = dict(sample_id="s", expected=expected, kind=kind, name="EXAMPLE PTY LTD", abn=None, acn=None, lei=None,
                state="NSW", postcode="2000", country="AU", base_entity_id="abn:" + REAL_ABN,
                expected_abr_status=None, fail_reason=None, mutation=None, label_source="record")
    return base | kw


SAMPLE = [
    row("abn_exact", abn=REAL_ABN, expected_abr_status="ACT"),
    row("formatted_identifier", abn="ABN 51 824 753 556", expected_abr_status="ACT"),
    row("abn_checksum_invalid", "fail", abn=BAD_ABN),
    row("abn_valid_unissued", "fail", abn=UNISSUED_ABN, base_entity_id=None),
    row("lei_exact", lei=REAL_LEI),
    row("lei_valid_unissued", "fail", lei=UNISSUED_LEI, base_entity_id=None),
    row("invented_name", "fail", name="KREDRIZHOX CONSULTING PTY LTD", base_entity_id=None),
    row("name_variant", abn=REAL_ABN, name="EXAMPLE", expected_abr_status="ACT"),
]


def sample_file(tmp_path, rows=SAMPLE):
    p = tmp_path / "sample.parquet"
    pq.write_table(pa.Table.from_pylist(rows), p)
    return p


def fake_launcher(key):
    return StdioServerParameters(command=sys.executable, args=[str(FAKE), key]), {"command": "fake", "key": key}


@pytest.fixture
def fake_servers(monkeypatch):
    monkeypatch.setattr(V, "_harness_launch", fake_launcher)


def test_a_sample_row_becomes_the_calls_a_user_question_needs():
    plan = {(r.call.tool, r.origin): r for row_ in SAMPLE for r in C.requests_for_sample_row(row_)}
    # an ABN written with a prefix and spaces is asked about in its canonical 11 digits
    assert plan[("validate_abn", "formatted_identifier")].call.args == {"abn": REAL_ABN}
    # a number of the wrong form gets its validator only: no registry is asked about it
    assert ("lookup_abn", "abn_checksum_invalid") not in plan
    assert plan[("validate_abn", "abn_checksum_invalid")].expect == {"valid": False}
    # a well-formed unissued number is looked up, and the register expects it absent
    assert plan[("lookup_abn", "abn_valid_unissued")].expect == {"found": False}
    assert plan[("lookup_abn", "abn_valid_unissued")].entity_id is None
    assert plan[("lei_lookup", "lei_exact")].expect == {"found": True}
    assert plan[("lookup_abn", "abn_exact")].expect == {"found": True, "status": "ACT"}
    assert plan[("search_names", "name_variant")].expect == {"contains_id": REAL_ABN}
    assert plan[("search_names", "invented_name")].expect == {"hits": False}


def test_results_are_read_only_in_the_shapes_the_servers_use():
    env = lambda text, err=False: json.dumps({"is_error": err, "text": text})  # noqa: E731
    gl = C.Call.of("gleif", "lei_lookup", lei="X" * 20)
    not_found = env(json.dumps({"code": "not_found", "error": True, "message": "LEI record not found"}), True)
    assert C.found(gl, not_found) is False
    assert C.found(gl, env(json.dumps({"lei": "x", "entity": {}}))) is True
    # a network failure says nothing about the register: unread, not "absent"
    assert C.found(gl, env(json.dumps({"code": "upstream", "error": True}), True)) is None
    abr = C.Call.of("abr", "lookup_abn", abn=REAL_ABN)
    assert C.found(abr, env(json.dumps({"found": False, "reason": "not_registered"}))) is False
    assert C.found(abr, env(json.dumps({"found": False, "web_fallback_error": "timeout"}))) is None
    assert C.found(abr, env("plain text, not JSON")) is None
    assert C.valid(env(json.dumps({"valid": True}))) is True
    assert C.parent_lei(env(json.dumps({"relationships": [{"endNode": {"id": UNISSUED_LEI}}]}))) == UNISSUED_LEI
    assert C.parent_lei(not_found) is False
    # sanctions-au's not_found is plain text from the SDK (observed 2026-11-15); any other error code is not absence
    sdk_nf = env("Error executing tool lei_lookup: not_found: not found in the GLEIF database", True)
    assert C.found(gl, sdk_nf) is False
    assert C.found(gl, env("Error executing tool lei_lookup: network_error: could not reach the GLEIF API (ConnectError)", True)) is None
    assert C.found(gl, env("Error executing tool lei_lookup: timeout: the GLEIF API timed out", True)) is None
    assert C.found(gl, env("not_found: but is_error was false")) is None  # only an error can mean absent
    rel_nf = env("Error executing tool get_relationships: not_found: no ultimate-parent relationship on file for X", True)
    assert C.parent_lei(rel_nf) is False
    # nothing readable is None, never agreement
    assert C.judge(abr, env("???"), {"found": True}) is None
    assert C.judge(abr, env(json.dumps({"found": True})), {"found": True}) is False
    assert C.judge(abr, env(json.dumps({"found": True})), {"found": False}) is True


def test_the_lei_validator_is_judged_on_form_never_on_valid_false():
    env = lambda body: json.dumps({"is_error": False, "text": json.dumps(body)})  # noqa: E731
    v = C.Call.of("gleif", "validate_lei", lei=UNISSUED_LEI)
    plan = {(r.call.tool, r.origin): r for row_ in SAMPLE for r in C.requests_for_sample_row(row_)}
    assert plan[("validate_lei", "lei_valid_unissued")].expect == {"format_valid": True}
    assert plan[("validate_lei", "lei_exact")].expect == {"format_valid": True}
    unissued = env({"valid": False, "format_valid": True, "registry_checked": True, "message": "LEI not found in GLEIF database"})
    unreachable = env({"valid": False, "format_valid": True, "registry_checked": False, "message": "registry could not be checked"})
    bad = env({"valid": False, "format_valid": False, "registry_checked": False, "message": "Invalid check digits"})
    assert C.judge(v, unissued, {"format_valid": True}) is False  # agrees: well formed
    assert C.judge(v, bad, {"format_valid": True}) is True
    assert C.registry_checked(unissued) is True and C.registry_checked(unreachable) is False
    # the Go server's answer had no format_valid: unread, not agreement
    assert C.judge(v, env({"valid": True}), {"format_valid": True}) is None


def test_the_reporting_exception_read_is_the_ultimate_parent_one():
    env = lambda body, err=False: json.dumps({"is_error": err, "text": body if isinstance(body, str) else json.dumps(body)})  # noqa: E731
    exc = lambda d, u: env({"lei": "X", "count": 2, "exceptions": [  # noqa: E731
        {"exceptionCategory": "DIRECT_ACCOUNTING_CONSOLIDATION_PARENT", "exceptionReason": d, "exceptionReference": None},
        {"exceptionCategory": "ULTIMATE_ACCOUNTING_CONSOLIDATION_PARENT", "exceptionReason": u, "exceptionReference": None}]})
    assert C.exception_reason(exc("NATURAL_PERSONS", "NATURAL_PERSONS")) == "NATURAL_PERSONS"
    assert C.exception_reason(exc("NATURAL_PERSONS", "NON_PUBLIC")) == "NON_PUBLIC"  # not the first one listed
    only_direct = env({"lei": "X", "count": 1, "exceptions": [
        {"exceptionCategory": "DIRECT_ACCOUNTING_CONSOLIDATION_PARENT", "exceptionReason": "NON_PUBLIC", "exceptionReference": None}]})
    assert C.exception_reason(only_direct) is False
    assert C.exception_reason(env("Error executing tool get_reporting_exceptions: not_found: no reporting exception", True)) is False
    assert C.exception_reason(env("Error executing tool get_reporting_exceptions: rate_limited: retry shortly", True)) is None
    call = C.Call.of("gleif", "get_reporting_exceptions", lei="X")
    assert C.judge(call, exc("NON_PUBLIC", "NATURAL_PERSONS"), {"reason": "NATURAL_PERSONS"}) is False
    assert C.judge(call, exc("NATURAL_PERSONS", "NON_PUBLIC"), {"reason": "NATURAL_PERSONS"}) is True


def test_verify_pins_real_answers_and_confirms_unissued_rows(tmp_path, fake_servers, capsys):
    intake = tmp_path / "intake" / "observations"
    rc = cli.main(["register", "verify", "--sample", str(sample_file(tmp_path)), "--intake", str(intake), "--delay", "0"])
    assert rc == 0
    files = sorted(intake.glob("*.parquet"))
    assert len(files) == 1 and files[0].with_suffix(".run.json").is_file()
    # the file the register's build will read conforms to the contract Quollity ships for it
    assert cli.main(["ingest", "check", str(files[0]), "--contract", "entity_register.observations@1"]) == 0

    obs = pq.read_table(files[0]).to_pylist()
    by = {(o["tool"], o["arguments"]): o for o in obs}
    unissued = by[("lookup_abn", json.dumps({"abn": UNISSUED_ABN}, separators=(",", ":")))]
    assert json.loads(unissued["result"]) == {"is_error": False, "text": json.dumps(
        {"found": False, "reason": "not_registered", "abn": UNISSUED_ABN}, indent=2)}  # as returned
    assert unissued["disagrees"] is False and unissued["label_source"] == "tool_run"
    lei_gone = by[("lei_lookup", json.dumps({"lei": UNISSUED_LEI}, separators=(",", ":")))]
    assert json.loads(lei_gone["result"]) == {"is_error": True, "text": "Error executing tool lei_lookup: not_found: not found in the GLEIF database"}
    assert lei_gone["disagrees"] is False  # read through the SDK's real error text, not a hand-written copy
    lei_v = by[("validate_lei", json.dumps({"lei": UNISSUED_LEI}, separators=(",", ":")))]
    assert json.loads(json.loads(lei_v["result"])["text"])["valid"] is False and lei_v["disagrees"] is False
    assert len({o["observation_id"] for o in obs}) == len(obs)
    assert all(o["observed_at"].tzinfo is not None for o in obs)

    out = capsys.readouterr().out
    assert "never-issued rows: 2 of 2 lookups agree" in out


def test_a_register_expectation_the_tool_contradicts_is_flagged_not_hidden(tmp_path, fake_servers):
    rows = [row("abn_exact", abn=UNISSUED_ABN, expected_abr_status="ACT")]  # the register claims it exists; the tool says no
    intake = tmp_path / "in"
    assert cli.main(["register", "verify", "--sample", str(sample_file(tmp_path, rows)), "--intake", str(intake), "--delay", "0"]) == 0
    obs = {o["tool"]: o for o in pq.read_table(next(intake.glob("*.parquet"))).to_pylist()}
    assert obs["lookup_abn"]["disagrees"] is True and obs["validate_abn"]["disagrees"] is False


def test_the_intake_is_append_only_and_a_rerun_is_a_new_observation(tmp_path, fake_servers):
    intake = tmp_path / "in"
    args = ["register", "verify", "--sample", str(sample_file(tmp_path)), "--intake", str(intake), "--delay", "0"]
    assert cli.main(args) == 0
    first = next(intake.glob("*.parquet"))
    before = first.read_bytes()
    assert cli.main(args) == 0
    files = sorted(intake.glob("*.parquet"))
    assert len(files) == 2 and first.read_bytes() == before
    ids = [set(pq.read_table(f).column("observation_id").to_pylist()) for f in files]
    assert not ids[0] & ids[1]  # the time is in the id: a changed answer would not collide


def test_write_intake_refuses_to_overwrite(tmp_path):
    at = datetime(2026, 11, 14, tzinfo=UTC)
    rows = [{"observation_id": "a" * 32, "entity_id": None, "server": "abr", "tool": "validate_abn", "arguments": "{}",
             "result": "{}", "observed_at": at, "disagrees": None, "label_source": "tool_run", "_origin": ""}]
    dest = V.write_intake(rows, tmp_path)
    with pytest.raises(FileExistsError):
        V.write_intake(rows, tmp_path)
    assert dest.exists() and not list(tmp_path.glob("*.tmp"))
    assert pq.read_table(dest).column("disagrees").to_pylist() == [None]


def test_an_argument_the_server_does_not_advertise_stops_the_run_before_any_call(tmp_path, fake_servers):
    class Spy:
        def __init__(self):
            self.called = []

        async def schemas(self, server):
            return {"validate_abn": {"properties": {"abn": {}}, "required": ["abn"]}}

        async def call(self, server, tool, arguments):
            self.called.append(tool)
            return {"is_error": False, "text": "{}"}

    spy = Spy()
    bad = [C.Request(C.Call.of("abr", "validate_abn", number=REAL_ABN)), C.Request(C.Call.of("abr", "lookup_abn", abn="1"))]
    with pytest.raises(ValueError, match="unknown argument 'number'.*missing required 'abn'|does not advertise lookup_abn"):
        asyncio.run(V.run_plan(spy, bad))
    assert spy.called == []


def test_a_transport_failure_is_reported_and_not_recorded():
    class Flaky:
        async def schemas(self, server):
            return {"validate_abn": {"properties": {"abn": {}}, "required": ["abn"]}}

        async def call(self, server, tool, arguments):
            raise V.TransportError("timeout")

    rows, errors = asyncio.run(V.run_plan(Flaky(), [C.Request(C.Call.of("abr", "validate_abn", abn=REAL_ABN))]))
    assert rows == [] and errors == ["timeout"]


def test_dry_run_starts_nothing_and_writes_nothing(tmp_path, capsys, monkeypatch):
    def boom(key):
        raise AssertionError("a server was started")

    monkeypatch.setattr(V, "_harness_launch", boom)
    rc = cli.main(["register", "verify", "--sample", str(sample_file(tmp_path)), "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0 and "dry run" in out and "abr.lookup_abn" in out
    assert list(tmp_path.glob("**/verify-*")) == []
