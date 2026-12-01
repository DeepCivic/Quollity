import { ExternalLink } from "lucide-react";
import { Facts, Gate, Mono, PageHeader } from "@/components/bits";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, type NotebookListing } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { bytes, when } from "@/lib/utils";

/** The hub signs people in itself, so the link leaves this page; a new tab keeps the surface where it was. */
function HubLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 underline underline-offset-2">
      {children}
      <ExternalLink className="size-3.5" aria-hidden />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

function Where({ d }: { d: NotebookListing }) {
  const image = d.image;
  return (
    <Facts
      rows={[
        [
          "Team hub",
          d.hub ? (
            <HubLink href={`${d.hub}/hub/`}>{d.hub}</HubLink>
          ) : (
            <span className="text-muted-foreground">
              none set. Start the surface with <Mono>--notebooks-url</Mono> to link one
            </span>
          ),
        ],
        ["On this machine", <Mono key="cmd">uv run quollity notebook</Mono>],
        [
          "This checkout's image",
          image ? (
            <span className="flex flex-wrap items-center gap-2">
              <Mono>{image.tag}</Mono>
              {image.built === null ? (
                <Badge>podman not reachable</Badge>
              ) : image.built ? (
                <Badge tone="good">built</Badge>
              ) : (
                <Badge tone="warn">not built: the first start builds it (about 5 GB)</Badge>
              )}
            </span>
          ) : (
            <span className="text-muted-foreground">not inside the repository</span>
          ),
        ],
      ]}
    />
  );
}

export function Notebooks() {
  const listing = useLoad(api.notebooks, []);
  return (
    <>
      <PageHeader
        title="Notebooks"
        sub="JupyterLab in the project's own environment: data read-only at /quollity/input, notebooks kept in notebooks/. On a team hub each member's own folder is their own volume and is not listed here."
      />
      <Gate state={listing}>
        {(d) => (
          <div className="space-y-6">
            <Card className="p-4">
              <Where d={d} />
            </Card>

            <section aria-labelledby="nb-h" className="space-y-2">
              <h2 id="nb-h" className="text-base font-semibold">
                Notebooks in <Mono>{d.folder}</Mono>
              </h2>
              {d.notebooks.length ? (
                <Card>
                  <Table>
                    <THead>
                      <TR>
                        <TH>Notebook</TH>
                        <TH>Size</TH>
                        <TH>Modified</TH>
                      </TR>
                    </THead>
                    <TBody>
                      {d.notebooks.map((n) => (
                        <TR key={n.path}>
                          <TD className="break-all">{n.url ? <HubLink href={n.url}>{n.path}</HubLink> : <Mono>{n.path}</Mono>}</TD>
                          <TD className="whitespace-nowrap tabular-nums">{bytes(n.size)}</TD>
                          <TD className="whitespace-nowrap tabular-nums">{when(n.modified)}</TD>
                        </TR>
                      ))}
                    </TBody>
                  </Table>
                  {d.truncated && <p className="p-3 text-sm text-muted-foreground">Only the first {d.notebooks.length} are listed.</p>}
                </Card>
              ) : (
                <p className="rounded-md border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
                  No notebooks in <Mono>{d.folder}</Mono> yet.
                </p>
              )}
            </section>
          </div>
        )}
      </Gate>
    </>
  );
}
