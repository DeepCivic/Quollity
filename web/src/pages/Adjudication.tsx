import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AdjudicatedBadge, Gate, Mono, PageHeader } from "@/components/bits";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type Case, type SetStatus } from "@/lib/api";
import { useLoad, useReviewer } from "@/lib/hooks";

function Tally({ st }: { st: SetStatus }) {
  return (
    <span className="flex flex-wrap gap-1">
      <Badge tone={st.n_pending ? "warn" : "neutral"}>{st.n_pending} pending</Badge>
      {st.n_flagged > 0 && <Badge tone="bad">{st.n_flagged} flagged</Badge>}
      <Badge tone="good">{st.n_accepted + st.n_edited} accepted</Badge>
      <Badge>{st.n_rejected} rejected</Badge>
    </span>
  );
}

export function Adjudication() {
  const sets = useLoad(api.evalsets, []);
  return (
    <>
      <PageHeader
        title="Adjudication"
        sub="Case sets on disk. A generated case is a draft until someone has read it; `quollity eval` refuses a set that is not adjudicated."
      />
      <Gate state={sets} empty={(d) => !d.length && "No case sets under the sets directory. `quollity generate` drafts one."}>
        {(rows) => (
          <Card>
            <Table>
              <THead>
                <TR>
                  <TH>Case set</TH>
                  <TH>State</TH>
                  <TH className="text-right">Cases</TH>
                  <TH>Verdicts</TH>
                  <TH>DVC</TH>
                </TR>
              </THead>
              <TBody>
                {rows.map((s) => (
                  <TR key={s.name}>
                    <TD>
                      <Link className="font-medium underline-offset-2 hover:underline" to={`/adjudication/${s.name}`}>
                        {s.name}
                      </Link>
                    </TD>
                    {s.status.error ? (
                      <TD colSpan={4} className="text-bad">
                        Unreadable: {s.status.error}
                      </TD>
                    ) : (
                      <>
                        <TD>
                          <AdjudicatedBadge value={s.status.meta_adjudicated} />
                        </TD>
                        <TD className="text-right tabular-nums">{s.status.n_cases}</TD>
                        <TD>
                          <Tally st={s.status} />
                        </TD>
                        <TD>{s.dvc_tracked ? "tracked" : <Badge tone="warn">not tracked</Badge>}</TD>
                      </>
                    )}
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

const VERDICT_TONE: Record<string, Tone> = { accept: "good", edit: "good", flag: "bad", reject: "neutral" };
const LEVEL_TONE: Record<string, Tone> = { error: "bad", warn: "warn", info: "neutral" };

function Expected({ c }: { c: Case }) {
  const e = c.expected as { tools?: string[]; arguments?: Record<string, unknown>; answer?: string; answers?: string[]; abstain?: boolean; forbidden_tools?: string[] };
  const parts: [string, string][] = [];
  if (e.abstain) parts.push(["should", "decline"]);
  if (e.tools?.length) parts.push(["calls", e.tools.join(", ")]);
  if (e.arguments && Object.keys(e.arguments).length) parts.push(["with", JSON.stringify(e.arguments)]);
  if (e.answer) parts.push(["answers", e.answer]);
  if (e.answers?.length) parts.push(["answers one of", e.answers.join(" | ")]);
  if (e.forbidden_tools?.length) parts.push(["must not call", e.forbidden_tools.join(", ")]);
  return (
    <ul className="space-y-0.5 text-xs">
      {parts.map(([k, v]) => (
        <li key={k}>
          <span className="text-muted-foreground">{k}</span> <Mono>{v}</Mono>
        </li>
      ))}
    </ul>
  );
}

interface Asking {
  id: string;
  verdict: "flag" | "reject";
  opener: HTMLElement;
}

/** Asks why a case is flagged or rejected. The reason is optional, as it was; cancelling records nothing. */
function ReasonDialog({ asking, onClose, onSubmit }: { asking: Asking | null; onClose: () => void; onSubmit: (a: Asking, note?: string) => void }) {
  const label = asking?.verdict === "reject" ? "Reject" : "Flag";
  // Radix returns focus to a Dialog.Trigger, and this dialog has none: one dialog serves
  // every row. So remember the button that asked and hand focus back to it on close.
  const opener = useRef<HTMLElement | null>(null);
  if (asking) opener.current = asking.opener;
  return (
    <Dialog open={asking !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        onCloseAutoFocus={(e) => {
          e.preventDefault();
          opener.current?.focus();
        }}
      >
        <DialogTitle>
          {label} {asking?.id}
        </DialogTitle>
        <DialogDescription>
          {asking?.verdict === "reject" ? "A rejected case leaves the set." : "A flagged case keeps the set from being finalised."} The reason is kept with the case.
        </DialogDescription>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            const note = String(new FormData(e.currentTarget).get("note") ?? "").trim();
            if (asking) onSubmit(asking, note || undefined);
          }}
        >
          <label className="grid gap-1 text-sm">
            Reason (optional)
            <Input name="note" autoComplete="off" />
          </label>
          <div className="flex justify-end gap-2">
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" variant={asking?.verdict === "reject" ? "destructive" : "default"}>
              {label} case
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function AdjudicationSet() {
  const { name = "" } = useParams();
  const state = useLoad(() => api.evalset(name), [name]);
  const [reviewer, setReviewer, signedIn] = useReviewer();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "good" | "bad"; text: string } | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);

  const act = async (what: string, fn: () => Promise<unknown>) => {
    setBusy(true);
    setMessage(null);
    try {
      await fn();
      setMessage({ tone: "good", text: what });
      state.reload();
    } catch (e) {
      setMessage({ tone: "bad", text: `Not saved: ${(e as Error).message}` });
    } finally {
      setBusy(false);
    }
  };
  const who = reviewer.trim();
  const send = (id: string, verdict: string, note?: string) => act(`${id}: ${verdict}.`, () => api.verdicts(name, who, [{ id, verdict, note }]));

  // Saving a flag or reject drops keyboard focus to the document: the dialog has closed, and the button
  // that opened it is disabled while saving and, after a reject, removed with its row. Put focus back once
  // the outcome is on the page: on that button if it is still there, else on the content area.
  const [returnTo, setReturnTo] = useState<{ opener: HTMLElement; data: unknown } | null>(null);
  useEffect(() => {
    if (!returnTo || busy) return;
    // A save is followed by a reload, which is what removes a rejected row; wait for it. A failed save reloads nothing.
    if (state.data === returnTo.data && message?.tone !== "bad") return;
    const { opener } = returnTo;
    (opener.isConnected && !opener.matches(":disabled") ? opener : document.getElementById("main"))?.focus();
    setReturnTo(null);
  }, [returnTo, busy, state.data, message]);

  return (
    <Gate state={state}>
      {(set) => {
        const problems = set.findings.filter((f) => f.level !== "info");
        return (
          <>
            <PageHeader title={set.name} crumbs={[{ to: "/adjudication", label: "Adjudication" }]} sub={<Tally st={set.status} />}>
              <AdjudicatedBadge value={set.status.meta_adjudicated} />
              {signedIn ? (
                <span className="text-sm">
                  Reviewing as <span className="font-medium">{reviewer}</span>
                </span>
              ) : (
                <Input aria-label="Reviewer" placeholder="Your name" value={reviewer} onChange={(e) => setReviewer(e.target.value)} className="w-40" />
              )}
              <Button
                variant="outline"
                disabled={busy || !who || !set.status.pending_ids.length}
                onClick={() => act(`Accepted ${set.status.pending_ids.length} case(s).`, () => api.verdicts(name, who, set.status.pending_ids.map((id) => ({ id, verdict: "accept" }))))}
              >
                Accept all pending
              </Button>
              <Button disabled={busy || !who || !set.status.complete || set.status.meta_adjudicated === true} onClick={() => act("Set finalised: adjudicated.", () => api.finalise(name, who))}>
                Finalise
              </Button>
            </PageHeader>
            {!who && <p className="mb-3 text-sm text-muted-foreground">Enter your name to record verdicts. It is written into each case.</p>}
            {message && (
              <p role="status" className={`mb-3 rounded-md border p-2 text-sm ${message.tone === "good" ? "border-good/30 bg-good/10" : "border-bad/30 bg-bad/10 text-bad"}`}>
                {message.text}
              </p>
            )}
            {set.status.complete && set.status.meta_adjudicated === true && !set.dvc_tracked && (
              <p className="mb-3 rounded-md border border-warn/40 bg-warn/10 p-2 text-sm">
                Adjudicated but not DVC-tracked. Next: <Mono>uv run dvc add data/evalsets/{set.name}</Mono> and commit.
              </p>
            )}
            <ReasonDialog
              asking={asking}
              onClose={() => setAsking(null)}
              onSubmit={(a, note) => {
                setAsking(null);
                setReturnTo({ opener: a.opener, data: state.data });
                void send(a.id, a.verdict, note);
              }}
            />
            <div className="grid gap-4">
              <Card>
                <CardHeader>
                  <CardTitle>
                    Checks <span className="font-normal text-muted-foreground">{problems.length} to look at</span>
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <ul className="space-y-1 text-sm">
                    {set.findings.map((f, i) => (
                      <li key={i} className="flex flex-wrap items-baseline gap-2">
                        <Badge tone={LEVEL_TONE[f.level]}>{f.level}</Badge>
                        <span className="text-muted-foreground">{f.check}</span>
                        {f.case_id && <Mono>{f.case_id}</Mono>}
                        <span>{f.message}</span>
                      </li>
                    ))}
                  </ul>
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>
                    Cases <span className="font-normal text-muted-foreground">{set.cases.length}</span>
                  </CardTitle>
                </CardHeader>
                <Table>
                  <THead>
                    <TR>
                      <TH>Case</TH>
                      <TH>Input</TH>
                      <TH>Expected</TH>
                      <TH>Verdict</TH>
                      <TH>
                        <span className="sr-only">Actions</span>
                      </TH>
                    </TR>
                  </THead>
                  <TBody>
                    {set.cases.map((c) => {
                      const v = c.metadata.adjudication;
                      return (
                        <TR key={c.id}>
                          <TD>
                            <Mono className="break-normal whitespace-nowrap">{c.id}</Mono>
                            <div className="text-xs text-muted-foreground">{c.dimension.replace(/_/g, " ")}</div>
                          </TD>
                          <TD className="max-w-md">{c.input}</TD>
                          <TD>
                            <Expected c={c} />
                          </TD>
                          <TD>
                            {v ? (
                              <>
                                <Badge tone={VERDICT_TONE[v.verdict] ?? "neutral"}>{v.verdict}</Badge>
                                <div className="mt-1 text-xs text-muted-foreground">
                                  {v.reviewer}, {v.date}
                                </div>
                                {(v.note || v.flags?.length) && <div className="text-xs">{v.note ?? v.flags?.[v.flags.length - 1]?.note}</div>}
                              </>
                            ) : (
                              <Badge tone="warn">pending</Badge>
                            )}
                          </TD>
                          <TD>
                            <div className="flex gap-1">
                              <Button size="sm" variant="outline" disabled={busy || !who || v?.verdict === "accept"} onClick={() => void send(c.id, "accept")}>
                                Accept
                              </Button>
                              <Button size="sm" variant="ghost" disabled={busy || !who} onClick={(e) => setAsking({ id: c.id, verdict: "flag", opener: e.currentTarget })}>
                                Flag
                              </Button>
                              <Button size="sm" variant="destructive" disabled={busy || !who} onClick={(e) => setAsking({ id: c.id, verdict: "reject", opener: e.currentTarget })}>
                                Reject
                              </Button>
                            </div>
                          </TD>
                        </TR>
                      );
                    })}
                  </TBody>
                </Table>
              </Card>
            </div>
          </>
        );
      }}
    </Gate>
  );
}
