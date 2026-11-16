import { useEffect, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Badge, type Tone } from "@/components/ui/badge";
import type { Kind, RunSummary } from "@/lib/api";
import type { Loaded } from "@/lib/hooks";
import { cn, pct, shortId } from "@/lib/utils";

export function PageHeader({ title, sub, children }: { title: string; sub?: ReactNode; children?: ReactNode }) {
  // The tab, the history entry and a screen reader's page announcement all read the title (WCAG 2.4.2).
  useEffect(() => {
    document.title = `${title} · mlops surface`;
  }, [title]);
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {sub && <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{sub}</p>}
      </div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

/** Loading, failure and empty are three different facts; each gets its own line. */
export function Gate<T>({ state, empty, children }: { state: Loaded<T>; empty?: (d: T) => string | false; children: (d: T) => ReactNode }) {
  if (state.error) return <p role="alert" className="rounded-md border border-bad/30 bg-bad/10 p-3 text-sm text-bad">Could not load: {state.error}</p>;
  if (state.data === null) return <p role="status" className="p-3 text-sm text-muted-foreground">Loading…</p>;
  const none = empty?.(state.data);
  if (none) return <p className="rounded-md border border-dashed border-border p-6 text-center text-sm text-muted-foreground">{none}</p>;
  return <>{children(state.data)}</>;
}

const KIND_TONE: Record<Kind, Tone> = { training: "info", evaluation: "good", quantisation: "warn", performance: "neutral", other: "neutral" };
export const KindBadge = ({ kind }: { kind: Kind }) => <Badge tone={KIND_TONE[kind]}>{kind}</Badge>;

const LINEAGE_TONE: Record<string, Tone> = { base: "neutral", finetuned: "info", quantised: "warn" };
export const LineageBadge = ({ kind }: { kind: string | null }) =>
  kind ? <Badge tone={LINEAGE_TONE[kind] ?? "neutral"}>{kind}</Badge> : <Badge tone="bad">no lineage tag</Badge>;

/** Energy is measured, not measured, or the run never said. Never shown as a zero. */
export function EnergyBadge({ run }: { run: Pick<RunSummary, "energy_measured" | "energy_instrument"> }) {
  if (run.energy_measured === true) return <Badge tone="good">{run.energy_instrument ?? "measured"}</Badge>;
  if (run.energy_measured === false) return <Badge tone="warn">not measured</Badge>;
  return <span className="text-muted-foreground">not recorded</span>;
}

export function AdjudicatedBadge({ value }: { value: boolean | null | undefined }) {
  if (value === true) return <Badge tone="good">adjudicated</Badge>;
  if (value === false) return <Badge tone="warn">unadjudicated</Badge>;
  return <Badge>no meta</Badge>;
}

export const Mono = ({ children, className }: { children: ReactNode; className?: string }) => (
  <span className={cn("font-mono text-xs break-all", className)}>{children}</span>
);

export const RunLink = ({ id, children }: { id: string; children?: ReactNode }) => (
  <Link to={`/runs/${id}`} className="font-medium underline-offset-2 hover:underline">
    {children ?? <Mono>{shortId(id)}</Mono>}
  </Link>
);

/** A rate as a number with a bar behind it; the number is the datum, the bar is for scanning a column. */
export function Rate({ value, label }: { value: number | undefined | null; label?: string }) {
  if (value === undefined || value === null) return <span className="text-muted-foreground">n/a</span>;
  return (
    <span className="inline-flex items-center gap-2" title={label}>
      <span className="inline-block h-1.5 w-12 overflow-hidden rounded-full bg-muted" aria-hidden>
        <span className="block h-full bg-info" style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
      </span>
      <span className="tabular-nums">{pct(value)}</span>
    </span>
  );
}

export function Delta({ value }: { value: number | undefined | null }) {
  if (value === undefined || value === null) return <span className="text-muted-foreground">n/a</span>;
  const pts = value * 100;
  const tone = Math.abs(pts) < 0.5 ? "text-muted-foreground" : pts > 0 ? "text-good" : "text-bad";
  return <span className={cn("whitespace-nowrap tabular-nums", tone)}>{`${pts > 0 ? "+" : ""}${pts.toFixed(0)} pts`}</span>;
}

export function Failures({ counts }: { counts: Record<string, number> | null | undefined }) {
  if (!counts) return null;
  const failed = Object.entries(counts).filter(([k, n]) => k !== "none" && n > 0);
  if (!failed.length) return <Badge tone="good">no failures</Badge>;
  return (
    <span className="flex flex-wrap gap-1">
      {failed.map(([k, n]) => (
        <Badge key={k} tone="bad">
          {k} {n}
        </Badge>
      ))}
    </span>
  );
}

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="min-w-0">{v}</dd>
        </div>
      ))}
    </dl>
  );
}
