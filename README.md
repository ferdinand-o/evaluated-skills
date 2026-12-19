# evaluated-skills

A collection of Claude skills, shipped as five Claude Code plugins. Every skill comes
with a written specification and an eval suite, and has to prove in a baseline run
that it adds something over the bare model.

> **Language.** The skills, specs and docs are written in German, and skill
> descriptions trigger on German phrases ("neues Feature", "Bug", "Übergabe", …). The
> README, `CONTRIBUTING.md` and the notices are in English. Issues in English or German
> are both fine.

## Repository layout

| Folder | Contents |
| --- | --- |
| `skills/` | the skills (one folder each, with a `SKILL.md`) |
| `specs/` | specifications; Spec 00 is the shared foundation |
| `evals/` | eval definitions and fixtures |
| `evals-templates/` | template measurements outside the eval contract (run with `--evals-dir evals-templates`) |
| `evalkit/` | the shared eval harness |
| `docs/` | conventions, plans, reports (see [`docs/README.md`](docs/README.md)) |
| `.claude/skills/` | generated project copies for working on this repo, never edit by hand |
| `scripts/` | repo tooling, including `sync_skills.py` for the project copies |

## Install as plugins

The repo is a Claude Code marketplace (`.claude-plugin/marketplace.json`) with five
plugins. Four use the repo root as source and load only the skills in their `skills`
list; once installed, skills are namespaced by plugin, e.g. `evaluated-dev:handoff`. From
Claude Code 2.1.275 on, one line per plugin adds marketplace and plugin together:

- `/plugin install evaluated-dev --marketplace ferdinand-o/evaluated-skills` — development, always
  on: architecture-map, code-standards, debug-ledger, decide, deep-review, dev-report, feature-spec,
  handoff,
  rest-api-architect, review-context, sql-schema-architect, subagent-dev, test-first,
  testing-strategy, work-plan.
- `/plugin install evaluated-setup --marketplace ferdinand-o/evaluated-skills` — Claude Code setup,
  **CLI only**: setup-repo and setup-user, available only as `/evaluated-setup:setup-repo`
  and `/evaluated-setup:setup-user`. Both carry `disable-model-invocation`, which claude.ai
  (web) does not know; on the web, add only `evaluated-dev`, `evaluated-ui`, `ui-everything` and `evaluated-knowledge`.
- `/plugin install evaluated-ui --marketplace ferdinand-o/evaluated-skills` — UI, **off by default**
  (`defaultEnabled: false`): mobile-audit. Enable it per frontend repo in that repo's `.claude/settings.json` with
  `"enabledPlugins": {"evaluated-ui@evaluated-skills": true}`; the project setting wins over the
  `false` that the installation writes to the user settings.
- `/plugin install ui-everything --marketplace ferdinand-o/evaluated-skills` — web UI, **off by
  default** (`defaultEnabled: false`): the `web-ui` skill. Unlike the four plugins above, its
  source is another repository, [`ferdinand-o/cc-frontend`](https://github.com/ferdinand-o/cc-frontend)
  (`"source": {"source": "github", "repo": "ferdinand-o/cc-frontend"}`), so the skill is maintained
  there and only referenced here: no copy, no drift. It replaces ui-architect, enterprise-ui and
  motion-landing. Enable it per frontend repo with `"enabledPlugins": {"ui-everything@evaluated-skills": true}`.
  The skill is namespaced `ui-everything:web-ui`.
- `/plugin install evaluated-knowledge --marketplace ferdinand-o/evaluated-skills` — knowledge,
  always on: exercise-forge, explain, human-prose, learning-coach, reddit-research,
  market-analysis, verified-research, visual-summary. reddit-research needs the `arctic-shift` MCP connector and stops with a message if it is missing.

With older versions, first run `/plugin marketplace add ferdinand-o/evaluated-skills`, then
`/plugin install evaluated-dev@evaluated-skills` and so on. New commits arrive with
`/plugin marketplace update evaluated-skills`, followed by `/reload-plugins`.

**In no plugin** are six skills, each with its reason in `.claude-plugin/excluded.json`:

- impl-plan and skill-forge apply only to specs and skills of this collection. They
  exist only as project copies under `.claude/skills/` and load when Claude Code runs
  in this repo.
- cad-parts is excluded because it needs an `stl-cad-server` MCP server.
- ui-architect, enterprise-ui and motion-landing are replaced by `ui-everything`. Folder, spec and
  evals stay in the repo; only the plugin membership is gone.

**Project copies.** `.claude/skills/` holds twelve skills for working on this repo:
impl-plan, skill-forge and ten from `evaluated-dev` (all except code-standards,
rest-api-architect, sql-schema-architect, test-first and work-plan). The original is always `skills/<name>/`;
`scripts/sync_skills.py` mirrors the skills in its `PROJECT_SKILLS` table, and
`python3 scripts/sync_skills.py --check` reports every copy that has drifted. The
committed `.claude/settings.json` turns `evaluated-dev@evaluated-skills` off inside this repo so the
nine skills do not appear twice.

`tests/test_marketplace.py` keeps manifest, `excluded.json` and copies in sync with
`skills/`: a new skill is listed in exactly one `skills` list or, with a reason, in
`.claude-plugin/excluded.json`, otherwise the test fails; skill-forge's lint rule
`plugin-membership` checks the same mapping. The test also checks the skills of the web
plugins against claude.ai's upload rules (frontmatter keys, `<`/`>` and length of the
description, exactly one `SKILL.md` per folder).

