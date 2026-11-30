import { EnergyBadge, Gate, Mono, PageHeader, RunLink } from "@/components/bits";
import { Card } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { bytes, num, when } from "@/lib/utils";

const COLS: [string, string][] = [
  ["perf.ttft_ms_avg", "TTFT avg ms"],
  ["perf.ttft_ms_p95", "TTFT p95 ms"],
  ["perf.itl_ms_avg", "Inter-token ms"],
  ["perf.request_latency_ms_p95", "Latency p95 ms"],
  ["perf.output_token_throughput_tps_avg", "Tokens/s"],
  ["perf.request_throughput_rps_avg", "Requests/s"],
];

export function Performance() {
  // The list rows carry four headline metrics; this page needs the full set, so it reads each run.
  const runs = useLoad(async () => Promise.all((await api.runs("performance")).map((r) => api.run(r.run_id))), []);
  return (
    <>
      <PageHeader
        title="Performance"
        sub="GenAI-Perf runs against a served model. Energy is whole-package RAPL over the run, so compare runs from the same quiet machine only."
      />
      <Gate state={runs} empty={(d) => !d.length && "No perf runs yet. `quollity serve` a model, then `quollity perf`."}>
        {(rows) => (
          <Card>
            <Table>
              <THead>
                <TR>
                  <TH>Run</TH>
                  <TH>Served model</TH>
                  <TH>Started (UTC)</TH>
                  <TH className="text-right">Concurrency</TH>
                  {COLS.map(([, label]) => (
                    <TH key={label} className="text-right">
                      {label}
                    </TH>
                  ))}
                  <TH className="text-right">Peak server memory</TH>
                  <TH>Energy</TH>
                  <TH className="text-right">J/token</TH>
                </TR>
              </THead>
              <TBody>
                {rows.map((r) => (
                  <TR key={r.run_id}>
                    <TD>
                      <RunLink id={r.run_id}>{r.name}</RunLink>
                    </TD>
                    <TD>
                      <Mono>{r.perf?.model}</Mono>
                    </TD>
                    <TD className="whitespace-nowrap tabular-nums">{when(r.start_time)}</TD>
                    <TD className="text-right tabular-nums">{r.perf?.concurrency}</TD>
                    {COLS.map(([key]) => (
                      <TD key={key} className="text-right tabular-nums">
                        {key in r.all_metrics ? num(r.all_metrics[key]) : <span className="text-muted-foreground">n/a</span>}
                      </TD>
                    ))}
                    <TD className="text-right tabular-nums">
                      {"resource.server_peak_rss_bytes" in r.all_metrics ? bytes(r.all_metrics["resource.server_peak_rss_bytes"]) : <span className="text-muted-foreground">no server pid</span>}
                    </TD>
                    <TD>
                      <EnergyBadge run={r} />
                    </TD>
                    <TD className="text-right tabular-nums">
                      {r.energy_measured ? num(r.all_metrics["perf.joules_per_output_token"]) : <span className="text-muted-foreground">n/a</span>}
                    </TD>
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
