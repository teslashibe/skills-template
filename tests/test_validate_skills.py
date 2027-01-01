import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import validate_skills


def _write_repo_scaffold(root: Path, config: dict[str, object] | None = None) -> None:
    payload = (
        config
        if config is not None
        else {
            "schema_version": 1,
            "upstream": "teslashibe/skills-template",
            "core_dir": "skills/core",
            "org_dir": "skills/org",
        }
    )
    (root / "skills.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    (root / "skills" / "core").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "org").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "org" / ".gitkeep").write_text("", encoding="utf-8")


def _write_skill(root: Path, tier: str, slug: str, lines: list[str]) -> Path:
    skill_dir = root / "skills" / tier / slug
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return skill_file


class ValidateSkillsTests(unittest.TestCase):
    def test_template_repository_passes_validation(self) -> None:
        errors = validate_skills.validate_repo(ROOT_DIR)
        self.assertEqual(errors, [])
        self.assertEqual(validate_skills.main([str(ROOT_DIR)]), 0)

    def test_valid_core_and_org_skills_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_repo_scaffold(repo)
            _write_skill(
                repo,
                "core",
                "example",
                [
                    "---",
                    "name: example",
                    "description: Core reference skill.",
                    "owner: core",
                    "---",
                    "",
                    "Example skill instructions.",
                ],
            )
            _write_skill(
                repo,
                "org",
                "triage-alerts",
                [
                    "---",
                    "name: triage-alerts",
                    'description: "Route incoming alerts: verify and page"',
                    "owner: sre-team",
                    "connectors:",
                    "  - pagerduty",
                    "  - slack",
                    "policy:",
                    "  auto_ship: false",
                    "  auto_heal: true",
                    "---",
                    "",
                    "Triage instructions.",
                ],
            )
            _write_skill(
                repo,
                "org",
                "release-notes",
                [
                    "---",
                    "name: 'release-notes'",
                    "description: 'Draft weekly release notes'",
                    "owner: 'eng-enablement'",
                    'connectors: ["github", "linear"]',
                    'policy: {"auto_ship": false, "auto_heal": false}',
                    "---",
                    "",
                    "Release notes workflow.",
                ],
            )
            _write_skill(
                repo,
                "org",
                "incident-sync",
                [
                    "---",
                    "name: incident-sync",
                    "description: Sync incident channels and status updates.",
                    "owner: ops",
                    "connectors: [slack, statuspage]",
                    "policy: {auto_ship: false, auto_heal: false}",
                    "---",
                    "",
                    "Incident sync workflow.",
                ],
            )
            self.assertEqual(validate_skills.validate_repo(repo), [])

    def test_missing_or_malformed_skills_json_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("skills.json is missing" in err for err in errors))

            (repo / "skills.json").write_text("{invalid json", encoding="utf-8")
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("not valid JSON" in err for err in errors))

    def test_invalid_skills_json_fields_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_repo_scaffold(
                repo,
                {
                    "schema_version": 2,
                    "upstream": "invalid-upstream",
                    "core_dir": "../escape",
                    "org_dir": "skills/missing",
                    "extra": True,
                },
            )
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("schema_version" in err for err in errors))
            self.assertTrue(any("upstream" in err for err in errors))
            self.assertTrue(any("core_dir" in err for err in errors))
            self.assertTrue(any("org_dir" in err for err in errors))
            self.assertTrue(any("unknown key 'extra'" in err for err in errors))

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_repo_scaffold(
                repo,
                {
                    "schema_version": True,
                    "upstream": "teslashibe/skills-template",
                    "core_dir": "skills/core",
                    "org_dir": "skills/core",
                },
            )
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("schema_version" in err for err in errors))
            self.assertTrue(any("distinct non-overlapping" in err for err in errors))

    def test_slug_mismatch_and_directory_contract_violations_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_repo_scaffold(repo)
            _write_skill(
                repo,
                "org",
                "deploy-service",
                [
                    "---",
                    "name: wrong-slug",
                    "description: Mismatched skill slug.",
                    "owner: platform",
                    "---",
                    "",
                    "Body.",
                ],
            )
            (repo / "skills" / "core" / "Bad_Slug").mkdir(parents=True)
            (repo / "skills" / "core" / "stray.txt").write_text("stray", encoding="utf-8")

            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("does not match directory slug" in err for err in errors))
            self.assertTrue(any("lowercase kebab-case slug" in err for err in errors))
            self.assertTrue(any("missing required SKILL.md" in err for err in errors))
            self.assertTrue(any("unexpected non-directory entry" in err for err in errors))

    def test_duplicate_skill_name_across_core_and_org_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_repo_scaffold(repo)
            for tier in ("core", "org"):
                _write_skill(
                    repo,
                    tier,
                    "shared-workflow",
                    [
                        "---",
                        "name: shared-workflow",
                        "description: Skill defined in both core and org.",
                        "owner: team",
                        "---",
                        "",
                        "Body.",
                    ],
                )
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("duplicate skill name 'shared-workflow'" in err for err in errors))
            self.assertTrue(any("duplicate skill directory slug 'shared-workflow'" in err for err in errors))

    def test_invalid_frontmatter_fields_connectors_and_policy_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_repo_scaffold(repo)
            _write_skill(
                repo,
                "org",
                "missing-fields",
                [
                    "---",
                    "name: missing-fields",
                    "description: ''",
                    "unexpected: value",
                    "---",
                ],
            )
            _write_skill(
                repo,
                "org",
                "bad-options",
                [
                    "---",
                    "name: bad-options",
                    "description: Invalid optional fields.",
                    "owner: team",
                    'connectors: ["github", "github", "bad id"]',
                    'policy: {"auto_ship": "false", "extra_flag": true}',
                    "---",
                ],
            )
            _write_skill(
                repo,
                "org",
                "no-frontmatter",
                [
                    "Plain markdown without YAML frontmatter.",
                ],
            )

            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("missing required frontmatter field 'owner'" in err for err in errors))
            self.assertTrue(any("'description' must be a non-empty string" in err for err in errors))
            self.assertTrue(any("unknown frontmatter field 'unexpected'" in err for err in errors))
            self.assertTrue(any("duplicate connector ID 'github'" in err for err in errors))
            self.assertTrue(any("non-empty connector ID string" in err for err in errors))
            self.assertTrue(any("policy missing required field 'auto_heal'" in err for err in errors))
            self.assertTrue(any("policy contains unknown field 'extra_flag'" in err for err in errors))
            self.assertTrue(any("policy 'auto_ship' must be a boolean" in err for err in errors))
            self.assertTrue(any("must start with '---'" in err for err in errors))

    def test_cli_entrypoint_exit_codes(self) -> None:
        script = ROOT_DIR / "scripts" / "validate_skills.py"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")

        ok_proc = subprocess.run(
            [sys.executable, str(script), str(ROOT_DIR)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(ok_proc.returncode, 0, msg=ok_proc.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            bad_proc = subprocess.run(
                [sys.executable, str(script), tmp],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(bad_proc.returncode, 1)
            self.assertIn("skills.json is missing", bad_proc.stderr)


if __name__ == "__main__":
    unittest.main()
