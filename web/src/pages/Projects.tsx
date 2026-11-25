import { useState, type FormEvent } from "react";
import { Gate, Mono, PageHeader } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, workspace, type Team } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { when } from "@/lib/utils";

/** Which team the pages ask about. Choosing one reloads, so every page reads the same team. */
function TeamPicker({ team }: { team: Extract<Team, { team: true }> }) {
  const current = workspace.get();
  // A remembered team the person has since left falls back to their first one.
  // Reload only if the choice was stored; with storage blocked that would loop.
  if (team.workspaces.length && (!current || !team.workspaces.includes(current))) {
    workspace.set(team.workspaces[0]);
    if (workspace.get() === team.workspaces[0]) window.location.reload();
  }
  return (
    <div className="flex flex-wrap items-center gap-3 text-sm">
      <span>
        Signed in as <span className="font-medium">{team.user}</span>
      </span>
      {team.workspaces.length > 1 ? (
        <label className="flex items-center gap-2">
          Team
          <select
            className="h-9 rounded-md border border-border bg-background px-2"
            value={current ?? ""}
            onChange={(e) => {
              workspace.set(e.target.value);
              window.location.reload();
            }}
          >
            {team.workspaces.map((w) => (
              <option key={w}>{w}</option>
            ))}
          </select>
        </label>
      ) : (
        team.workspaces[0] && (
          <span>
            Team <Badge>{team.workspaces[0]}</Badge>
          </span>
        )
      )}
    </div>
  );
}

function NewProject({ onCreated }: { onCreated: () => void }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<string | null>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const n = name.trim();
    if (!n || busy) return;
    setBusy(true);
    setError(null);
    setMade(null);
    api.createProject(n).then(
      (p) => (setMade(p.name), setName(""), setBusy(false), onCreated()),
      (err: Error) => (setError(err.message), setBusy(false)),
    );
  };
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-2" aria-label="New project">
      <label className="flex flex-col gap-1 text-sm">
        New project
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="name" required maxLength={500} />
      </label>
      <Button type="submit" aria-disabled={busy}>
        {busy ? "Creating…" : "Create"}
      </Button>
      <div role="status" className="text-sm">
        {made && <span className="text-good">Created {made}.</span>}
      </div>
      {error && (
        <span role="alert" className="text-sm text-bad">
          {error}
        </span>
      )}
    </form>
  );
}

export function Projects() {
  const team = useLoad(api.team, []);
  const projects = useLoad(api.projects, []);
  return (
    <>
      <PageHeader
        title="Projects"
        sub={
          team.data?.team
            ? "Your team's projects (MLflow experiments). Every member can edit every project; deleting one is for team admins."
            : "This record's projects (MLflow experiments). Not a team server, so there is no sign-in and no team."
        }
      />
      <div className="mb-4 flex flex-col gap-4">
        {team.data?.team && <TeamPicker team={team.data} />}
        {team.data?.team && !team.data.workspaces.length ? (
          <p role="status" className="text-sm text-muted-foreground">
            You are not in a team yet. Ask a team admin to add you to its group in Keycloak.
          </p>
        ) : (
          <NewProject onCreated={projects.reload} />
        )}
      </div>
      <Gate state={projects} empty={(d) => !d.length && "No projects yet."}>
        {(rows) => (
          <Card>
            <Table>
              <THead>
                <TR>
                  <TH>Project</TH>
                  <TH>Id</TH>
                  <TH>Created</TH>
                  <TH>Last change</TH>
                </TR>
              </THead>
              <TBody>
                {rows.map((p) => (
                  <TR key={p.experiment_id}>
                    <TD className="font-medium">{p.name}</TD>
                    <TD>
                      <Mono>{p.experiment_id}</Mono>
                    </TD>
                    <TD>{when(p.created)}</TD>
                    <TD>{when(p.updated)}</TD>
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
