import { Link, useSearchParams } from "react-router-dom";
import { Delta, Failures, Gate, Mono, PageHeader, Rate } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/hooks";

export function Compare() {
  const [params] = useSearchParams();
  const a = params.get("a") ?? "";
  const b = params.get("b") ?? "";
  const state = useLoad(() => (a && b ? api.compare(a, b) : Promise.reject(new Error("pick two evaluation runs on the Evaluation page"))), [a, b]);
  return (
    <>
      <PageHeader
        title="Compare"
        crumbs={[{ to: "/evaluation", label: "Evaluation" }]}
        sub="B relative to A, over the samples both runs scored. McNemar's exact test on the discordant pairs; bootstrap 95% interval on the difference."
      />
      <Gate state={state}>
        {(c) => (
          <div className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              {(["a", "b"] as const).map((side) => (
                <Card key={side}>
                  <CardHeader>
                    <CardTitle>{side.toUpperCase()}{side === "a" ? " (baseline)" : " (candidate)"}</CardTitle>
                    <Link className="text-sm underline-offset-2 hover:underline" to={`/evaluation/${side === "a" ? a : b}`}>
                      Open
                    </Link>
                  </CardHeader>
                  <CardContent className="space-y-2">
                    <Mono>{c[side].model}</Mono>
                    <Failures counts={c[side].failures} />
                  </CardContent>
                </Card>
              ))}
            </div>
            {(c.unaligned.only_a > 0 || c.unaligned.only_b > 0) && (
              <p className="rounded-md border border-warn/40 bg-warn/10 p-3 text-sm">
                {c.unaligned.only_a} sample(s) only in A and {c.unaligned.only_b} only in B are left out. The runs did not use the same cases.
              </p>
            )}
            <Card>
              <CardHeader>
                <CardTitle>
                  Per scorer <span className="font-normal text-muted-foreground">{c.aligned_samples} aligned samples</span>
                </CardTitle>
              </CardHeader>
              <Table>
                <THead>
                  <TR>
                    <TH>Scorer</TH>
                    <TH className="text-right">Pairs</TH>
                    <TH>A</TH>
                    <TH>B</TH>
                    <TH>B minus A</TH>
                    <TH>95% interval</TH>
                    <TH className="text-right">A only / B only</TH>
                    <TH className="text-right">McNemar p</TH>
                    <TH>Reading</TH>
                  </TR>
                </THead>
                <TBody>
                  {Object.entries(c.scorers).map(([name, s]) => (
                    <TR key={name}>
                      <TD>{name.replace(/_/g, " ")}</TD>
                      <TD className="text-right tabular-nums">{s.n}</TD>
                      {s.n === 0 ? (
                        <TD colSpan={7} className="text-muted-foreground">
                          No sample was scored by this scorer in both runs.
                        </TD>
                      ) : (
                        <>
                          <TD>
                            <Rate value={s.rate_a} />
                          </TD>
                          <TD>
                            <Rate value={s.rate_b} />
                          </TD>
                          <TD>
                            <Delta value={s.diff_b_minus_a} />
                          </TD>
                          <TD className="whitespace-nowrap tabular-nums">
                            {s.ci95 ? `${(s.ci95[0] * 100).toFixed(0)} to ${(s.ci95[1] * 100).toFixed(0)} pts` : ""}
                          </TD>
                          <TD className="text-right tabular-nums">{s.mcnemar_p === undefined ? "" : `${s.discordant_a_only} / ${s.discordant_b_only}`}</TD>
                          <TD className="text-right tabular-nums">{s.mcnemar_p === undefined ? "n/a" : s.mcnemar_p.toFixed(3)}</TD>
                          <TD>
                            {s.mcnemar_p === undefined ? (
                              <span className="text-muted-foreground">not binary</span>
                            ) : s.mcnemar_p < 0.05 ? (
                              <Badge tone="info">differs at 5%</Badge>
                            ) : (
                              <Badge>not distinguishable</Badge>
                            )}
                          </TD>
                        </>
                      )}
                    </TR>
                  ))}
                </TBody>
              </Table>
            </Card>
          </div>
        )}
      </Gate>
    </>
  );
}
