# Job benchmark

Seven real jobs for harness experiments (context masking, prompt caching,
token caps). Each job is a `blueclaw test` case: the agent gets a goal and,
for most jobs, a fixture directory copied into its workspace. A script in
`checks/` then decides pass or fail. The model never grades itself.

| Job | What the agent does |
|-----|---------------------|
| research summary | researches observation masking and writes `summary.md` |
| bugfix-small | fixes a bug so `textstats` unit tests pass |
| data-report | turns `sales.csv` into a JSON report |
| chain-stepwise | follows a chain of small files to a final answer |
| audit-stepwise | reads 20 service configs one by one to find port clashes and debug flags |
| chain-big | follows a 20-hop chain through ~6K-char log files |
| bugfix-long | fixes bugs across the `inventory` package until tests pass |

## Setup

Generate the fixtures first. The chain-big logs are gitignored, so a fresh
clone fails that job until you run this:

```bash
python scripts/jobs/gen_fixtures.py
```

Generation is deterministic (seed 7), so the answers in `checks/` stay valid.

## Run

Each file in `variants/` is a full `blueclaw.yaml` for one experiment arm.
`defaults.yaml` uses the shipped defaults; the others override masking,
caching or model settings.

```bash
BLUECLAW_CONFIG=scripts/jobs/variants/defaults.yaml \
  blueclaw test scripts/jobs/jobs.yaml
```

Each job runs 4 times. Artifacts land in `~/blueclaw/test-runs/<invocation>/`.

## Score

```bash
python scripts/jobs/score.py \
  defaults=$HOME/blueclaw/test-runs/<invocation> \
  nomask=$HOME/blueclaw/test-runs/<other-invocation>
```

Each argument is `LABEL=DIR` (or just `DIR`, labelled by its folder name).

For each job, `score.py` reports passes/runs and per-run means of tool steps,
prompt tokens (input plus cache reads and writes), output tokens, cache reads,
masked characters and cost. Runs that crashed are rebuilt from `events.jsonl`
and marked "recomputed".
