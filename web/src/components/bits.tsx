import { useEffect, type ReactNode } from "react";
import { Check, ChevronRight, X } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge, type Tone } from "@/components/ui/badge";
import type { Kind, RunSummary } from "@/lib/api";
import type { Loaded } from "@/lib/hooks";
import { cn, num, pct, shortId } from "@/lib/utils";

export interface Crumb {
  to: string;
  label: string;
}

/** `crumbs` are the pages above this one. A detail page is reached from a list, and the way back should be on the page, not only in the browser. */
export function PageHeader({ title, sub, crumbs, children }: { title: string; sub?: ReactNode; crumbs?: Crumb[]; children?: ReactNode }) {
  // The tab, the history entry and a screen reader's page announcement all read the title (WCAG 2.4.2).
  useEffect(() => {
    document.title = `${title} · quollity surface`;
  }, [title]);
  return (
    <div className="mb-4">
      {crumbs && (
        <nav aria-label="Breadcrumb" className="mb-1 text-sm text-muted-foreground">
          <ol className="flex flex-wrap items-center gap-1.5">
            {crumbs.map((c) => (
              <li key={c.to} className="flex items-center gap-1.5">
                <Link to={c.to} className="underline underline-offset-2 hover:text-foreground">
                  {c.label}
                </Link>
                <ChevronRight className="size-3.5" aria-hidden />
              </li>
            ))}
            <li aria-current="page" className="min-w-0 truncate">
              {title}
            </li>
          </ol>
        </nav>
      )}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold break-words">{title}</h1>
          {sub && <div className="mt-1 max-w-3xl text-sm text-muted-foreground">{sub}</div>}
        </div>
        <div className="flex flex-wrap items-center gap-2">{children}</div>
      </div>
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
  <Link to={`/runs/${id}`} className="font-medium whitespace-nowrap underline-offset-2 hover:underline">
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

/** One sample's score from one scorer. Pass and fail carry a mark as well as a colour, so a column can be scanned without relying on red. */
export function Score({ value }: { value: number | string | undefined | null }) {
  if (typeof value !== "number") return <span className="text-muted-foreground">n/a</span>;
  if (value !== 0 && value !== 1) return <span className="tabular-nums">{num(value)}</span>;
  const Mark = value ? Check : X;
  return (
    <span className={cn("inline-flex items-center gap-1 tabular-nums", value ? "text-good" : "text-bad")}>
      <Mark className="size-3.5" aria-hidden />
      {value}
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
