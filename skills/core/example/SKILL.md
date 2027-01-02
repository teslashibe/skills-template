---
name: example
description: Example core skill demonstrating the canonical S'more Camp skill contract.
owner: teslashibe
connectors: []
policy:
  auto_ship: false
  auto_heal: false
---

# Example Skill

Use this file as a minimal starting point for skills under `skills/core/<slug>/SKILL.md` or `skills/org/<slug>/SKILL.md`.

## Contract

- Store each skill in a directory whose name matches the frontmatter `name`.
- Provide `name`, `description`, and `owner` in the YAML frontmatter.
- Optionally include `connectors` (a list of connector IDs) and `policy` (`auto_ship` and `auto_heal` booleans).
- Verify changes with `python3 -B scripts/validate_skills.py` and `python3 -B -m unittest discover -s tests`.
