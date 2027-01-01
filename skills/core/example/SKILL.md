---
name: example
description: Reference core skill demonstrating the canonical Camp skill contract.
owner: core
connectors: []
policy:
  auto_ship: false
  auto_heal: false
---

# Example Skill

Use this skill as a structural reference when creating new workspace skills under `skills/org/<slug>/SKILL.md`.

## When to Use

Copy this directory when defining a reusable workflow, operational runbook, or integration playbook for your organization.

## Instructions

1. Create a new directory at `skills/org/<slug>/` using a lowercase kebab-case slug.
2. Add `SKILL.md` with YAML frontmatter matching the directory `<slug>` in `name`.
3. Set `description` to a concise summary of what the skill accomplishes and `owner` to the maintaining team or handle.
4. Add optional `connectors` and `policy` settings only when needed by the workflow.
5. Run `python3 scripts/validate_skills.py` before opening a pull request.
