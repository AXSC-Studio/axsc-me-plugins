# develonica-loop

Turn labeled GitHub Issues into merged PRs while you sleep — with the stop button held outside the model.

> Experimental (0.2.x). Dogfooded on a private test app first.

## Install

```bash
claude plugin marketplace add AXSC-Studio/develonica-io-plugins
claude plugin install develonica-loop@develonica-io-plugins --scope project
```

Or in Claude Code: `/plugin install develonica-loop --marketplace AXSC-Studio/develonica-io-plugins`

## How one Issue runs

```
pick (loop:ready, dependencies closed)
 → definer writes failing tests       tests/acceptance/issue-N/ , tests/e2e/issue-N-*.spec.ts
 → runner checks RED by machine        (tests must fail before any code)
 → executor builds                     (cannot touch tests, specs, package.json, CI, loop/)
 → machine judge                       protected paths · test changes · deletions · tests · lint/type/unit
 → push, PR, wait for required checks  check · e2e · loop-guard
 → merge only if main has a ruleset    else the green PR waits for a human (loop:human)
```

Three ways to end: **achieved** (merged), **to a human** (deletion, suspected cheating, no ruleset → `loop:human` / `loop:isolated`), **stop all** (isolations in a row, auth failure, `loop/state/STOP`). Hitting a usage limit is a reason to wait, not to stop.

## What is enforced, and by whom

| Layer | Holder | Can the model skip it? |
|---|---|---|
| 1. PreToolUse hook (`hooks/guard.py`) | this plugin | Yes, if the plugin is disabled or hooks are skipped — first fence only |
| 2. `--allowedTools` and roles (`LOOP_ROLE`) | runner | No (set by the runner process) |
| 3. Machine judge | runner | No |
| 4. Required checks (`check`, `e2e`, `loop-guard`) | GitHub CI | No |
| 5. Ruleset on `main` (PR required, checks, no force push/delete) | GitHub | No |

## Known gaps (honest list)

- **No OS sandbox.** A role can write a test file and run it with `npx vitest`, which executes arbitrary code as your user. The runner hides git/gh credentials from roles and from its own checks (empty `HOME`/`GH_CONFIG_DIR`, no global git config), and the GitHub ruleset still decides merges — but a test file could still read files in your home folder. Run the loop in a container or a separate OS user if that matters to you.
- The hook is the first fence only. The allow-list judge (only `src/`, `tests/unit/`, `public/` and the Issue's own new tests may change), the oracle count check (every `ACn` of the Issue must be in a passing test name), and the CI `loop-guard` (run from `main`, never from the PR) are what make cheating fail.
- "Already done" Issues (tests pass before any code) are merged as **tests-only PRs**, recorded separately.

## Use

```bash
# once per repo (see skills/loop-setup)
cp ${CLAUDE_PLUGIN_ROOT}/templates/config.json loop/config.json
# run (keeps the Mac awake while running)
caffeinate -i python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/runner.py --repo .
# report
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/report.py --repo .
```

Self-test of the fence: `python3 -I tests/guard_selftest.py`

## Skills

- `loop-setup` — prepare a repo (config, labels, CI guard, ruleset)
- `loop-issue` — write Issues a loop can finish
- `loop-run` — start, watch, stop, resume
- `loop-report` — results and the north-star metric (achieved with zero human input per week)

License: MIT
