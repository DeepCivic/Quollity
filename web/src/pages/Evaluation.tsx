import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AdjudicatedBadge, Facts, Failures, Gate, LineageBadge, Mono, PageHeader, Rate, RunLink, Score } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type Annotation, type Evaluation, type Sample } from "@/lib/api";
import { useLoad, useReviewer } from "@/lib/hooks";
import { num, shortId, when } from "@/lib/utils";

export function Evaluations() {
  const runs = useLoad(() => api.runs("evaluation"), []);
  const [picked, setPicked] = useState<string[]>([]);
  const navigate = useNavigate();
  // Baseline first: the comparison reads "B relative to A", and the older run is the natural A.
  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id].slice(-2)));
  return (
    <>
      <PageHeader title="Evaluation" sub="Runs that carry the result contract. Tick two to compare them sample by sample.">
        <Button
          disabled={picked.length !== 2}
          onClick={() => {
            const order = (runs.data ?? []).filter((r) => picked.includes(r.run_id)).sort((a, b) => (a.start_time ?? 0) - (b.start_time ?? 0));
            navigate(`/compare?a=${order[0].run_id}&b=${order[1].run_id}`);
          }}
        >
          Compare {picked.length}/2
        </Button>
      </PageHeader>
      <Gate state={runs} empty={(d) => !d.length && "No evaluation runs yet. `quollity eval` writes one."}>
        {(rows) => {
          const scorers = [...new Set(rows.flatMap((r) => Object.keys(r.eval?.rates ?? {})))].sort();
          return (
            <Card>
              <Table>
                <THead>
                  <TR>
                    <TH>
                      <span className="sr-only">Compare</span>
                    </TH>
                    <TH>Run</TH>
                    <TH>Model</TH>
                    <TH>Case set</TH>
                    <TH>Started (UTC)</TH>
                    {scorers.map((s) => (
                      <TH key={s}>{s.replace(/_/g, " ")}</TH>
                    ))}
                    <TH>Failures</TH>
                  </TR>
                </THead>
                <TBody>
                  {rows.map((r) => (
                    <TR key={r.run_id}>
                      <TD>
                        <input
                          type="checkbox"
                          className="size-4 cursor-pointer"
                          aria-label={`Compare ${r.eval?.model ?? r.name}`}
                          checked={picked.includes(r.run_id)}
                          onChange={() => toggle(r.run_id)}
                        />
                      </TD>
                      <TD>
                        <Link className="font-medium whitespace-nowrap underline-offset-2 hover:underline" to={`/evaluation/${r.run_id}`}>
                          {r.name}
                        </Link>
                      </TD>
                      <TD>
                        <Mono>{r.eval?.model}</Mono>
                      </TD>
                      <TD>
                        <div>{r.eval?.dataset_path?.split("/").pop()}</div>
                        <AdjudicatedBadge value={r.eval?.adjudicated} />
                      </TD>
                      <TD className="whitespace-nowrap tabular-nums">{when(r.start_time)}</TD>
                      {scorers.map((s) => (
                        <TD key={s}>
                          <Rate value={r.eval?.rates[s]} />
                        </TD>
                      ))}
                      <TD>
                        <Failures counts={r.eval?.failures} />
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </Card>
          );
        }}
      </Gate>
    </>
  );
}

const JUDGEMENTS: { value: Annotation["judgement"]; label: string }[] = [
  { value: "agree", label: "Score is right" },
  { value: "scorer_wrong", label: "Scorer is wrong" },
  { value: "case_wrong", label: "Case is wrong" },
];

function AnnotateRow({ run, sample, onDone }: { run: string; sample: Sample; onDone: () => void }) {
  const [reviewer, setReviewer, signedIn] = useReviewer();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (judgement: Annotation["judgement"]) => {
    setBusy(true);
    setError(null);
    try {
      await api.annotate(run, { sample_id: sample.sample_id, epoch: sample.epoch, judgement, reviewer: reviewer.trim(), note: note.trim() || undefined });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2">
      {sample.explanation && <p className="text-sm">{sample.explanation}</p>}
      <div className="flex flex-wrap items-center gap-2">
        {signedIn ? (
          <span className="text-sm">
            Reviewing as <span className="font-medium">{reviewer}</span>
          </span>
        ) : (
          <Input aria-label="Reviewer" placeholder="Your name" value={reviewer} onChange={(e) => setReviewer(e.target.value)} className="w-40" />
        )}
        <Input aria-label="Note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} className="min-w-48 flex-1" />
        {JUDGEMENTS.map((j) => (
          <Button key={j.value} size="sm" variant={j.value === "case_wrong" ? "destructive" : "outline"} disabled={busy || !reviewer.trim()} onClick={() => send(j.value)}>
            {j.label}
          </Button>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">
        Appended to the run; the recorded score is not changed. "Case is wrong" also flags the case, so its set must be adjudicated again.
      </p>
      {error && (
        <p role="alert" className="text-sm text-bad">
          Not saved: {error}
        </p>
      )}
    </div>
  );
}

function Samples({ ev, reload }: { ev: Evaluation; reload: () => void }) {
  const [onlyFailed, setOnlyFailed] = useState(true);
  const [open, setOpen] = useState<string | null>(null);
  const scorers = ev.scorers.map((s) => s.name);
  const latest = new Map<string, Annotation>();
  for (const a of ev.annotations) latest.set(`${a.sample_id}/${a.epoch}`, a);
  const failed = ev.samples.filter((s) => s.failure !== "none");
  const rows = onlyFailed ? failed : ev.samples;
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          Samples <span className="font-normal text-muted-foreground">{rows.length} of {ev.samples.length}</span>
        </CardTitle>
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input type="checkbox" className="size-4" checked={onlyFailed} onChange={(e) => setOnlyFailed(e.target.checked)} />
          Failed only ({failed.length})
        </label>
      </CardHeader>
      {rows.length === 0 ? (
        <CardContent className="text-muted-foreground">No failed samples in this run.</CardContent>
      ) : (
        <Table>
          <THead>
            <TR>
              <TH>Sample</TH>
              <TH>Failure</TH>
              {scorers.map((s) => (
                <TH key={s}>{s.replace(/_/g, " ")}</TH>
              ))}
              <TH className="text-right">Tool calls</TH>
              <TH className="text-right">Tokens</TH>
              <TH className="text-right">Seconds</TH>
              <TH>Review</TH>
            </TR>
          </THead>
          <TBody>
            {rows.map((s) => {
              const key = `${s.sample_id}/${s.epoch}`;
              const note = latest.get(key);
              return [
                <TR key={key}>
                  <TD>
                    <Mono className="break-normal whitespace-nowrap">{s.sample_id}</Mono>
                    {s.epoch > 1 && <span className="text-xs text-muted-foreground"> epoch {s.epoch}</span>}
                  </TD>
                  <TD>{s.failure === "none" ? <Badge tone="good">passed</Badge> : <Badge tone="bad">{s.failure}</Badge>}</TD>
                  {scorers.map((n) => {
                    const v = s.scores[n];
                    return (
                      <TD key={n}>
                        <Score value={v} />
                      </TD>
                    );
                  })}
                  <TD className="text-right tabular-nums">{s.tool_calls}</TD>
                  <TD className="text-right tabular-nums">{s.tokens.total ?? ""}</TD>
                  <TD className="text-right tabular-nums">{num(s.duration_seconds)}</TD>
                  <TD className="whitespace-nowrap">
                    {note && <Badge tone={note.judgement === "agree" ? "neutral" : "warn"}>{note.judgement.replace("_", " ")}</Badge>}{" "}
                    <Button size="sm" variant="ghost" aria-expanded={open === key} onClick={() => setOpen(open === key ? null : key)}>
                      {open === key ? "Close" : "Review"}
                    </Button>
                    {/* In the page, not a title attribute: a hover tooltip never reaches a keyboard or a touch screen. */}
                    {note && (
                      <div className="max-w-56 text-xs whitespace-normal text-muted-foreground">
                        {note.reviewer}
                        {note.note ? `: ${note.note}` : ""}
                      </div>
                    )}
                  </TD>
                </TR>,
                open === key && (
                  <tr key={`${key}-review`} className="border-b border-border bg-muted/40">
                    <td colSpan={scorers.length + 6} className="px-3 py-3">
                      <AnnotateRow
                        run={ev.run_id}
                        sample={s}
                        onDone={() => {
                          setOpen(null);
                          reload();
                        }}
                      />
                    </td>
                  </tr>
                ),
              ];
            })}
          </TBody>
        </Table>
      )}
    </Card>
  );
}

export function EvaluationDetail() {
  const { id = "" } = useParams();
  const state = useLoad(() => api.evaluation(id), [id]);
  return (
    <Gate state={state}>
      {(ev) => {
        const res = ev.execution.resource ?? {};
        const ok = ev.failure_counts.none ?? 0;
        const joules = typeof res.energy_joules === "number" ? res.energy_joules : null;
        return (
          <>
            <PageHeader title={`Evaluation of ${ev.model.model}`} crumbs={[{ to: "/evaluation", label: "Evaluation" }]} sub={<>Contract v{ev.schema_version}, written {ev.created_at.slice(0, 16).replace("T", " ")} UTC</>}>
              <Button asChild variant="outline">
                <Link to={`/runs/${ev.run_id}`}>Run record</Link>
              </Button>
            </PageHeader>
            <div className="grid gap-4 lg:grid-cols-3">
              <Card>
                <CardHeader>
                  <CardTitle>Model</CardTitle>
                  <LineageBadge kind={ev.model.lineage_kind} />
                </CardHeader>
                <CardContent>
                  <Facts
                    rows={[
                      ["Model string", <Mono>{ev.model.model}</Mono>],
                      ["HF id", ev.model.hf_id ? <Mono>{ev.model.hf_id}</Mono> : "not recorded"],
                      ["LoggedModel", ev.model.mlflow_model_id ? <Mono>{shortId(ev.model.mlflow_model_id)}</Mono> : "none named"],
                      ["Framework", `${ev.framework.name} ${ev.framework.version}`],
                    ]}
                  />
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>Case set</CardTitle>
                  <AdjudicatedBadge value={ev.dataset.adjudicated} />
                </CardHeader>
                <CardContent>
                  <Facts
                    rows={[
                      ["Name", ev.dataset.name],
                      ["Cases", ev.dataset.n_cases],
                      ["Tracking", ev.dataset.tracking === "dvc" ? "DVC" : <Badge tone="warn">not DVC-tracked</Badge>],
                      ["Hash", <Mono>{ev.dataset.hash.slice(0, 23)}…</Mono>],
                      ["Tools", ev.tools.length ? ev.tools.map((t) => `${t.server}@${t.version}`).join(", ") : "none"],
                    ]}
                  />
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>Cost per successful task</CardTitle>
                </CardHeader>
                <CardContent>
                  <Facts
                    rows={[
                      ["Successful", `${ok} of ${ev.samples.length}`],
                      ["Tokens", ok ? num(ev.samples.reduce((n, s) => n + (s.tokens.total ?? 0), 0) / ok) : "no successes"],
                      ["Tool calls", ok ? num(ev.samples.reduce((n, s) => n + s.tool_calls, 0) / ok) : "no successes"],
                      ["Joules", joules === null ? <Badge tone="warn">energy not measured</Badge> : ok ? num(joules / ok) : "no successes"],
                    ]}
                  />
                </CardContent>
              </Card>
              <Card className="lg:col-span-3">
                <CardHeader>
                  <CardTitle>Scorers</CardTitle>
                  <Failures counts={ev.failure_counts} />
                </CardHeader>
                <Table>
                  <THead>
                    <TR>
                      <TH>Scorer</TH>
                      <TH>Version</TH>
                      <TH>Rate</TH>
                      <TH className="text-right">Applicable samples</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {ev.scorers.map((s) => {
                      const get = (m: string) => ev.aggregates.find((a) => a.scorer === s.name && a.metric === m)?.value;
                      const n = get("n_applicable");
                      return (
                        <TR key={s.name}>
                          <TD>{s.name.replace(/_/g, " ")}</TD>
                          <TD>v{s.version}</TD>
                          {/* A rate over zero applicable samples measured nothing; say that, not 0%. */}
                          <TD>{n === 0 ? <span className="text-muted-foreground">not applicable</span> : <Rate value={get("rate")} />}</TD>
                          <TD className="text-right tabular-nums">{n ?? ""}</TD>
                        </TR>
                      );
                    })}
                  </TBody>
                </Table>
              </Card>
              <div className="min-w-0 lg:col-span-3">
                <Samples ev={ev} reload={state.reload} />
              </div>
            </div>
            <p className="mt-3 text-xs text-muted-foreground">
              Run <RunLink id={ev.run_id} /> · artefact evaluation/result-v1.json
            </p>
          </>
        );
      }}
    </Gate>
  );
}
