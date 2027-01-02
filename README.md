# skills-template

Canonical forkable `<org>/skills` template for S'more Camp workspaces.

## Forking `<org>/skills`

1. Fork or clone `teslashibe/skills-template` into your organization as `<org>/skills`.
2. Keep `skills.json` pointed at `"upstream": "teslashibe/skills-template"` so sync automation knows where core updates come from.
3. Add organization-specific skills under `skills/org/<slug>/SKILL.md` instead of editing `skills/core/`.
4. Run the local validator and unit tests before opening a pull request:
   - `python3 scripts/validate_skills.py`
   - `python3 -m unittest discover -s tests`

## Directory Separation on Upstream Sync

- `skills/core/<slug>/SKILL.md` holds shared upstream skills synced cleanly from `teslashibe/skills-template`. Changes there may be replaced during an upstream sync.
- `skills/org/<slug>/SKILL.md` holds workspace-owned skills. Upstream syncs never overwrite files in `skills/org/`.
- Skill names must be unique across both `skills/core/` and `skills/org/` and must match their parent directory slug.

## Repository Manifest

`skills.json` defines the schema version, upstream source, and skill directories:

```json
{
  "schema_version": 1,
  "upstream": "teslashibe/skills-template",
  "core_dir": "skills/core",
  "org_dir": "skills/org"
}
```

## Skill Frontmatter Contract

Each `SKILL.md` starts with YAML frontmatter wrapped in `---` delimiters.

Required fields:
- `name`: Unique lowercase hyphenated slug matching the directory name.
- `description`: Short non-empty summary of what the skill does.
- `owner`: Non-empty team or maintainer identifier.

Optional fields:
- `connectors`: List of unique connector IDs used by the skill.
- `policy`: Boolean flags for `auto_ship` and `auto_heal`, defaulting to `{"auto_ship": false, "auto_heal": false}`.

See `skills/core/example/SKILL.md` for a working example.

## How Camp Mounts `<org>/skills`

When changes are pushed to `<org>/skills`, the webhook notifies S'more Camp and Camp refreshes a read-only mount of the repository for the workspace. Workspaces read skills directly from that mounted snapshot and never mutate the repo from inside the runtime.

## Validation and CI

- `scripts/validate_skills.py` validates `skills.json`, frontmatter fields, slug matching, and duplicate skill names using only the Python 3 standard library.
- `tests/test_validate_skills.py` tests valid and invalid skill contracts with `unittest`.
- `.smore-camp/ci.yaml` configures Camp CI (`auto: false`) with checks for `python3 scripts/validate_skills.py` and `python3 -m unittest discover -s tests`.
