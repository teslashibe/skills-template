---
name: example
description: Example core skill demonstrating the canonical SKILL.md contract.
owner: teslashibe
connectors: []
policy: {"auto_ship": false, "auto_heal": false}
---

# example

Use this skill as a reference when authoring new skills under `skills/org/<slug>/SKILL.md`.

## Required Frontmatter

- `name`: Unique slug matching the parent directory name.
- `description`: Short summary of what the skill does and when to use it.
- `owner`: Team or handle responsible for maintaining the skill.

## Optional Frontmatter

- `connectors`: List of connector IDs the skill requires.
- `policy`: Automation settings defaulting to `{"auto_ship": false, "auto_heal": false}`.
