import { Link } from "react-router-dom";
import { Delta, Gate, Mono, PageHeader, Rate } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type Model } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { bytes, num, shortId } from "@/lib/utils";
import { latestEval } from "./Models";

// Quality versus compression rests on one scorer per row; task completion is the outcome the review asks to protect.
const QUALITY = "task_completion";

export function Quantisation() {
  const models = useLoad(api.models, []);
  return (
    <>
      <PageHeader
        title="Quantisation"
        sub="Each quantised model against the model it was made from: size, task completion on the most recent evaluation of each, and the cost side from `quollity perf`."
      />
      <Gate state={models} empty={(d) => !d.some((m) => m.kind === "quantised") && "No quantised models yet. `quollity quantise` records one."}>
        {(all) => {
          const byId = new Map<string, Model>(all.map((m) => [m.model_id, m]));
          return (
            <Card>
              <Table>
                <THead>
                  <TR>
                    <TH>Quantised model</TH>
                    <TH>Method</TH>
                    <TH className="text-right">GGUF size</TH>
                    <TH>Parent</TH>
                    <TH>Parent task completion</TH>
                    <TH>Task completion</TH>
                    <TH>Change</TH>
                    <TH className="text-right">Tokens/s</TH>
                    <TH className="text-right">J/token</TH>
                    <TH>
                      <span className="sr-only">Compare</span>
                    </TH>
                  </TR>
                </THead>
                <TBody>
                  {all
                    .filter((m) => m.kind === "quantised")
                    .map((m) => {
                      const parent = m.parent ? byId.get(m.parent) : undefined;
                      const mine = latestEval(m);
                      const theirs = parent && latestEval(parent);
                      const a = theirs?.eval?.rates[QUALITY];
                      const b = mine?.eval?.rates[QUALITY];
                      const sameSet = mine && theirs && mine.dataset_hash === theirs.dataset_hash;
                      const perf = m.performance[0];
                      return (
                        <TR key={m.model_id}>
                          <TD>
                            <div className="font-medium">{m.name}</div>
                            <Mono className="text-muted-foreground">{shortId(m.model_id)}</Mono>
                          </TD>
                          <TD>
                            <Badge tone="warn">{m.quant?.method ?? "unknown"}</Badge>
                            <div className="mt-1 text-xs text-muted-foreground">{m.quant?.build}</div>
                          </TD>
                          <TD className="text-right tabular-nums">{bytes(m.quant?.gguf_bytes)}</TD>
                          <TD>{parent ? parent.name : m.parent ? <Badge tone="bad">parent not in record</Badge> : <Badge tone="bad">no parent</Badge>}</TD>
                          <TD>{theirs ? <Rate value={a} /> : <span className="text-muted-foreground">not evaluated</span>}</TD>
                          <TD>{mine ? <Rate value={b} /> : <span className="text-muted-foreground">not evaluated</span>}</TD>
                          <TD>
                            {/* A difference across two case sets is not a measurement of the quantisation. */}
                            {mine && theirs && !sameSet ? (
                              <Badge tone="warn">different case sets</Badge>
                            ) : (
                              <Delta value={a !== undefined && b !== undefined ? b - a : null} />
                            )}
                          </TD>
                          <TD className="text-right tabular-nums">{perf ? num(perf.metrics["perf.output_token_throughput_tps_avg"]) : <span className="text-muted-foreground">no perf run</span>}</TD>
                          <TD className="text-right tabular-nums">
                            {!perf ? "" : perf.energy_measured ? num(perf.metrics["perf.joules_per_output_token"]) : <Badge tone="warn">not measured</Badge>}
                          </TD>
                          <TD>
                            {mine && theirs && sameSet && (
                              <Button asChild size="sm" variant="outline">
                                <Link to={`/compare?a=${theirs.run_id}&b=${mine.run_id}`}>Compare</Link>
                              </Button>
                            )}
                          </TD>
                        </TR>
                      );
                    })}
                </TBody>
              </Table>
            </Card>
          );
        }}
      </Gate>
    </>
  );
}
