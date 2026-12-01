import { expect, test, type Page } from "@playwright/test";

// Screenshots for a person to look at go here when QUOLLITY_SHOTS is set; otherwise none are taken.
const SHOTS = process.env.QUOLLITY_SHOTS;
const shot = async (page: Page, name: string) => {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
};
const rows = (page: Page) => page.locator("tbody tr");

test("runs: every kind is listed, filtered, and opens to its record", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
  await expect(rows(page)).toHaveCount(9); // 1 training, 2 quantisation, 4 evaluation, 2 performance
  await shot(page, "runs");
  await page.getByRole("tab", { name: /performance/ }).click();
  await expect(rows(page)).toHaveCount(2);
  await expect(page.getByRole("tabpanel", { name: /performance/ })).toBeVisible();
  // The tab pattern's keyboard: an arrow key moves to, and selects, the neighbouring tab.
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByRole("tab", { name: /quantisation/ })).toHaveAttribute("aria-selected", "true");
  await expect(rows(page)).toHaveCount(2);
  await page.keyboard.press("ArrowRight");
  await expect(page.getByText("not measured")).toHaveCount(1);
  await page.getByRole("link", { name: "perf-fixture-q8-c1" }).click();
  await expect(page.getByRole("heading", { name: "perf-fixture-q8-c1" })).toBeVisible();
  await expect(page.getByText("perf/energy_samples.json")).toBeVisible();
  await expect(page.getByText("perf.joules_per_output_token")).toBeVisible();
  await shot(page, "run-detail");
});

test("models: the table reads as the lineage tree", async ({ page }) => {
  await page.goto("/models");
  await expect(rows(page)).toHaveCount(4);
  const names = await rows(page).locator("td:first-child .font-medium").allTextContents();
  expect(names).toEqual(["base-fixture-model", "fixture-sft-adapter", "fixture-q8_0", "fixture-q4_k_m"]);
  await expect(rows(page).nth(2).getByText("quantised")).toBeVisible();
  await expect(rows(page).nth(2).getByText("Q8_0", { exact: true })).toBeVisible();
  await shot(page, "models");
});

test("evaluation: two runs picked are compared sample by sample", async ({ page }) => {
  await page.goto("/evaluation");
  await expect(rows(page)).toHaveCount(4);
  const compare = page.getByRole("button", { name: /Compare/ });
  await expect(compare).toBeDisabled();
  await shot(page, "evaluation");
  await page.getByRole("checkbox", { name: "Compare hf/fixture/model" }).check();
  await page.getByRole("checkbox", { name: "Compare hf/local" }).check();
  await compare.click();
  await expect(page.getByText("12 aligned samples")).toBeVisible();
  await expect(page.getByText("hf/fixture/model")).toBeVisible(); // the older run is A, the baseline
  await expect(page.locator("tbody tr", { hasText: "task completion" }).getByText(/pts/).first()).toBeVisible();
  await shot(page, "compare");
});

test("evaluation detail: a reviewer's judgement is saved beside the score", async ({ page }) => {
  await page.goto("/evaluation");
  await page.locator("tbody tr", { hasText: "hf/fixture/model" }).getByRole("link").click();
  await expect(page.getByRole("heading", { name: "Evaluation of hf/fixture/model" })).toBeVisible();
  await expect(page.getByText("energy not measured")).toBeVisible();
  const failed = await rows(page).filter({ hasText: /wrong_tool|bad_arguments|misread_result|no_abstention/ }).count();
  expect(failed).toBeGreaterThan(0);
  await shot(page, "evaluation-detail");
  await page.getByRole("button", { name: "Review" }).first().click();
  await expect(page.getByRole("button", { name: "Scorer is wrong" })).toBeDisabled(); // no reviewer named yet
  await page.getByLabel("Reviewer").fill("e2e");
  await page.getByLabel("Note").fill("answer was right");
  await page.getByRole("button", { name: "Scorer is wrong" }).click();
  await expect(page.getByText("scorer wrong")).toBeVisible();
  await expect(page.getByText("e2e: answer was right")).toBeVisible(); // who and why, readable without hovering
  await page.reload();
  await expect(page.getByText("scorer wrong")).toBeVisible(); // it came from the record, not page state
});

test("quantisation: each GGUF against its parent, and energy never shown as zero", async ({ page }) => {
  await page.goto("/quantisation");
  await expect(rows(page)).toHaveCount(2);
  const q4 = page.locator("tbody tr", { hasText: "fixture-q4_k_m" });
  await expect(q4.getByText("fixture-sft-adapter")).toBeVisible();
  await expect(q4.getByText("not measured")).toBeVisible();
  await expect(q4.getByText(/pts/)).toBeVisible();
  await shot(page, "quantisation");
  await page.locator("tbody tr", { hasText: "fixture-q8_0" }).getByRole("link", { name: "Compare" }).click();
  await expect(page.getByText("12 aligned samples")).toBeVisible();
});

