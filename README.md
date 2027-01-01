# skills-template

`teslashibe/skills-template` is the canonical upstream template for an organization's `<org>/skills` repository in S'more Camp. Every Camp workspace pairs with a dedicated `<org>/skills` repository that stores shared upstream skills alongside organization-specific workflows.

## Forking `<org>/skills`

1. Fork `teslashibe/skills-template` on GitHub into your organization and name the repository `skills` (`<org>/skills`).
2. Keep `skills.json` at the repository root with `"upstream": "teslashibe/skills-template"` so sync automation and validators know which upstream template backs the repository.
3. Add organization-owned skills under `skills/org/<slug>/SKILL.md` through pull requests.

## Repository Layout

```text
skills.json
skills/
  core/
    example/
      SKILL.md
  org/
    .gitkeep
scripts/
  validate_skills.py
tests/
  test_validate_skills.py
.smore-camp/
  ci.yaml
```

`skills.json` defines the repository contract at the root:

```json
{
  "schema_version": 1,
  "upstream": "teslashibe/skills-template",
  "core_dir": "skills/core",
  "org_dir": "skills/org"
}
```

## Keeping `skills/core` and `skills/org` Separated on Upstream Sync

The skill tree is split into two distinct directories so forks can pull upstream improvements cleanly without merge conflicts:

- `skills/core/<slug>/SKILL.md` contains shared core skills maintained in `teslashibe/skills-template`. Do not modify or add files inside `skills/core` directly in your `<org>/skills` fork, because upstream syncs replace or fast-forward `skills/core` from `teslashibe/skills-template`.
- `skills/org/<slug>/SKILL.md` contains skills owned by your workspace (`skills/org/.gitkeep` keeps the directory tracked before you add your first skill). Upstream syncs never overwrite or delete anything inside `skills/org`.

To pull updates from `teslashibe/skills-template` into your fork:

```bash
git remote add upstream https://github.com/teslashibe/skills-template.git
git fetch upstream
git merge upstream/main
python3 scripts/validate_skills.py
```

Skill names must be unique across both `skills/core` and `skills/org`. Running `python3 scripts/validate_skills.py` after an upstream sync verifies that no core update collides with an existing skill in `skills/org`.

## Read-Only Workspace Mounts on Webhook Push

Camp connects to `<org>/skills` via a GitHub push webhook:

1. When a pull request merges or commits are pushed to the default branch of `<org>/skills`, GitHub sends a push webhook event to Camp.
2. Camp fetches the updated commit, verifies the repository contract, and refreshes the workspace's skill snapshot.
3. Camp mounts `<org>/skills` read-only into agent execution environments so every run has immediate access to both `skills/core` and `skills/org` without allowing in-place edits to the mounted skill files.

All changes to skills flow through version-controlled commits and CI in `<org>/skills` rather than runtime mutations inside a workspace.

## Authoring Skills

Create a folder at `skills/org/<slug>/` using a lowercase kebab-case slug and add `SKILL.md` inside it. The frontmatter `name` must match `<slug>` exactly.

Required frontmatter fields:

- `name` — lowercase kebab-case slug matching the parent directory name.
- `description` — short summary of what the skill does and when agents should load it.
- `owner` — team or handle responsible for maintaining the skill.

Optional frontmatter fields:

- `connectors` — list of connector IDs used by the skill (for example `["github", "slack"]`).
- `policy` — execution policy flags with shape `{"auto_ship": false, "auto_heal": false}`.

Example `skills/org/incident-triage/SKILL.md`:

```markdown
---
name: incident-triage
description: Triage production alerts, gather service telemetry, and post a status summary.
owner: sre
connectors:
  - github
  - slack
policy:
  auto_ship: false
  auto_heal: false
---

## Goal

Collect recent deployment and error context for an alert and post a structured summary.
```

## Local Validation and CI

Validate the repository contract and run the unit test suite using Python 3's standard library:

```bash
python3 scripts/validate_skills.py
python3 -m unittest discover -s tests
```

`.smore-camp/ci.yaml` runs both commands with `auto: false` on every check run.