## Running the evals

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest                                  # harness unit tests
.venv/bin/python run_evals.py --class contract    # cheap contract evals
.venv/bin/python run_evals.py --skill handoff     # everything for one skill
.venv/bin/python run_evals.py --skill handoff --without-skill   # baseline: same evals, nothing installed
```

Exit codes: `0` all green, `1` at least one eval failed, `2` harness error. With
`--without-skill` it is the other way round: `1` as soon as one eval passes without the
skill (it measures nothing the skill contributes), `0` if all fail. A run in which the
agent did not see the skill (with skill) or saw it anyway (without skill) is `2`, not
a result.

## Routing

Which skill for which occasion — the central matrix from Spec 00 §5. Every description
also carries a delimitation clause against its two strongest competitors.

| Occasion | Responsible | Not |
| --- | --- | --- |
| new feature, codebase exists | feature-spec | brainstorming (your own profile skill, not superpowers: no codebase link), work-plan (the *how* afterwards) |
| bug, failing test | debug-ledger | feature-spec |
| test plan, repo-type question | testing-strategy | test-first (the cycle *during* implementation), feature-spec (produces the test stubs, testing-strategy implements from them) |
| implement new behaviour, regression test after diagnosis | test-first | testing-strategy (which tests are missing), debug-ledger (diagnosis first), superpowers:test-driven-development (doctrine without evidence) |
| review a diff, also a small diff or a path | `/code-review` (built in) | deep-review (on small diffs and paths the same findings at 2.0 to 8.2 times the cost, acceptance B in Spec 28; only when proof per packet is asked for explicitly, a path via `--path`), review-context (collects context and the intended behaviour, does not review) |
| thorough review of a large range or a checkpoint (branch, plan checkpoint, with evidence per packet) | deep-review — on large diffs more findings than `/code-review` at 3.9 to 5.1 times the cost (acceptance B, Spec 28); `plan` states the number of reviews up front | `/code-review` over everything (loses findings in large ranges), review-context, subagent-dev (sets the checkpoints, does not review) |
| ask for the code rules, check conventions, rule block for a task, clean-up mode ("prüfe die Konventionen", "welche Code-Regeln gelten") | code-standards | `/code-review` and deep-review (judge bugs in a diff, do not count against limits), subagent-dev and deep-review (fetch rules and measurements here, count nothing themselves), setup-repo (wires linters and the check command), `/simplify` (cleans code up), architecture-map (import graph, cycles), testing-strategy (which tests are missing) |
| security | `/security-review`, trailofbits | all skills of this collection; deep-review passes focus `security` on to `/security-review` when its scope covers the range and is no security skill |
| UI: style and tokens | ui-architect | enterprise-ui (product UI), motion-landing (motion) |
| UI: product surfaces, tables, forms | enterprise-ui | ui-architect (marketing/brand) |
| landing-page motion | motion-landing | ui-architect (style/tokens), enterprise-ui |
| broken on mobile, "does it work on a phone?" | mobile-audit | enterprise-ui / ui-architect / motion-landing — they *build* mobile with `references/mobile.md`, mobile-audit only checks |
| what people on Reddit think, counted over many threads ("was sagt Reddit zu X") | reddit-research | verified-research (source tiers, primary sources), visual-summary (condenses what exists), the connector directly (one thread or a quick look) |
| is this idea worth building, go/no-go on a concept, which of several concepts first | market-analysis | verified-research (sources facts, passes no judgement), reddit-research (counts voices), feature-spec and brainstorming (spec the decided idea) |
| ad-hoc "summarise this" | visual-summary | dev-report (periodic), handoff (end of session) |
| explain a concept or topic (no code) | explain | learning-coach (session with retrieval), visual-summary (condenses what exists), architecture-map (codebase) |
| implementation plan for a spec | impl-plan | work-plan (other repos), brainstorming (your own profile skill, not superpowers: the spec comes first), subagent-dev (splits and dispatches the finished plan) |
| plan for work in any repo (spec, finding, task) | work-plan | impl-plan (specs of this collection), built-in plan mode (plan only in the conversation), subagent-dev (splits and dispatches the finished plan) |
| own question during the work, "entscheide selbst", "was hast du entschieden", `/decide` | decide | feature-spec (assumptions of a spec draft), work-plan (assumptions of a plan) |
| build or change a skill | skill-forge | skill-creator (outside this collection, its own eval schema), superpowers:writing-skills (discipline skills with pressure scenarios), impl-plan (the plan only) |
| write or rework a text that must not sound like a model | human-prose | setup-writing-style (builds the voice profile, in the user profile), visual-summary (condenses, does not change style), explain (explains, with its own answer contract) |
| end of session, handover | handoff | visual-summary, dev-report |
| set up or check your own Claude Code user scope | setup-user | `/statusline` (status line on request), setup-repo (repo, cloud, CI), handoff (saves the state) |
| set up or check a repo for Claude Code | setup-repo | setup-user (personal user scope), testing-strategy (which tests are missing), `/init` (CLAUDE.md without evidence) |

## Conventions

- [Artifact header and consumer rule](docs/artifact-header.md)
- [Spec 00 — artifact contract, evals, tiers and routing](specs/Spec%2000%20%E2%80%93%20skill-foundation.md)
- [Known limits of the eval harness](docs/known-limits.md)

## License and contributions

[MIT](LICENSE). Parts are adapted from other MIT-licensed projects; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Issues are welcome, pull requests are
not accepted — see [CONTRIBUTING.md](CONTRIBUTING.md).
