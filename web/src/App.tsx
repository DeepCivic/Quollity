import { Activity, Boxes, ClipboardCheck, Database, FolderKanban, Gauge, Layers, ListChecks, Minimize2, NotebookPen, Play } from "lucide-react";
import { useEffect, useRef } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { Mono, PageHeader } from "@/components/bits";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { Adjudication, AdjudicationSet } from "@/pages/Adjudication";
import { Compare } from "@/pages/Compare";
import { Connections } from "@/pages/Connections";
import { Datasets } from "@/pages/Datasets";
import { EvaluationDetail, Evaluations } from "@/pages/Evaluation";
import { Jobs } from "@/pages/Jobs";
import { Models } from "@/pages/Models";
import { Notebooks } from "@/pages/Notebooks";
import { Performance } from "@/pages/Performance";
import { Projects } from "@/pages/Projects";
import { Quantisation } from "@/pages/Quantisation";
import { RunDetailPage, Runs } from "@/pages/Runs";

const NAV = [
  { to: "/projects", label: "Projects", icon: FolderKanban },
  { to: "/jobs", label: "Jobs", icon: Play },
  { to: "/", label: "Runs", icon: Activity },
  { to: "/models", label: "Models", icon: Boxes },
  { to: "/evaluation", label: "Evaluation", icon: ListChecks },
  { to: "/quantisation", label: "Quantisation", icon: Minimize2 },
  { to: "/performance", label: "Performance", icon: Gauge },
  { to: "/datasets", label: "Datasets", icon: Layers },
  { to: "/notebooks", label: "Notebooks", icon: NotebookPen },
  { to: "/adjudication", label: "Adjudication", icon: ClipboardCheck },
  { to: "/connections", label: "Connections", icon: Database },
];

/** A client-side route change moves no focus by itself, so a keyboard or screen-reader user
    is left on the link they pressed. Move focus to the new page's content; not on first load. */
function useFocusOnNavigate() {
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) first.current = false;
    else main.current?.focus();
  }, [pathname]);
  return main;
}

export function App() {
  const health = useLoad(api.health, []);
  const main = useFocusOnNavigate();
  return (
    <div className="mx-auto flex min-h-screen max-w-[1400px] flex-col md:flex-row">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-10 focus:rounded-md focus:bg-primary focus:px-3 focus:py-2 focus:text-sm focus:text-primary-foreground"
      >
        Skip to content
      </a>
      {/* Fixed beside the content on a wide screen: the tables are long, and the sections should not scroll away. */}
      <header className="shrink-0 border-b border-border p-3 md:sticky md:top-0 md:h-screen md:w-52 md:self-start md:overflow-y-auto md:border-r md:border-b-0">
        <div className="mb-3 px-2 text-sm font-semibold">quollity surface</div>
        <nav aria-label="Sections" className="flex flex-wrap gap-1 md:flex-col">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                cn("flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-accent", isActive && "bg-accent font-medium")
              }
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </NavLink>
          ))}
        </nav>
        {health.data && (
          <div className="mt-4 hidden space-y-1 px-2 text-xs text-muted-foreground md:block">
            <div>record</div>
            <Mono>{health.data.tracking_uri}</Mono>
          </div>
        )}
      </header>
      <main id="main" ref={main} tabIndex={-1} className="min-w-0 flex-1 p-4 md:p-6">
        <Routes>
          <Route path="/" element={<Runs />} />
          <Route path="/runs/:id" element={<RunDetailPage />} />
          <Route path="/models" element={<Models />} />
          <Route path="/evaluation" element={<Evaluations />} />
          <Route path="/evaluation/:id" element={<EvaluationDetail />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/quantisation" element={<Quantisation />} />
          <Route path="/performance" element={<Performance />} />
          <Route path="/adjudication" element={<Adjudication />} />
          <Route path="/adjudication/:name" element={<AdjudicationSet />} />
          <Route path="/datasets" element={<Datasets />} />
          <Route path="/notebooks" element={<Notebooks />} />
          <Route path="/connections" element={<Connections />} />
          <Route path="/projects" element={<Projects />} />
          <Route path="/jobs" element={<Jobs />} />
          <Route path="*" element={<PageHeader title="No such page" sub="Nothing is served at this address." />} />
        </Routes>
      </main>
    </div>
  );
}
