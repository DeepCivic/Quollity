import { useState } from "react";
import { Gate, Mono, PageHeader } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type ConnectionTest } from "@/lib/api";
import { useLoad } from "@/lib/hooks";

/** A reachability check goes over the network, so it runs when asked, one connection at a time. */
function TestCell({ name }: { name: string }) {
  const [result, setResult] = useState<ConnectionTest | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    api.testConnection(name).then(
      (r) => (setResult(r), setBusy(false)),
      (e: Error) => (setError(e.message), setBusy(false)),
    );
  };
  // aria-disabled, not disabled: a disabled button drops keyboard focus the moment it is pressed.
  // The named label tells a screen reader which row's Test this is; the status region below it,
  // not the button, carries the result, so the changing button text is not announced as news.
  return (
    <div className="flex flex-col items-start gap-1">
      <Button size="sm" variant="outline" onClick={run} aria-disabled={busy} aria-label={`Test ${name}`}>
        {busy ? "Testing…" : result ? "Test again" : "Test"}
      </Button>
      <div role="status" className="flex flex-col gap-0.5">
        {busy && <span className="sr-only">Testing {name}</span>}
        {result && !busy && (
          <>
            <Badge tone={result.reachable ? "good" : "bad"}>{result.reachable ? "reachable" : "not reachable"}</Badge>
            <span className="text-xs text-muted-foreground break-words">{result.detail}</span>
          </>
        )}
      </div>
      {error && (
        <span role="alert" className="text-xs text-bad">
          {error}
        </span>
      )}
    </div>
  );
}

export function Connections() {
  const conns = useLoad(api.connections, []);
  return (
    <>
      <PageHeader
        title="Connections"
        sub="Named stores from connections.yaml, used by DVC, MLflow and ingest. Credentials are environment variables on the machine serving this page; only whether each is set is shown."
      />
      <Gate state={conns} empty={(d) => !d.length && "No connections yet. Add one with `quollity connect add <name> <url>`."}>
        {(rows) => (
          <Card>
            <Table>
              <THead>
                <TR>
                  <TH>Name</TH>
                  <TH>Kind</TH>
                  <TH>Location</TH>
                  <TH>Credentials</TH>
                  <TH>Reachable</TH>
                </TR>
              </THead>
              <TBody>
                {rows.map((c) => (
                  <TR key={c.name}>
                    <TD className="font-medium">{c.name}</TD>
                    <TD>
                      <Badge>{c.kind}</Badge>
                    </TD>
                    <TD>
                      <Mono>{c.url}</Mono>
                      {Object.entries(c.options).map(([k, v]) => (
                        <div key={k} className="text-xs text-muted-foreground">
                          {k}: <Mono>{v}</Mono>
                        </div>
                      ))}
                    </TD>
                    <TD>
                      {c.env.length ? (
                        <div className="flex flex-wrap gap-1">
                          {c.env.map((e) => (
                            <Badge key={e.name} tone={e.set ? "good" : "warn"} title={e.set ? "set" : "not set"}>
                              {e.name} {e.set ? "set" : "not set"}
                            </Badge>
                          ))}
                        </div>
                      ) : (
                        <span className="text-muted-foreground">none named</span>
                      )}
                    </TD>
                    <TD>
                      <TestCell name={c.name} />
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </Card>
        )}
      </Gate>
    </>
  );
}
