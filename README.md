# skills-template

Canonical, forkable `<org>/skills` template repository for S'more Camp workspaces.

## Repository layout

- `skills.json` declares the schema version, upstream repository, and core/org directories.
- `skills/core/<slug>/SKILL.md` holds upstream core skills maintained in `teslashibe/skills-template` (starts with `skills/core/example/SKILL.md`).
- `skills/org/<slug>/SKILL.md` holds workspace-owned skills that are kept separate from upstream syncs (starts with `skills/org/.gitkeep`).
- `scripts/validate_skills.py` validates `skills.json`, frontmatter fields, slug/directory matching, and duplicate skill names using only the Python 3 standard library.
- `tests/test_validate_skills.py` verifies valid and invalid skill contracts with `unittest`.
- `.smore-camp/ci.yaml` defines manual CI checks (`auto: false`) under `checks:`.

## Fork `<org>/skills`

1. Fork `teslashibe/skills-template` into your organization as `<org>/skills`.
2. Keep `skills.json` at the repository root pointing `upstream` to `teslashibe/skills-template`.
3. Add workspace-specific skills under `skills/org/<slug>/SKILL.md`.
4. Leave `skills/core/` for upstream updates so future syncs stay conflict-free.

## Keeping `skills/core` and `skills/org` separated on upstream sync

Upstream syncs update only `skills/core/` (and shared repository tooling when you choose to pull it) while leaving `skills/org/` untouched. Because workspace skills live exclusively under `skills/org/`, you can pull changes from `teslashibe/skills-template` without overwriting local skills.

```sh
git remote add upstream https://github.com/teslashibe/skills-template.git
git fetch upstream
git checkout upstream/main -- skills/core
python3 -B scripts/validate_skills.py
python3 -B -m unittest discover -s tests
```

## How Camp mounts `<org>/skills`

When you push changes to `<org>/skills`, GitHub delivers a push webhook to S'more Camp. Camp fetches the updated commit and mounts the repository read-only into your workspace so agents can discover and follow skills from both `skills/core/` and `skills/org/` without mutating the source repo during a run.

## `SKILL.md` frontmatter contract

Each skill lives in `<base>/<slug>/SKILL.md`, where `<slug>` is lowercase kebab-case and matches `name`.

Required fields:

- `name` — skill slug matching its parent directory name (must be unique across `skills/core` and `skills/org`).
- `description` — short summary of what the skill covers.
- `owner` — team or handle responsible for the skill.

Optional fields:

- `connectors` — list of connector IDs used by the skill.
- `policy` — mapping with boolean `auto_ship` and `auto_heal` flags (defaults shown as `{"auto_ship": false, "auto_heal": false}`).

## Local verification

Run both checks with bytecode generation disabled:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 scripts/validate_skills.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```
