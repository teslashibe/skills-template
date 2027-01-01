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

    def test_unquoted_scalars_with_brackets_or_braces_and_block_scalars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write_repo_scaffold(repo)
            beta_file = _write_skill(
                repo,
                "org",
                "beta-workflow",
                [
                    "---",
                    "name: beta-workflow",
                    "description: Experimental alert routing workflow [beta]",
                    "owner: sre [oncall]",
                    "---",
                    "",
                    "Workflow body.",
                ],
            )
            org_file = _write_skill(
                repo,
                "org",
                "org-sync",
                [
                    "---",
                    "name: org-sync",
                    "description: Sync repository configuration for {org}",
                    "owner: platform-{org}",
                    "---",
                    "",
                    "Sync body.",
                ],
            )
            _write_skill(
                repo,
                "org",
                "folded-desc",
                [
                    "---",
                    "name: folded-desc",
                    "description: >-",
                    "  Coordinate incident updates [beta]",
                    "  across channels for {org}",
                    "owner: ops",
                    "---",
                    "",
                    "Folded body.",
                ],
            )
            self.assertEqual(validate_skills.validate_repo(repo), [])

            beta_fm = validate_skills.parse_frontmatter(beta_file.read_text(encoding="utf-8"))
            self.assertEqual(beta_fm["description"], "Experimental alert routing workflow [beta]")
            self.assertEqual(beta_fm["owner"], "sre [oncall]")

            org_fm = validate_skills.parse_frontmatter(org_file.read_text(encoding="utf-8"))
            self.assertEqual(org_fm["description"], "Sync repository configuration for {org}")
            self.assertEqual(org_fm["owner"], "platform-{org}")

            for bad_desc in ("]leading-bracket", "}leading-brace", "[unclosed-list", "{unclosed-map"):
                with self.assertRaises(validate_skills.FrontmatterError):
                    validate_skills.parse_frontmatter(
                        f"---\nname: bad\ndescription: {bad_desc}\nowner: team\n---\n"
                    )

    def test_symlinked_skills_json_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_repo, tempfile.TemporaryDirectory() as tmp_ext:
            repo = Path(tmp_repo)
            outside = Path(tmp_ext)
            (repo / "skills" / "core").mkdir(parents=True)
            (repo / "skills" / "org").mkdir(parents=True)

            ext_cfg = outside / "external_skills.json"
            ext_cfg.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "upstream": "teslashibe/skills-template",
                        "core_dir": "skills/core",
                        "org_dir": "skills/org",
                    }
                ),
                encoding="utf-8",
            )
            (repo / "skills.json").symlink_to(ext_cfg)
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("skills.json must not be a symlink" in err for err in errors))

            (repo / "skills.json").unlink()
            (repo / "skills.json").symlink_to(outside / "missing.json")
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("skills.json must not be a symlink" in err for err in errors))

    def test_symlinked_or_overlapping_core_and_org_dirs_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_repo, tempfile.TemporaryDirectory() as tmp_ext:
            repo = Path(tmp_repo)
            outside = Path(tmp_ext)
            ext_core = outside / "core"
            ext_org = outside / "org"
            ext_core.mkdir()
            ext_org.mkdir()

            (repo / "skills").mkdir()
            (repo / "skills" / "core").symlink_to(ext_core)
            (repo / "skills" / "org").symlink_to(ext_org)
            (repo / "skills.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "upstream": "teslashibe/skills-template",
                        "core_dir": "skills/core",
                        "org_dir": "skills/org",
                    }
                ),
                encoding="utf-8",
            )
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("'core_dir' must not traverse symlinks" in err for err in errors))
            self.assertTrue(any("'org_dir' must not traverse symlinks" in err for err in errors))

        with tempfile.TemporaryDirectory() as tmp_repo, tempfile.TemporaryDirectory() as tmp_ext:
            repo = Path(tmp_repo)
            outside = Path(tmp_ext)
            (outside / "core").mkdir()
            (outside / "org").mkdir()
            (repo / "skills").symlink_to(outside)
            (repo / "skills.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "upstream": "teslashibe/skills-template",
                        "core_dir": "skills/core",
                        "org_dir": "skills/org",
                    }
                ),
                encoding="utf-8",
            )
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("'core_dir' must not traverse symlinks" in err for err in errors))
            self.assertTrue(any("'org_dir' must not traverse symlinks" in err for err in errors))

        with tempfile.TemporaryDirectory() as tmp_repo:
            repo = Path(tmp_repo)
            (repo / "skills" / "core").mkdir(parents=True)
            (repo / "skills" / "org").symlink_to("core")
            (repo / "skills.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "upstream": "teslashibe/skills-template",
                        "core_dir": "skills/core",
                        "org_dir": "skills/org",
                    }
                ),
                encoding="utf-8",
            )
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("'org_dir' must not traverse symlinks" in err for err in errors))

        with tempfile.TemporaryDirectory() as tmp_repo:
            repo = Path(tmp_repo)
            _write_repo_scaffold(
                repo,
                {
                    "schema_version": 1,
                    "upstream": "teslashibe/skills-template",
                    "core_dir": "skills",
                    "org_dir": "skills/org",
                },
            )
            errors = validate_skills.validate_repo(repo)
            self.assertTrue(any("distinct non-overlapping" in err for err in errors))

    def test_symlinked_skill_directories_and_files_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_repo, tempfile.TemporaryDirectory() as tmp_ext:
            repo = Path(tmp_repo)
            outside = Path(tmp_ext)
            _write_repo_scaffold(repo)

            ext_skill_dir = outside / "linked-skill"
            ext_skill_dir.mkdir()
            ext_skill_md = ext_skill_dir / "SKILL.md"
            ext_skill_md.write_text(
                "---\nname: linked-skill\ndescription: External skill.\nowner: sec\n---\n",
                encoding="utf-8",
            )
            ext_secret = outside / "secret.txt"
            ext_secret.write_text("secret", encoding="utf-8")

            (repo / "skills" / "org" / ".gitkeep").unlink()
            (repo / "skills" / "org" / ".gitkeep").symlink_to(ext_secret)
            (repo / "skills" / "org" / "linked-skill").symlink_to(ext_skill_dir)

            symlink_md_dir = repo / "skills" / "org" / "symlink-md"
            symlink_md_dir.mkdir()
            (symlink_md_dir / "SKILL.md").symlink_to(ext_skill_md)

            _write_skill(
                repo,
                "org",
                "nested-link",
                [
                    "---",
                    "name: nested-link",
                    "description: Valid frontmatter with a nested symlink.",
                    "owner: team",
                    "---",
                ],
            )
            (repo / "skills" / "org" / "nested-link" / "leak.txt").symlink_to(ext_secret)

            errors = validate_skills.validate_repo(repo)
            self.assertTrue(
                any("skills/org/.gitkeep: symlinks are not allowed" in err for err in errors)
            )
            self.assertTrue(
                any("skills/org/linked-skill: symlinks are not allowed" in err for err in errors)
            )
            self.assertTrue(
                any("skills/org/symlink-md/SKILL.md: SKILL.md must not be a symlink" in err for err in errors)
            )
            self.assertTrue(
                any(
                    "skills/org/nested-link/leak.txt: symlinks are not allowed in skill directory" in err
                    for err in errors
                )
            )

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
