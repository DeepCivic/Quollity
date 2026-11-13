import { Activity, Boxes, ClipboardCheck, Gauge, ListChecks, Minimize2 } from "lucide-react";
import { NavLink, Route, Routes } from "react-router-dom";
import { Mono } from "@/components/bits";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { Adjudication, AdjudicationSet } from "@/pages/Adjudication";
import { Compare } from "@/pages/Compare";
import { EvaluationDetail, Evaluations } from "@/pages/Evaluation";
import { Models } from "@/pages/Models";
import { Performance } from "@/pages/Performance";
import { Quantisation } from "@/pages/Quantisation";
import { RunDetailPage, Runs } from "@/pages/Runs";

const NAV = [
  { to: "/", label: "Runs", icon: Activity },
  { to: "/models", label: "Models", icon: Boxes },
  { to: "/evaluation", label: "Evaluation", icon: ListChecks },
  { to: "/quantisation", label: "Quantisation", icon: Minimize2 },
  { to: "/performance", label: "Performance", icon: Gauge },
  { to: "/adjudication", label: "Adjudication", icon: ClipboardCheck },
];

export function App() {
  const health = useLoad(api.health, []);
  return (
    <div className="mx-auto flex min-h-screen max-w-[1400px] flex-col md:flex-row">
      <aside className="shrink-0 border-b border-border p-3 md:w-52 md:border-r md:border-b-0">
        <div className="mb-3 px-2 text-sm font-semibold">mlops surface</div>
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
      </aside>
      <main className="min-w-0 flex-1 p-4 md:p-6">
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
          <Route path="*" element={<p className="text-muted-foreground">No such page.</p>} />
        </Routes>
      </main>
    </div>
  );
}
