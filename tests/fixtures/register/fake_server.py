"""A stand-in for the abr and gleif servers, over stdio, with the answer shapes observed from the
real ones (abr: the pinned source; gleif: a read-only call on 2026-11-14). Its data is invented
and tiny: the point is to prove the plumbing, not to say anything about the registers.

    python fake_server.py abr|gleif
"""

import json
import sys

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

which = sys.argv[1]
mcp = MCPServer(which)

REAL_ABN = "51824753556"   # in the fake abr's register
REAL_LEI = "HWUPKR0MPOU8FGXBT394"  # in the fake gleif's register
# Well-formed numbers (the real ATO and BHP ABNs; Deutsche Bank's LEI) that the fake registers do
# not hold: the shape of a "valid but unissued" identifier.
WELL_FORMED_ABNS = {REAL_ABN, "49004028077"}
WELL_FORMED_LEIS = {REAL_LEI, "7LTWFZYICNSX8D621K86"}


def text(payload, error=False):
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload, indent=2))], is_error=error)


if which == "abr":
    @mcp.tool()
    def validate_abn(abn: str):
        ok = abn in WELL_FORMED_ABNS
        return text({"input": abn, "valid": ok, "reason": "ok" if ok else "checksum_failed"})

    @mcp.tool()
    def lookup_abn(abn: str, source: str = "auto"):
        if abn != REAL_ABN:
            return text({"found": False, "reason": "not_registered", "abn": abn})
        return text({"found": True, "record": {"abn": abn, "abn_status": "ACT", "entity_name": "EXAMPLE PTY LTD",
                                               "state": "NSW", "postcode": "2000"}})

    @mcp.tool()
    def search_names(name: str, state: str | None = None, postcode: str | None = None):
        hits = [{"abn": REAL_ABN, "name": "EXAMPLE PTY LTD", "state": "NSW", "postcode": "2000"}] if "EXAMPLE" in name.upper() else []
        return text({"query": name, "count": len(hits), "results": hits})
else:
    @mcp.tool()
    def validate_lei(lei: str):
        ok = lei in WELL_FORMED_LEIS
        return text({"lei": lei, "valid": ok, "message": "ok" if ok else "Invalid check digits"})

    @mcp.tool()
    def lei_lookup(lei: str):
        if lei != REAL_LEI:
            return text({"code": "not_found", "error": True, "message": "LEI record not found in GLEIF database",
                         "retryable": False}, error=True)
        return text({"lei": lei, "entity": {"legalName": {"name": "Example Inc."}, "status": "ACTIVE"},
                     "registration": {"status": "ISSUED"}})

mcp.run("stdio")