test("performance: the review's measures per run", async ({ page }) => {
  await page.goto("/performance");
  await expect(rows(page)).toHaveCount(2);
  await expect(page.getByRole("columnheader", { name: "TTFT p95 ms" })).toBeVisible();
  await expect(page.locator("tbody tr", { hasText: "fixture-q4" }).getByText("not measured")).toBeVisible();
  await expect(page.locator("tbody tr", { hasText: "fixture-q8" }).getByText("rapl")).toBeVisible();
  await shot(page, "performance");
});

test("adjudication: verdicts, finalise, and a wrong case reopening the set", async ({ page }) => {
  await page.goto("/adjudication");
  await page.getByRole("link", { name: "fixture-set" }).click();
  const finalise = page.getByRole("button", { name: "Finalise" });
  await expect(page.getByText("12 pending")).toBeVisible();
  await expect(finalise).toBeDisabled();
  await page.getByLabel("Reviewer").fill("e2e");
  await shot(page, "adjudication");

  const reject = page.locator("tbody tr", { hasText: "lookup-001" }).getByRole("button", { name: "Reject" });
  await reject.click();
  const dialog = page.getByRole("dialog", { name: "Reject lookup-001" });
  await expect(dialog.getByLabel("Reason (optional)")).toBeFocused();
  // Cancelling records nothing and puts focus back on the button that asked.
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(reject).toBeFocused();
  await expect(page.getByText("12 pending")).toBeVisible();
  // A saved flag leaves its row in the table, so focus returns to the button that asked.
  const flag = page.locator("tbody tr", { hasText: "lookup-001" }).getByRole("button", { name: "Flag" });
  await flag.click();
  await page.getByRole("dialog", { name: "Flag lookup-001" }).getByRole("button", { name: "Flag case" }).click();
  await expect(page.getByText("1 flagged")).toBeVisible();
  await expect(flag).toBeFocused();
  await reject.click();
  await dialog.getByLabel("Reason (optional)").fill("answer is stale");
  await dialog.getByRole("button", { name: "Reject case" }).click();
  await expect(page.getByText("1 rejected")).toBeVisible();
  await expect(page.locator("tbody tr", { hasText: "lookup-001" })).toHaveCount(0);
  // The rejected row is gone and its button with it: focus goes to the content, not to the document.
  await expect(page.locator("main")).toBeFocused();

  await page.getByRole("button", { name: "Accept all pending" }).click();
  await expect(page.getByText("0 pending")).toBeVisible();
  await expect(finalise).toBeEnabled();
  await finalise.click();
  await expect(page.getByText("adjudicated", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("uv run dvc add data/evalsets/fixture-set")).toBeVisible();

  // Phase 9 write-back: "Case is wrong" on an evaluated sample flags the case and un-adjudicates the set.
  await page.goto("/evaluation");
  await page.locator("tbody tr", { hasText: "openai-api/llamacpp/fixture-q4" }).getByRole("link").click();
  const failedRow = rows(page).filter({ has: page.getByRole("button", { name: "Review" }), hasNotText: "lookup-001" }).first();
  const sampleId = (await failedRow.locator("td").first().innerText()).trim();
  await failedRow.getByRole("button", { name: "Review" }).click();
  await page.getByRole("button", { name: "Case is wrong" }).click();
  await expect(page.getByText("case wrong")).toBeVisible();
  await page.goto("/adjudication/fixture-set");
  await expect(page.getByText("1 flagged")).toBeVisible();
  await expect(page.getByText("unadjudicated").first()).toBeVisible();
  await expect(page.locator("tbody tr", { hasText: sampleId }).getByText("flag", { exact: true })).toBeVisible();
  await expect(finalise).toBeDisabled();
  await shot(page, "adjudication-reopened");
});

test("connections: each is listed with its credentials as set or not, and tested on request", async ({ page }) => {
  await page.goto("/connections");
  await expect(rows(page)).toHaveCount(2);
  await expect(page.getByText("QUOLLITY_E2E_UNSET not set")).toBeVisible();
  // Each Test button is named for its row, and focus stays on it while the check runs.
  const test = page.getByRole("button", { name: "Test store" });
  await test.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "reachable" }).first()).toBeVisible();
  await expect(test).toBeFocused();
  await page.getByRole("button", { name: "Test missing-creds" }).click();
  await expect(page.getByText("not set: QUOLLITY_E2E_UNSET")).toBeVisible();
  await shot(page, "connections");
});

