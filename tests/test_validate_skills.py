import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import validate_skills

DEFAULT_CONFIG = {
    "schema_version": 1,
    "upstream": "teslashibe/skills-template",
    "core_dir": "skills/core",
    "org_dir": "skills/org",
}


def write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def create_repo(
    base: Path,
    config: object = None,
    core_skills: dict[str, str] | None = None,
    org_skills: dict[str, str] | None = None,
) -> Path:
    cfg = DEFAULT_CONFIG if config is None else config
    write_file(base / "skills.json", json.dumps(cfg))
    (base / "skills" / "core").mkdir(parents=True, exist_ok=True)
    (base / "skills" / "org").mkdir(parents=True, exist_ok=True)
    write_file(base / "skills" / "org" / ".gitkeep", "")
    for slug, content in (core_skills or {}).items():
        write_file(base / "skills" / "core" / slug / "SKILL.md", content)
    for slug, content in (org_skills or {}).items():
        write_file(base / "skills" / "org" / slug / "SKILL.md", content)
    return base


class ValidateSkillsTests(unittest.TestCase):
    def test_repository_is_valid(self) -> None:
        errors, count = validate_skills.validate_repo(REPO_ROOT)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(count, 1)

    def test_valid_minimal_skill(self) -> None:
        skill = (
            "---\n"
            "name: release-notes\n"
            "description: Draft release notes from merged pull requests.\n"
            "owner: platform\n"
            "---\n"
            "\n"
            "Write concise release notes.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), core_skills={"release-notes": skill})
            errors, count = validate_skills.validate_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual(count, 1)

    def test_valid_optional_fields_block_and_inline_json(self) -> None:
        core_skill = (
            "---\n"
            "name: triage\n"
            "description: \"Triage issues: label and assign.\"\n"
            "owner: ops\n"
            "connectors:\n"
            "  - github\n"
            "  - slack\n"
            "policy:\n"
            "  auto_ship: false\n"
            "  auto_heal: true\n"
            "---\n"
        )
        org_skill = (
            "---\n"
            "name: billing-check\n"
            "description: 'Check workspace billing status.'\n"
            "owner: finance\n"
            "connectors: [\"stripe\", \"linear\"]\n"
            "policy: {\"auto_ship\": false, \"auto_heal\": false}\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(
                Path(tmp),
                core_skills={"triage": core_skill},
                org_skills={"billing-check": org_skill},
            )
            errors, count = validate_skills.validate_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual(count, 2)

    def test_valid_inline_yaml_flow_policy_and_connectors(self) -> None:
        skill = (
            "---\n"
            "name: deploy-check\n"
            "description: Verify deployment health.\n"
            "owner: sre\n"
            "connectors: [github, pagerduty]\n"
            "policy: {auto_ship: false, auto_heal: false}\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), org_skills={"deploy-check": skill})
            errors, count = validate_skills.validate_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual(count, 1)

    def test_missing_skills_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            errors, count = validate_skills.validate_repo(Path(tmp))
            self.assertEqual(count, 0)
            self.assertTrue(any("skills.json: file not found" in err for err in errors))

    def test_invalid_schema_version(self) -> None:
        for bad_version in (2, True, False, 1.0, "1", None):
            with tempfile.TemporaryDirectory() as tmp:
                cfg = dict(DEFAULT_CONFIG, schema_version=bad_version)
                root = create_repo(Path(tmp), config=cfg)
                errors, _ = validate_skills.validate_repo(root)
                self.assertTrue(any("schema_version" in err for err in errors), f"expected error for {bad_version!r}")

    def test_invalid_upstream_and_paths(self) -> None:
        for bad_upstream in (
            "not-a-repo",
            "../..",
            "./.",
            "owner/..",
            "owner/.",
            "../repo",
            "./repo",
            "owner/repo\n",
        ):
            with tempfile.TemporaryDirectory() as tmp:
                cfg = dict(DEFAULT_CONFIG, upstream=bad_upstream, org_dir="../outside")
                root = create_repo(Path(tmp), config=cfg)
                errors, _ = validate_skills.validate_repo(root)
                self.assertTrue(any("upstream" in err for err in errors), f"expected error for {bad_upstream!r}")
                self.assertTrue(any("org_dir" in err for err in errors))

    def test_valid_upstream_variants(self) -> None:
        for good_upstream in ("teslashibe/skills-template", "my_org/my.repo", "owner/.github"):
            with tempfile.TemporaryDirectory() as tmp:
                cfg = dict(DEFAULT_CONFIG, upstream=good_upstream)
                root = create_repo(Path(tmp), config=cfg)
                errors, _ = validate_skills.validate_repo(root)
                self.assertEqual(errors, [], f"unexpected errors for {good_upstream!r}: {errors}")

    def test_overlapping_core_and_org_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = dict(DEFAULT_CONFIG, org_dir="skills/core/nested")
            root = create_repo(base, config=cfg)
            (root / "skills" / "core" / "nested").mkdir(parents=True, exist_ok=True)
            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("must not overlap" in err for err in errors))

    def test_missing_required_frontmatter_fields(self) -> None:
        skill = "---\nname: incomplete\ndescription: Missing owner.\n---\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), core_skills={"incomplete": skill})
            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("missing required frontmatter field 'owner'" in err for err in errors))

    def test_unknown_frontmatter_field(self) -> None:
        skill = (
            "---\n"
            "name: extra-field\n"
            "description: Contains unexpected key.\n"
            "owner: team\n"
            "extra: true\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), core_skills={"extra-field": skill})
            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("unknown frontmatter field 'extra'" in err for err in errors))

    def test_slug_mismatch_and_invalid_slug(self) -> None:
        mismatch = (
            "---\n"
            "name: other-name\n"
            "description: Does not match dir.\n"
            "owner: team\n"
            "---\n"
        )
        invalid_slug = (
            "---\n"
            "name: Bad_Slug\n"
            "description: Invalid slug format.\n"
            "owner: team\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(
                Path(tmp),
                core_skills={"actual-dir": mismatch},
                org_skills={"Bad_Slug": invalid_slug},
            )
            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("does not match directory slug" in err for err in errors))
            self.assertTrue(any("directory slug must be lowercase kebab-case" in err for err in errors))

    def test_duplicate_skill_name_across_core_and_org(self) -> None:
        skill = (
            "---\n"
            "name: shared\n"
            "description: Shared skill name.\n"
            "owner: team\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(
                Path(tmp),
                core_skills={"shared": skill},
                org_skills={"shared": skill},
            )
            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("duplicate skill name 'shared'" in err for err in errors))

    def test_invalid_connectors_and_policy(self) -> None:
        bad_connectors = (
            "---\n"
            "name: bad-connectors\n"
            "description: Bad connectors value.\n"
            "owner: team\n"
            "connectors:\n"
            "  - github\n"
            "  - github\n"
            "---\n"
        )
        bad_policy = (
            "---\n"
            "name: bad-policy\n"
            "description: Bad policy value.\n"
            "owner: team\n"
            "policy: {\"auto_ship\": \"false\", \"auto_merge\": true}\n"
            "---\n"
        )
        non_list_connectors = (
            "---\n"
            "name: string-connector\n"
            "description: Connectors must be a list.\n"
            "owner: team\n"
            "connectors: github\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(
                Path(tmp),
                core_skills={
                    "bad-connectors": bad_connectors,
                    "bad-policy": bad_policy,
                    "string-connector": non_list_connectors,
                },
            )
            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("duplicate connector 'github'" in err for err in errors))
            self.assertTrue(any("policy.auto_ship must be a boolean" in err for err in errors))
            self.assertTrue(any("unknown policy key 'auto_merge'" in err for err in errors))
            self.assertTrue(any("'connectors' must be a list" in err for err in errors))

    def test_missing_frontmatter_delimiters_and_duplicate_keys(self) -> None:
        no_frontmatter = "Plain markdown without frontmatter.\n"
        dup_key = (
            "---\n"
            "name: dup-key\n"
            "name: dup-key\n"
            "description: Duplicate top-level key.\n"
            "owner: team\n"
            "---\n"
        )
        dup_policy_key = (
            "---\n"
            "name: dup-policy\n"
            "description: Duplicate policy key.\n"
            "owner: team\n"
            "policy: {\"auto_ship\": false, \"auto_ship\": true}\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(
                Path(tmp),
                core_skills={
                    "no-fm": no_frontmatter,
                    "dup-key": dup_key,
                    "dup-policy": dup_policy_key,
                },
            )
            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("missing opening '---'" in err for err in errors))
            self.assertTrue(any("duplicate key 'name'" in err for err in errors))
            self.assertTrue(any("duplicate key 'auto_ship'" in err for err in errors))

    def test_missing_skill_md_and_stray_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp))
            (root / "skills" / "core" / "empty-dir").mkdir(parents=True)
            write_file(root / "skills" / "core" / "stray.txt", "oops")
            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("missing SKILL.md" in err for err in errors))
            self.assertTrue(any("unexpected file" in err for err in errors))

    def test_cli_exit_codes(self) -> None:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
            code = validate_skills.main(["--root", str(REPO_ROOT)])
        self.assertEqual(code, 0)
        self.assertIn("Validated", stdout_buf.getvalue())
        self.assertEqual(stderr_buf.getvalue(), "")

        with tempfile.TemporaryDirectory() as tmp:
            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                code = validate_skills.main(["--root", tmp])
            self.assertEqual(code, 1)
            self.assertIn("skills.json", stderr_buf.getvalue())

    def test_zero_indented_block_sequence(self) -> None:
        skill = (
            "---\n"
            "name: zero-indent\n"
            "description: Uses zero-indented block sequence.\n"
            "owner: team\n"
            "connectors:\n"
            "- github\n"
            "- slack\n"
            "policy:\n"
            "  auto_ship: false\n"
            "  auto_heal: true\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), core_skills={"zero-indent": skill})
            errors, count = validate_skills.validate_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual(count, 1)

    def test_invalid_block_sequence_indentation(self) -> None:
        cases = {
            "mixed-indent-a": (
                "---\n"
                "name: mixed-indent-a\n"
                "description: Mixed indent.\n"
                "owner: team\n"
                "connectors:\n"
                "  - github\n"
                "- slack\n"
                "---\n"
            ),
            "mixed-indent-b": (
                "---\n"
                "name: mixed-indent-b\n"
                "description: Mixed indent.\n"
                "owner: team\n"
                "connectors:\n"
                "- github\n"
                "  - slack\n"
                "---\n"
            ),
            "missing-space": (
                "---\n"
                "name: missing-space\n"
                "description: Missing space after dash.\n"
                "owner: team\n"
                "connectors:\n"
                "-github\n"
                "---\n"
            ),
            "mapping-then-dash": (
                "---\n"
                "name: mapping-then-dash\n"
                "description: Unindented dash after mapping.\n"
                "owner: team\n"
                "policy:\n"
                "  auto_ship: false\n"
                "- slack\n"
                "---\n"
            ),
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), core_skills=cases)
            errors, _ = validate_skills.validate_repo(root)
            for slug in cases:
                self.assertTrue(any(slug in err for err in errors), f"expected error for {slug}: {errors}")

    def test_malformed_flow_values_rejected(self) -> None:
        cases = {
            "extra-bracket": (
                "---\n"
                "name: extra-bracket\n"
                "description: Extra closing bracket.\n"
                "owner: team\n"
                "connectors: [github, slack]]\n"
                "---\n"
            ),
            "adjacent-lists": (
                "---\n"
                "name: adjacent-lists\n"
                "description: Adjacent flow lists.\n"
                "owner: team\n"
                "connectors: [github] [slack]\n"
                "---\n"
            ),
            "unquoted-open-brace": (
                "---\n"
                "name: unquoted-open-brace\n"
                "description: Unquoted open brace.\n"
                "owner: team\n"
                "connectors: [github, a{b]\n"
                "---\n"
            ),
            "unquoted-close-brace": (
                "---\n"
                "name: unquoted-close-brace\n"
                "description: Unquoted close brace.\n"
                "owner: team\n"
                "connectors: [github, a}b]\n"
                "---\n"
            ),
            "unquoted-nested-brackets": (
                "---\n"
                "name: unquoted-nested-brackets\n"
                "description: Brackets inside plain scalar.\n"
                "owner: team\n"
                "connectors: [github, a[b]c]\n"
                "---\n"
            ),
            "extra-brace": (
                "---\n"
                "name: extra-brace\n"
                "description: Extra closing brace.\n"
                "owner: team\n"
                "policy: {auto_ship: false}}\n"
                "---\n"
            ),
            "adjacent-maps": (
                "---\n"
                "name: adjacent-maps\n"
                "description: Adjacent flow mappings.\n"
                "owner: team\n"
                "policy: {auto_ship: false} {auto_heal: false}\n"
                "---\n"
            ),
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), core_skills=cases)
            errors, _ = validate_skills.validate_repo(root)
            for slug in cases:
                self.assertTrue(any(slug in err for err in errors), f"expected error for {slug}: {errors}")

    def test_valid_quoted_flow_indicators_and_colons(self) -> None:
        skill = (
            "---\n"
            "name: quoted-values\n"
            "description: \"Triage: label issues\"\n"
            "owner: https://example.com/team\n"
            "connectors: [\"a]b\", 'c{d']\n"
            "policy: {'auto_ship':false, \"auto_heal\":true}\n"
            "---\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), core_skills={"quoted-values": skill})
            errors, count = validate_skills.validate_repo(root)
            self.assertEqual(errors, [])
            self.assertEqual(count, 1)

    def test_invalid_colon_usage_rejected(self) -> None:
        cases = {
            "top-level-no-space": (
                "---\n"
                "name:top-level-no-space\n"
                "description: Missing space after colon.\n"
                "owner: team\n"
                "---\n"
            ),
            "block-no-space": (
                "---\n"
                "name: block-no-space\n"
                "description: Missing space in block mapping.\n"
                "owner: team\n"
                "policy:\n"
                "  auto_ship:false\n"
                "---\n"
            ),
            "flow-no-space": (
                "---\n"
                "name: flow-no-space\n"
                "description: Missing space in flow mapping.\n"
                "owner: team\n"
                "policy: {auto_ship:false}\n"
                "---\n"
            ),
            "scalar-colon-space": (
                "---\n"
                "name: scalar-colon-space\n"
                "description: Triage: label issues\n"
                "owner: team\n"
                "---\n"
            ),
            "scalar-trailing-colon": (
                "---\n"
                "name: scalar-trailing-colon\n"
                "description: Triage:\n"
                "owner: team\n"
                "---\n"
            ),
            "flow-list-colon-space": (
                "---\n"
                "name: flow-list-colon-space\n"
                "description: Colon inside flow list scalar.\n"
                "owner: team\n"
                "connectors: [a: b]\n"
                "---\n"
            ),
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = create_repo(Path(tmp), core_skills=cases)
            errors, _ = validate_skills.validate_repo(root)
            for slug in cases:
                self.assertTrue(any(slug in err for err in errors), f"expected error for {slug}: {errors}")

    def test_symlink_containment(self) -> None:
        with tempfile.TemporaryDirectory() as repo_tmp, tempfile.TemporaryDirectory() as outside_tmp:
            outside = Path(outside_tmp)
            secret_text = "TOP_SECRET_VALUE"
            secret_file = outside / "secret.txt"
            secret_file.write_text(secret_text, encoding="utf-8")
            outside_skill_dir = outside / "ext-skill"
            write_file(
                outside_skill_dir / "SKILL.md",
                "---\nname: ext-skill\ndescription: Outside skill.\nowner: ext\n---\n",
            )

            root = Path(repo_tmp)
            write_file(root / "skills.json", json.dumps(DEFAULT_CONFIG))
            (root / "skills" / "core").mkdir(parents=True)
            (root / "skills" / "org").mkdir(parents=True)

            (root / "skills" / "core" / "ext-skill").symlink_to(outside_skill_dir)
            (root / "skills" / "core" / "linked-file").mkdir()
            (root / "skills" / "core" / "linked-file" / "SKILL.md").symlink_to(secret_file)
            (root / "skills" / "core" / "broken-link").mkdir()
            (root / "skills" / "core" / "broken-link" / "SKILL.md").symlink_to(outside / "missing.md")
            (root / "skills" / "org" / ".gitkeep").symlink_to(secret_file)

            errors, _ = validate_skills.validate_repo(root)
            self.assertTrue(any("skills/core/ext-skill: escapes repository root" in err for err in errors), errors)
            self.assertTrue(
                any("skills/core/linked-file/SKILL.md: escapes repository root" in err for err in errors), errors
            )
            self.assertTrue(
                any("skills/core/broken-link/SKILL.md: escapes repository root" in err for err in errors), errors
            )
            self.assertTrue(any("skills/org/.gitkeep: escapes repository root" in err for err in errors), errors)
            self.assertFalse(any(secret_text in err for err in errors), errors)

            (root / "skills.json").unlink()
            (root / "skills.json").symlink_to(secret_file)
            cfg_errors, count = validate_skills.validate_repo(root)
            self.assertEqual(count, 0)
            self.assertEqual(cfg_errors, ["skills.json: escapes repository root"])
            self.assertFalse(any(secret_text in err for err in cfg_errors))


if __name__ == "__main__":
    unittest.main()
