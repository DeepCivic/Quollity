import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { EnergyBadge, Facts, Gate, KindBadge, Mono, PageHeader, RunLink } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, type Kind, type RunSummary } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { num, shortId, when } from "@/lib/utils";

const KINDS: (Kind | "all")[] = ["all", "training", "evaluation", "quantisation", "performance", "other"];

function Headline({ run }: { run: RunSummary }) {
  const entries = Object.entries(run.metrics);
  if (!entries.length) return <span className="text-muted-foreground">none recorded</span>;
  return (
    // Metric keys are long unbroken identifiers. They may break anywhere, so this column
    // gives way before the table has to scroll sideways.
    <span className="flex min-w-40 flex-wrap gap-x-3 gap-y-0.5 text-xs wrap-anywhere">
      {entries.map(([k, v]) => (
        <span key={k}>
          <span className="text-muted-foreground">{k.replace(/^(eval|perf|resource|gguf)\./, "")}</span> <span className="tabular-nums">{num(v)}</span>
        </span>
      ))}
    </span>
  );
}

export function Runs() {
  const [kind, setKind] = useState<Kind | "all">("all");
  const runs = useLoad(() => api.runs(), []);
  return (
    <Tabs value={kind} onValueChange={(v) => setKind(v as Kind | "all")}>
      <PageHeader title="Runs" sub="Every MLflow run in the record, newest first. The kind is read from what the command left on the run." />
      <TabsList aria-label="Kind of run" className="mb-3">
        {KINDS.map((k) => (
          <TabsTrigger key={k} value={k}>
            {k}
            {runs.data && <span className="opacity-80">{k === "all" ? runs.data.length : runs.data.filter((r) => r.kind === k).length}</span>}
          </TabsTrigger>
        ))}
      </TabsList>
      {/* One panel, for the selected kind: the table is a filter of one list, not six lists. */}
      <TabsContent value={kind}>
        <Gate state={runs} empty={(d) => !d.length && "No runs in this record yet. `quollity train` or `quollity eval` writes the first one."}>
          {(all) => {
            const rows = all.filter((r) => kind === "all" || r.kind === kind);
            if (!rows.length) return <p className="p-3 text-sm text-muted-foreground">No {kind} runs.</p>;
            return <RunsTable rows={rows} />;
          }}
        </Gate>
      </TabsContent>
    </Tabs>
  );
}

function RunsTable({ rows }: { rows: RunSummary[] }) {
  return (
    <Card>
      <Table>
        <THead>
          <TR>
            <TH>Run</TH>
            <TH>Kind</TH>
            <TH>Experiment</TH>
            <TH>Started (UTC)</TH>
            <TH>Status</TH>
            <TH>Model</TH>
            <TH>Energy</TH>
            <TH>Headline</TH>
          </TR>
        </THead>
        <TBody>
          {rows.map((r) => (
            <TR key={r.run_id}>
              <TD>
                <RunLink id={r.run_id}>{r.name}</RunLink>
              </TD>
              <TD>
                <KindBadge kind={r.kind} />
              </TD>
              <TD>{r.experiment}</TD>
              <TD className="whitespace-nowrap tabular-nums">{when(r.start_time)}</TD>
              <TD>{r.status === "FINISHED" ? "finished" : <Badge tone={r.status === "FAILED" ? "bad" : "warn"}>{r.status.toLowerCase()}</Badge>}</TD>
              <TD>{r.model_id ? <Mono className="break-normal whitespace-nowrap">{shortId(r.model_id)}</Mono> : ""}</TD>
              <TD>
                <EnergyBadge run={r} />
              </TD>
              <TD>
                <Headline run={r} />
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </Card>
  );
}

function KV({ title, data, format }: { title: string; data: Record<string, string | number>; format?: (v: string | number) => string }) {
  const keys = Object.keys(data).sort();
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          {title} <span className="font-normal text-muted-foreground">{keys.length}</span>
        </CardTitle>
      </CardHeader>
      {keys.length ? (
        <Table>
          <TBody>
            {keys.map((k) => (
              <TR key={k}>
                <TD className="w-1/2">
                  <Mono>{k}</Mono>
                </TD>
                <TD>
                  <Mono>{format ? format(data[k]) : String(data[k])}</Mono>
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
      ) : (
        <CardContent className="text-muted-foreground">None recorded.</CardContent>
      )}
    </Card>
  );
}

export function RunDetailPage() {
  const { id = "" } = useParams();
  const run = useLoad(() => api.run(id), [id]);
  return (
    <Gate state={run}>
      {(r) => (
        <>
          <PageHeader title={r.name} crumbs={[{ to: "/", label: "Runs" }]} sub={<Mono>{r.run_id}</Mono>}>
            {r.kind === "evaluation" && (
              <Button asChild variant="outline">
                <Link to={`/evaluation/${r.run_id}`}>Open evaluation</Link>
              </Button>
            )}
          </PageHeader>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="lg:col-span-2">
              <CardContent>
                <Facts
                  rows={[
                    ["Kind", <KindBadge kind={r.kind} />],
                    ["Experiment", r.experiment],
                    ["Status", r.status.toLowerCase()],
                    ["Started (UTC)", when(r.start_time)],
                    ["Ended (UTC)", when(r.end_time) || "not ended"],
                    ["Model", r.model_id ? <Mono>{r.model_id}</Mono> : "none named"],
                    ["Dataset", r.dataset_hash ? <Mono>{r.dataset_hash}</Mono> : "none named"],
                    ["Energy", <EnergyBadge run={r} />],
                  ]}
                />
              </CardContent>
            </Card>
            <KV title="Metrics" data={r.all_metrics} format={(v) => num(v as number, 5)} />
            <KV title="Params" data={r.params} />
            <KV title="Tags" data={r.tags} />
            <Card>
              <CardHeader>
                <CardTitle>
                  Artefacts <span className="font-normal text-muted-foreground">{r.artifacts.length}</span>
                </CardTitle>
              </CardHeader>
              <CardContent>
                {r.artifacts.length ? (
                  <ul className="space-y-1">
                    {r.artifacts.map((a) => (
                      <li key={a}>
                        <Mono>{a}</Mono>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <span className="text-muted-foreground">None logged.</span>
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </Gate>
  );
}
