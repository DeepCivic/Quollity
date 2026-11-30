"""Pack and adapter identity, and the façades that name existing code by role (decision 39)."""

import json
import subprocess
import sys

import pytest

from quollity import roles


def test_every_listed_pack_and_adapter_loads_under_its_listed_name():
    assert [p.ref for p in roles.packs()] == ["mcp-tool-use@2"]
    assert [a.ref for a in roles.adapters()] == ["inspect-ai@1"]
    assert roles.pack().name == roles.DEFAULT_PACK


def test_unknown_name_is_refused_with_the_known_ones():
    with pytest.raises(KeyError, match="known: mcp-tool-use"):
        roles.pack("no-such-pack")


def test_a_pack_listed_under_another_name_is_refused(monkeypatch):
    monkeypatch.setitem(roles._PACKS, "renamed", "quollity.packs.mcp_tool_use")
    with pytest.raises(ValueError, match="listed as 'renamed'"):
        roles.pack("renamed")


def test_engine_version_is_none_when_the_engine_is_not_installed():
    a = roles.Adapter(name="x", version="1", kind="evaluate", engine="no-such-distribution-quollity", summary="")
    assert a.engine_version() is None
    assert roles.adapter("inspect-ai").engine_version() is not None


def test_facades_are_the_same_modules_as_the_old_paths():
    from quollity.adapters import inspect_ai
    from quollity.eval import record, scorers
    from quollity.packs import mcp_tool_use

    assert mcp_tool_use.scorers is scorers and inspect_ai.record is record
    assert dir(mcp_tool_use) == sorted(mcp_tool_use.EXPORTS)
    with pytest.raises(AttributeError):
        mcp_tool_use.not_exported


def test_versions_lists_identities_without_loading_an_engine():
    """The base install has no extras: reading identities must not import inspect_ai or torch."""
    code = (
        "import sys, json; from quollity import roles; ids = roles.identities();"
        "print(json.dumps({'ids': ids, 'loaded': sorted(m for m in ('inspect_ai', 'torch', 'quollity.eval.scorers') if m in sys.modules)}))"
    )
    out = json.loads(subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True).stdout)
    assert out["loaded"] == []
    assert out["ids"]["packs"] == {"mcp-tool-use": {"version": "2"}}
    assert out["ids"]["adapters"]["inspect-ai"]["kind"] == "evaluate"
