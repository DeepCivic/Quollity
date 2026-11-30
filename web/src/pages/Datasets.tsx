import { Link } from "react-router-dom";
import { Facts, Gate, Mono, PageHeader, RunLink } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type DatasetRow, type Listing } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { bytes, num } from "@/lib/utils";

/** Present means the files are in this checkout, not that they match the sidecar: that is `dvc status`. */
function InCheckout({ row }: { row: DatasetRow }) {
  return row.in_checkout ? <Badge tone="good">present</Badge> : <Badge tone="warn">not pulled</Badge>;
}

function UsedBy({ row }: { row: DatasetRow }) {
  if (row.runs === null) return <span className="text-muted-foreground">not looked up</span>;
  if (!row.runs.length) return <span className="text-muted-foreground">no runs</span>;
  return (
    <div className="flex flex-col gap-0.5">
      {row.runs.map((r) => (
        <RunLink key={r.run_id} id={r.run_id}>
          {r.name}
        </RunLink>
      ))}
    </div>
  );
}

function Remote({ remote }: { remote: Listing["remote"] }) {
  if (remote.error) return <p className="text-sm text-muted-foreground">DVC remote: {remote.error}</p>;
  return (
    <Facts
      rows={[
        ["DVC default remote", remote.name ? <Mono>{remote.name}</Mono> : <Badge tone="warn">none set</Badge>],
        ["Location", remote.url ? <Mono>{remote.url}</Mono> : ""],
        [
          "Connection",
          remote.connection ? (
            <Link to="/connections" className="underline underline-offset-2">
              named in connections.yaml
            </Link>
          ) : (
            <span className="text-muted-foreground">not a named connection</span>
          ),
        ],
      ]}
    />
  );
}

export function Datasets() {
  const listing = useLoad(api.datasets, []);
  return (
    <>
      <PageHeader
        title="Datasets"
        sub="Each dataset pinned by a .dvc sidecar under data/, where DVC sends its files, and the runs that recorded its hash. Add one with `uv run dvc add data/<name>`; fetch one with `uv run dvc pull data/<name>`."
      />
      <Gate state={listing}>
        {(d) => (
          <div className="space-y-6">
            <Card className="p-4">
              <Remote remote={d.remote} />
            </Card>

            <section aria-labelledby="ds-h" className="space-y-2">
              <h2 id="ds-h" className="text-base font-semibold">
                Datasets
              </h2>
              {d.datasets.length ? (
                <Card>
                  <Table>
                    <THead>
                      <TR>
                        <TH>Name</TH>
                        <TH>Kind</TH>
                        <TH>Hash</TH>
                        <TH>Size</TH>
                        <TH>In this checkout</TH>
                        <TH>Used by</TH>
                      </TR>
                    </THead>
                    <TBody>
                      {d.datasets.map((r) => (
                        <TR key={r.dvc_file}>
                          <TD>
                            <div className="font-medium">{r.name}</div>
                            <Mono className="text-muted-foreground">data/{r.path}</Mono>
                          </TD>
                          <TD>
                            <Badge>{r.kind}</Badge>
                          </TD>
                          <TD>
                            {r.error ? (
                              <span className="text-sm text-bad">unreadable sidecar: {r.error}</span>
                            ) : (
                              <Mono>{r.hash}</Mono>
                            )}
                          </TD>
                          <TD className="whitespace-nowrap tabular-nums">
                            {bytes(r.size)}
                            {r.nfiles !== null && <div className="text-xs text-muted-foreground">{num(r.nfiles)} files</div>}
                          </TD>
                          <TD>
                            <InCheckout row={r} />
                          </TD>
                          <TD>
                            <UsedBy row={r} />
                          </TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                </Card>
              ) : (
                <p className="rounded-md border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
                  No .dvc sidecars under <Mono>{d.data_dir}</Mono>.
                </p>
              )}
            </section>

            <section aria-labelledby="ct-h" className="space-y-2">
              <h2 id="ct-h" className="text-base font-semibold">
                Ingest contracts
              </h2>
              <p className="text-sm text-muted-foreground">
                The columns Quollity needs from each producer's Parquet. Check an input with{" "}
                <Mono>uv run quollity ingest check PATH --contract NAME@VERSION</Mono>.
              </p>
              {d.contracts.length ? (
                <Card>
                  <Table>
                    <THead>
                      <TR>
                        <TH>Contract</TH>
                        <TH>Producer</TH>
                        <TH>Keys</TH>
                        <TH>Columns</TH>
                      </TR>
                    </THead>
                    <TBody>
                      {d.contracts.map((c) => (
                        <TR key={c.ref}>
                          <TD>
                            <Mono>{c.ref}</Mono>
                          </TD>
                          {c.error ? (
                            <TD colSpan={3} className="text-sm text-bad">
                              unreadable: {c.error}
                            </TD>
                          ) : (
                            <>
                              <TD>
                                {c.producer}
                                {c.producer_schema && <div className="text-xs text-muted-foreground">schema {c.producer_schema}</div>}
                              </TD>
                              <TD>
                                <Mono>{c.keys?.join(", ")}</Mono>
                              </TD>
                              <TD className="tabular-nums">{Object.keys(c.columns ?? {}).length}</TD>
                            </>
                          )}
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                </Card>
              ) : (
                <p className="text-sm text-muted-foreground">No contracts.</p>
              )}
            </section>
          </div>
        )}
      </Gate>
    </>
  );
}
