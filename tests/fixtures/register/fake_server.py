"""A stand-in for the abr and gleif servers, over stdio, with the answer shapes observed from the
real ones (abr: the pinned source; gleif: read-only calls on 2026-11-15 to civic-lab sanctions-au
0.2.0 with only its GLEIF tools on). Its data is invented and tiny: the point is to prove the
plumbing, not to say anything about the registers.

    python fake_server.py abr|gleif
"""

import json
import sys

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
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
        if lei not in WELL_FORMED_LEIS:
            return text({"lei": lei, "valid": False, "format_valid": False, "registry_checked": False,
                         "message": "Invalid check digits: LEI fails ISO 17442 validation"})
        if lei != REAL_LEI:  # well formed, never issued: GLEIF was asked and answered 404
            return text({"lei": lei, "valid": False, "format_valid": True, "registry_checked": True,
                         "message": "LEI not found in GLEIF database"})
        return text({"lei": lei, "valid": True, "format_valid": True, "registry_checked": True, "status": "ISSUED",
                     "entityStatus": "ACTIVE", "nextRenewal": "2027-01-01", "message": "Valid LEI, registration status: ISSUED"})

    @mcp.tool()
    def lei_lookup(lei: str):
        if lei != REAL_LEI:
            # sanctions-au raises its GleifError as a ToolError; raising one here lets the SDK write
            # the error text, so the reader is tested on the SDK's prefix, not on a copy of it.
            raise ToolError("not_found: not found in the GLEIF database")
        return {"lei": lei, "entity": {"legalName": {"name": "Example Inc.", "language": "en"}, "status": "ACTIVE"},
                "registration": {"status": "ISSUED"}}

mcp.run("stdio")
