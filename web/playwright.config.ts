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
  // Screenshots for a person (QUOLLITY_SHOTS) are taken at 2x; assertions do not depend on it.
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "off", deviceScaleFactor: process.env.QUOLLITY_SHOTS ? 2 : 1 },
  webServer: {
    cwd: "..",
    command:
      `rm -rf ${RECORD} && uv run --no-sync python -m tests.fixtures.record ${RECORD} && ` +
      `printf 'store:\n  url: store\nmissing-creds:\n  url: s3://example-bucket/p\n  env: [QUOLLITY_E2E_UNSET]\n' > ${RECORD}/connections.yaml && mkdir -p ${RECORD}/store && ` +
      `QUOLLITY_CONNECTIONS=$PWD/${RECORD}/connections.yaml QUOLLITY_JOBS_DIR=$PWD/${RECORD}/jobs MLFLOW_TRACKING_URI=sqlite:///$PWD/${RECORD}/mlflow.db uv run --no-sync quollity surface --port ${PORT} --evalsets-dir ${RECORD}/evalsets --data-dir ${RECORD}/data --notebooks-dir ${RECORD}/notebooks --notebooks-url http://127.0.0.1:4182`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
