import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Gate, Mono, PageHeader } from "@/components/bits";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type Job, type JobState } from "@/lib/api";
import { useLoad } from "@/lib/hooks";

const KINDS = ["train", "eval", "quantise", "perf"] as const;
const STATE_TONE: Record<JobState, Tone> = { queued: "neutral", running: "info", succeeded: "good", failed: "bad", cancelled: "warn" };
const LIVE: JobState[] = ["queued", "running"];

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "—");

/** `quollity <kind> <args>`, as the job will run it. Arguments are split like a shell would, never run by one. */
function SubmitForm({ onDone }: { onDone: () => void }) {
  const [kind, setKind] = useState<string>("train");
  const [args, setArgs] = useState("");
  const [backend, setBackend] = useState<"local" | "cloud">("local");
  const [gpus, setGpus] = useState("");
  const [infra, setInfra] = useState("");
  const [spot, setSpot] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "good" | "bad"; text: string } | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return; // aria-disabled keeps focus on the button, so it does not stop a second press itself
    setBusy(true);
    setMessage(null);
    try {
      const job = await api.submitJob(
        backend === "cloud" ? { kind, args, backend, gpus: gpus.trim(), infra: infra.trim(), spot } : { kind, args, backend },
      );
      setMessage({ tone: "good", text: `Submitted ${job.id}.` });
      setArgs("");
      onDone();
    } catch (err) {
      setMessage({ tone: "bad", text: `Not submitted: ${(err as Error).message}` });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="mb-4 p-4">
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1 text-sm">
          Command
          <select className="h-9 rounded-md border border-border bg-background px-2" value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                quollity {k}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          Where
          <select
            className="h-9 rounded-md border border-border bg-background px-2"
            value={backend}
            onChange={(e) => setBackend(e.target.value as "local" | "cloud")}
          >
            <option value="local">This machine</option>
            <option value="cloud">Cloud (SkyPilot)</option>
          </select>
        </label>
        <label className="flex min-w-64 flex-1 flex-col gap-1 text-sm">
          Arguments
          <Input value={args} onChange={(e) => setArgs(e.target.value)} placeholder="--config src/quollity/train/configs/example.yaml" className="font-mono" />
        </label>
        {backend === "cloud" && (
          <>
            <label className="flex flex-col gap-1 text-sm">
              GPUs
              <Input value={gpus} onChange={(e) => setGpus(e.target.value)} placeholder="A100:1" className="w-28 font-mono" />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              Provider
              <Input value={infra} onChange={(e) => setInfra(e.target.value)} placeholder="runpod" className="w-32 font-mono" />
            </label>
            <label className="flex h-9 items-center gap-2 text-sm">
              <input type="checkbox" checked={spot} onChange={(e) => setSpot(e.target.checked)} />
              Spot
            </label>
          </>
        )}
        <Button type="submit" aria-disabled={busy}>
          {busy ? "Submitting…" : "Submit"}
        </Button>
      </form>
      <div role="status" className="mt-2 text-sm">
        {message && <span className={message.tone === "bad" ? "text-bad" : "text-good"}>{message.text}</span>}
      </div>
    </Card>
  );
}

function LogView({ id }: { id: string }) {
  const log = useLoad(() => api.jobLog(id, 200), [id]);
  return (
    <Gate state={log}>
      {(l) => <pre className="max-h-80 overflow-auto rounded-md bg-muted p-2 text-xs whitespace-pre-wrap">{l.log || "No output yet."}</pre>}
    </Gate>
  );
}

function JobRow({ job, onChange }: { job: Job; onChange: () => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cancel = () =>
    api.cancelJob(job.id).then(
      () => onChange(),
      (e: Error) => setError(e.message),
    );
  return (
    <>
      <TR>
        <TD>
          <Mono>{job.id}</Mono>
        </TD>
        <TD>
          <Mono>
            quollity {job.kind} {job.args.join(" ")}
          </Mono>
          {job.backend === "cloud" && (
            <div className="mt-1">
              <Badge tone="info">cloud</Badge>
            </div>
          )}
        </TD>
        <TD>
          <Badge tone={STATE_TONE[job.state]}>{job.state}</Badge>
          {job.detail && <div className="mt-1 text-xs text-muted-foreground">{job.detail}</div>}
        </TD>
        <TD>{job.submitted_by}</TD>
        <TD className="text-xs">
          <div>submitted {when(job.created)}</div>
          {job.started && <div>started {when(job.started)}</div>}
          {job.finished && <div>finished {when(job.finished)}</div>}
        </TD>
        <TD>
          {job.runs.length ? (
            job.runs.map((r) => (
              <div key={r}>
                <Link to={`/runs/${r}`} className="underline">
                  <Mono>{r.slice(0, 12)}</Mono>
                </Link>
              </div>
            ))
          ) : (
            <span className="text-muted-foreground">none yet</span>
          )}
        </TD>
        <TD>
          <div className="flex flex-wrap gap-1">
            <Button size="sm" variant="outline" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label={`Log of ${job.id}`}>
              {open ? "Hide log" : "Log"}
            </Button>
            {LIVE.includes(job.state) && (
              <Button size="sm" variant="destructive" onClick={cancel} aria-label={`Cancel ${job.id}`}>
                Cancel
              </Button>
            )}
          </div>
          {error && (
            <span role="alert" className="text-xs text-bad">
              {error}
            </span>
          )}
        </TD>
      </TR>
      {open && (
        <TR>
          <TD colSpan={7}>
            <LogView id={job.id} />
          </TD>
        </TR>
      )}
    </>
  );
}

export function Jobs() {
  const jobs = useLoad(api.jobs, []);
  const { reload } = jobs;
  // While anything is queued or running, look again every few seconds; the jobs' own files are the state.
  const live = !!jobs.data?.some((j) => LIVE.includes(j.state));
  useEffect(() => {
    if (!live) return;
    const t = setInterval(reload, 5000);
    return () => clearInterval(t);
  }, [live, reload]);
  return (
    <>
      <PageHeader
        title="Jobs"
        sub="Train, evaluate, quantise or measure as a job: on the machine serving this page, one at a time, or on a cloud machine SkyPilot provisions and removes afterwards. Each run a job starts is linked here."
      />
      <SubmitForm onDone={reload} />
      <Gate state={jobs} empty={(d) => !d.length && "No jobs yet. Submit one above, or with `quollity job submit`."}>
        {(rows) => (
          <Card>
            <Table>
              <THead>
                <TR>
                  <TH>Job</TH>
                  <TH>Command</TH>
                  <TH>State</TH>
                  <TH>By</TH>
                  <TH>When</TH>
                  <TH>Runs</TH>
                  <TH />
                </TR>
              </THead>
              <TBody>
                {rows.map((j) => (
                  <JobRow key={j.id} job={j} onChange={reload} />
                ))}
              </TBody>
            </Table>
          </Card>
        )}
      </Gate>
    </>
  );
}
