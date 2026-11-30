import { Link } from "react-router-dom";
import { Gate, LineageBadge, Mono, PageHeader, Rate } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type Model } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { bytes, shortId, when } from "@/lib/utils";

/** Parents before children, depth-first, so the table reads as the lineage tree. */
export function lineageOrder(models: Model[]): { model: Model; depth: number }[] {
  const ids = new Set(models.map((m) => m.model_id));
  const children = new Map<string, Model[]>();
  const roots: Model[] = [];
  for (const m of [...models].sort((a, b) => (a.created ?? 0) - (b.created ?? 0))) {
    if (m.parent && ids.has(m.parent)) children.set(m.parent, [...(children.get(m.parent) ?? []), m]);
    else roots.push(m);
  }
  const out: { model: Model; depth: number }[] = [];
  const walk = (m: Model, depth: number) => {
    out.push({ model: m, depth });
    for (const c of children.get(m.model_id) ?? []) walk(c, depth + 1);
  };
  roots.forEach((r) => walk(r, 0));
  return out;
}

export const latestEval = (m: Model) => m.evaluations[0];

export function Models() {
  const models = useLoad(api.models, []);
  return (
    <>
      <PageHeader
        title="Models"
        sub="Every LoggedModel, indented under the model it was derived from. Rates are from each model's most recent evaluation run."
      />
      <Gate state={models} empty={(d) => !d.length && "No LoggedModels yet. `quollity train` records a base and an adapter; `quollity quantise` records a GGUF."}>
        {(all) => {
          const scorers = [...new Set(all.flatMap((m) => Object.keys(latestEval(m)?.eval?.rates ?? {})))].sort();
          return (
            <Card>
              <Table>
                <THead>
                  <TR>
                    <TH>Model</TH>
                    <TH>Lineage</TH>
                    <TH>Source</TH>
                    <TH>Created (UTC)</TH>
                    {scorers.map((s) => (
                      <TH key={s}>{s.replace(/_/g, " ")}</TH>
                    ))}
                    <TH>Evidence</TH>
                  </TR>
                </THead>
                <TBody>
                  {lineageOrder(all).map(({ model: m, depth }) => {
                    const ev = latestEval(m);
                    return (
                      <TR key={m.model_id}>
                        <TD>
                          <div style={{ paddingLeft: depth * 20 }} className="flex items-baseline gap-1.5">
                            {depth > 0 && (
                              <span aria-hidden className="text-muted-foreground">
                                └
                              </span>
                            )}
                            <div>
                              <div className="font-medium">{m.name}</div>
                              <Mono className="text-muted-foreground">{shortId(m.model_id)}</Mono>
                            </div>
                          </div>
                        </TD>
                        <TD>
                          <div className="flex flex-wrap gap-1">
                            <LineageBadge kind={m.kind} />
                            {m.quant?.method && <Badge>{m.quant.method}</Badge>}
                            {m.parent_unresolved && <Badge tone="bad">parent unresolved</Badge>}
                          </div>
                        </TD>
                        <TD>
                          {m.hf_id ? <Mono>{m.hf_id}</Mono> : <span className="text-muted-foreground">not recorded</span>}
                          {m.quant?.gguf_bytes != null && <div className="text-xs text-muted-foreground">GGUF {bytes(m.quant.gguf_bytes)}</div>}
                        </TD>
                        <TD className="whitespace-nowrap tabular-nums">{when(m.created)}</TD>
                        {scorers.map((s) => (
                          <TD key={s}>{ev ? <Rate value={ev.eval?.rates[s]} /> : <span className="text-muted-foreground">not evaluated</span>}</TD>
                        ))}
                        <TD className="whitespace-nowrap">
                          {ev ? (
                            <Link className="underline-offset-2 hover:underline" to={`/evaluation/${ev.run_id}`}>
                              {m.evaluations.length} eval
                            </Link>
                          ) : (
                            <span className="text-muted-foreground">0 eval</span>
                          )}
                          <span className="text-muted-foreground"> · {m.performance.length} perf</span>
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
