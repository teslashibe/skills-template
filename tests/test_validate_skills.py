import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import validate_skills

DEFAULT_MANIFEST = {
    "schema_version": 1,
    "upstream": "teslashibe/skills-template",
    "core_dir": "skills/core",
    "org_dir": "skills/org",
}


class ValidateSkillsTests(unittest.TestCase):
    def make_repo(self, manifest=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "skills" / "core").mkdir(parents=True)
        (root / "skills" / "org").mkdir(parents=True)
        (root / "skills" / "org" / ".gitkeep").write_text("", encoding="utf-8")
        payload = DEFAULT_MANIFEST if manifest is None else manifest
        (root / "skills.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return root

    def write_skill(self, root, group, slug, content):
        skill_dir = root / "skills" / group / slug
        skill_dir.mkdir(parents=True, exist_ok=True)
        path = skill_dir / "SKILL.md"
        path.write_text(content, encoding="utf-8")
        return path

    def test_repository_root_is_valid(self):
        errors, count = validate_skills.validate_repo(REPO_ROOT)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(count, 1)

    def test_valid_minimal_and_full_skills(self):
        root = self.make_repo()
        self.write_skill(
            root,
            "core",
            "alpha-skill",
            "---\n"
            "name: alpha-skill\n"
            "description: Minimal skill: with colon.\n"
            "owner: platform\n"
            "---\n",
        )
        self.write_skill(
            root,
            "org",
            "beta-skill",
            "---\n"
            "name: beta-skill\n"
            'description: "Full skill using block YAML"\n'
            "owner: org-team\n"
            "connectors:\n"
            "  - github\n"
            "  - slack\n"
            "policy:\n"
            "  auto_ship: false\n"
            "  auto_heal: true\n"
            "---\n",
        )
        self.write_skill(
            root,
            "org",
            "gamma-skill",
            "---\r\n"
            "name: gamma-skill\r\n"
            "description: Flow syntax with CRLF endings.\r\n"
            "owner: org-team\r\n"
            'connectors: ["linear", "jira"]\r\n'
            "policy: {auto_ship: true, auto_heal: false}\r\n"
            "---\r\n",
        )
        errors, count = validate_skills.validate_repo(root)
        self.assertEqual(errors, [])
        self.assertEqual(count, 3)

    def test_invalid_manifest_missing(self):
        root = self.make_repo()
        (root / "skills.json").unlink()
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("file not found" in e for e in errors))

    def test_invalid_manifest_bad_json_and_non_object(self):
        root = self.make_repo()
        (root / "skills.json").write_text("{bad json", encoding="utf-8")
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("invalid JSON" in e for e in errors))

        (root / "skills.json").write_text("[]", encoding="utf-8")
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("JSON object" in e for e in errors))

    def test_invalid_manifest_fields(self):
        bad_cases = [
            ({**DEFAULT_MANIFEST, "schema_version": 2}, "schema_version"),
            ({**DEFAULT_MANIFEST, "schema_version": True}, "schema_version"),
            ({**DEFAULT_MANIFEST, "upstream": "not-a-repo"}, "upstream"),
            ({**DEFAULT_MANIFEST, "core_dir": "../outside"}, "repository root"),
            ({**DEFAULT_MANIFEST, "org_dir": "/abs/path"}, "relative path"),
            ({**DEFAULT_MANIFEST, "org_dir": "skills/core"}, "different directories"),
            ({**DEFAULT_MANIFEST, "core_dir": "skills/missing"}, "does not exist"),
            ({**DEFAULT_MANIFEST, "extra": "value"}, "unexpected key"),
            ({"schema_version": 1, "upstream": "a/b", "core_dir": "skills/core"}, "missing required key"),
        ]
        for manifest, expected in bad_cases:
            with self.subTest(expected=expected, manifest=manifest):
                root = self.make_repo(manifest=manifest)
                errors, _ = validate_skills.validate_repo(root)
                self.assertTrue(any(expected in e for e in errors), errors)

    def test_unexpected_file_and_missing_skill_md(self):
        root = self.make_repo()
        (root / "skills" / "core" / "stray.txt").write_text("oops", encoding="utf-8")
        (root / "skills" / "org" / "Bad_Slug").mkdir()
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("unexpected file" in e for e in errors), errors)
        self.assertTrue(any("lowercase hyphenated slug" in e for e in errors), errors)
        self.assertTrue(any("missing SKILL.md" in e for e in errors), errors)

    def test_missing_frontmatter_delimiters(self):
        root = self.make_repo()
        self.write_skill(root, "core", "no-open", "name: no-open\n---\n")
        self.write_skill(root, "org", "no-close", "---\nname: no-close\n")
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("opening frontmatter" in e for e in errors), errors)
        self.assertTrue(any("closing frontmatter" in e for e in errors), errors)

    def test_duplicate_frontmatter_key_and_unexpected_key(self):
        root = self.make_repo()
        self.write_skill(
            root,
            "core",
            "dup-key",
            "---\n"
            "name: dup-key\n"
            "name: dup-key\n"
            "description: ok\n"
            "owner: team\n"
            "---\n",
        )
        self.write_skill(
            root,
            "org",
            "extra-key",
            "---\n"
            "name: extra-key\n"
            "description: ok\n"
            "owner: team\n"
            "version: 1\n"
            "---\n",
        )
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("duplicate frontmatter key" in e for e in errors), errors)
        self.assertTrue(any("unexpected frontmatter key" in e for e in errors), errors)

    def test_missing_and_invalid_required_fields(self):
        root = self.make_repo()
        self.write_skill(
            root,
            "core",
            "missing-fields",
            "---\n"
            "name: missing-fields\n"
            "---\n",
        )
        self.write_skill(
            root,
            "org",
            "bad-owner",
            "---\n"
            "name: bad-owner\n"
            "description: \"   \"\n"
            "owner: 123\n"
            "---\n",
        )
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("missing required frontmatter key(s): description, owner" in e for e in errors), errors)
        self.assertTrue(any("'description' must be a non-empty string" in e for e in errors), errors)
        self.assertTrue(any("'owner' must be a non-empty string" in e for e in errors), errors)

    def test_slug_mismatch_and_duplicate_name_across_dirs(self):
        root = self.make_repo()
        self.write_skill(
            root,
            "core",
            "shared-skill",
            "---\n"
            "name: shared-skill\n"
            "description: First copy.\n"
            "owner: core-team\n"
            "---\n",
        )
        self.write_skill(
            root,
            "org",
            "shared-skill",
            "---\n"
            "name: shared-skill\n"
            "description: Second copy.\n"
            "owner: org-team\n"
            "---\n",
        )
        self.write_skill(
            root,
            "org",
            "dir-name",
            "---\n"
            "name: other-name\n"
            "description: Mismatched.\n"
            "owner: org-team\n"
            "---\n",
        )
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("duplicate skill name 'shared-skill'" in e for e in errors), errors)
        self.assertTrue(any("must match directory slug" in e for e in errors), errors)

    def test_invalid_connectors_and_policy(self):
        root = self.make_repo()
        self.write_skill(
            root,
            "core",
            "bad-connectors",
            "---\n"
            "name: bad-connectors\n"
            "description: Bad connectors.\n"
            "owner: team\n"
            'connectors: ["github", "github", 42, ""]\n'
            "---\n",
        )
        self.write_skill(
            root,
            "org",
            "bad-policy",
            "---\n"
            "name: bad-policy\n"
            "description: Bad policy.\n"
            "owner: team\n"
            'policy: {"auto_ship": "false", "auto_merge": true}\n'
            "---\n",
        )
        self.write_skill(
            root,
            "org",
            "dup-policy",
            "---\n"
            "name: dup-policy\n"
            "description: Dup policy.\n"
            "owner: team\n"
            'policy: {"auto_ship": false, "auto_ship": true}\n'
            "---\n",
        )
        errors, _ = validate_skills.validate_repo(root)
        self.assertTrue(any("duplicate connector id 'github'" in e for e in errors), errors)
        self.assertTrue(any("'connectors' entries must be non-empty strings" in e for e in errors), errors)
        self.assertTrue(any("policy.auto_ship must be a boolean" in e for e in errors), errors)
        self.assertTrue(any("unexpected policy key 'auto_merge'" in e for e in errors), errors)
        self.assertTrue(any("duplicate key 'auto_ship'" in e for e in errors), errors)

    def test_cli_exit_codes(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = validate_skills.main(["--root", str(REPO_ROOT)])
        self.assertEqual(code, 0)
        self.assertIn("Validated", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")

        root = self.make_repo()
        (root / "skills.json").unlink()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = validate_skills.main(["--root", str(root)])
        self.assertEqual(code, 1)
        self.assertIn("skills.json", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
