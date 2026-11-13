import { defineConfig } from "@playwright/test";

const PORT = 8611;
const RECORD = "web/e2e/.record";

// The real server over a synthetic record (tests/fixtures/record.py), seeded fresh each run.
// The tests write (verdicts, annotations), so they run in order against one server.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  fullyParallel: false,
  reporter: "list",
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "off" },
  webServer: {
    cwd: "..",
    command:
      `rm -rf ${RECORD} && uv run --no-sync python -m tests.fixtures.record ${RECORD} && ` +
      `MLFLOW_TRACKING_URI=sqlite:///$PWD/${RECORD}/mlflow.db uv run --no-sync mlops surface --port ${PORT} --evalsets-dir ${RECORD}/evalsets`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