test("datasets: each sidecar with its hash, whether it is pulled, and the runs that used it", async ({ page }) => {
  await page.goto("/datasets");
  await expect(page.getByRole("heading", { name: "Datasets", level: 1 })).toBeVisible();
  const ds = page.locator("section", { has: page.getByRole("heading", { name: "Datasets", level: 2 }) }).locator("tbody tr");
  await expect(ds).toHaveCount(3);
  const sft = ds.filter({ hasText: "fixture-sft" });
  await expect(sft.getByText("present")).toBeVisible();
  await expect(sft.getByRole("link", { name: "fixture-sft" })).toBeVisible(); // the training run that recorded this hash
  await expect(ds.filter({ hasText: "fixture-unused" }).getByText("not pulled")).toBeVisible();
  await expect(ds.filter({ hasText: "fixture-unused" }).getByText("no runs")).toBeVisible();
  await expect(ds.filter({ hasText: "fixture-broken" }).getByText(/unreadable sidecar/)).toBeVisible();
  await expect(page.getByText("womblex.stat_spans@1")).toBeVisible();
  await shot(page, "datasets");
  await sft.getByRole("link", { name: "fixture-sft" }).click();
  await expect(page.getByRole("heading", { name: "fixture-sft" })).toBeVisible();
});

test("notebooks: the team hub and each notebook link into it, in a new tab", async ({ page }) => {
  await page.goto("/notebooks");
  await expect(page.getByRole("heading", { name: "Notebooks", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: /http:\/\/127\.0\.0\.1:4182/ })).toHaveAttribute("href", "http://127.0.0.1:4182/hub/");
  await expect(page.getByText("uv run quollity notebook")).toBeVisible();
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(2); // the checkpoint copy is not listed
  const shared = page.getByRole("link", { name: /shared\/explore\.ipynb/ });
  await expect(shared).toHaveAttribute("href", "http://127.0.0.1:4182/hub/user-redirect/lab/tree/shared/explore.ipynb");
  await expect(shared).toHaveAttribute("target", "_blank");
  await shot(page, "notebooks");
});

test("an unknown run says so instead of showing an empty page", async ({ page }) => {
  await page.goto("/runs/does-not-exist");
  await expect(page.getByRole("alert")).toContainText("Could not load");
});

test("phone width: the page itself never scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  for (const path of ["/", "/models", "/evaluation", "/quantisation", "/performance", "/adjudication/fixture-set", "/datasets", "/notebooks", "/connections"]) {
    await page.goto(path);
    await expect(page.locator("tbody tr").first()).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, path).toBeLessThanOrEqual(0);
  }
  // The two detail pages are reached by link, since their ids are minted by the seed.
  for (const list of ["/evaluation", "/"]) {
    await page.goto(list);
    await page.locator("tbody tr a").first().click();
    await expect(page.locator("dl").first()).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, `detail from ${list}`).toBeLessThanOrEqual(0);
  }
  await shot(page, "runs-phone");
});

// The surface here is not a team server, so the sign-in is stood in for at /api/team: this checks
// the page, and tests/test_surface_team.py checks that the server records the sign-in (backlog R9).
test("team server: the reviewer is the signed-in person, with no name to type", async ({ page }) => {
  await page.route("**/api/team", (route) =>
    route.fulfill({ json: { team: true, user: "member1", is_admin: false, workspaces: ["demo"] } }),
  );
  await page.goto("/adjudication");
  await page.getByRole("link", { name: "fixture-set" }).click();
  await expect(page.getByText("Reviewing as member1")).toBeVisible();
  await expect(page.getByLabel("Reviewer")).toHaveCount(0);

  await page.goto("/evaluation");
  await page.locator("tbody tr", { hasText: "hf/fixture/model" }).getByRole("link").click();
  await page.getByRole("button", { name: "Review" }).first().click();
  await expect(page.getByText("Reviewing as member1")).toBeVisible();
  await expect(page.getByRole("button", { name: "Scorer is wrong" })).toBeEnabled();
});

test("jobs: a command is submitted, runs on this machine, and its log is readable", async ({ page }) => {
  await page.goto("/jobs");
  await expect(page.getByText("No jobs yet")).toBeVisible();
  await page.getByLabel("Arguments").fill("--config 'unclosed");
  await page.getByRole("button", { name: "Submit" }).click();
  await expect(page.getByText(/Not submitted: arguments/)).toBeVisible(); // nothing queued for a bad line

  // A real job: `quollity train --help` starts the command and exits 0 without training anything.
  await page.getByLabel("Arguments").fill("--help");
  await page.getByRole("button", { name: "Submit" }).click();
  await expect(page.getByText(/Submitted j-/)).toBeVisible();
  await expect(rows(page)).toHaveCount(1);
  await expect(rows(page).first()).toContainText("quollity train --help");
  await expect(rows(page).first().getByText("succeeded")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /^Log of j-/ }).click();
  await expect(page.getByText("--max-steps")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Cancel j-/ })).toHaveCount(0); // nothing to cancel once it has ended
  await shot(page, "jobs");

  await page.setViewportSize({ width: 390, height: 800 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, "/jobs at phone width").toBeLessThanOrEqual(0);
});
