import argparse
import json
from pathlib import Path
import re
import sys

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*\Z")
INT_PATTERN = re.compile(r"^-?[0-9]+\Z")
UPSTREAM_SEGMENT_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+\Z")

REQUIRED_CONFIG_KEYS = {"schema_version", "upstream", "core_dir", "org_dir"}
REQUIRED_FRONTMATTER_KEYS = {"name", "description", "owner"}
OPTIONAL_FRONTMATTER_KEYS = {"connectors", "policy"}
ALLOWED_FRONTMATTER_KEYS = REQUIRED_FRONTMATTER_KEYS | OPTIONAL_FRONTMATTER_KEYS
REQUIRED_POLICY_KEYS = {"auto_ship", "auto_heal"}


class FrontmatterError(ValueError):
    pass


def _json_loads_strict(text: str) -> object:
    def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    def _reject_constant(token: str) -> object:
        raise ValueError(f"Invalid JSON constant: {token}")

    return json.loads(
        text,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_constant,
    )


def _split_flow_items(inner: str) -> list[str]:
    if not inner.strip():
        return []
    items: list[str] = []
    current: list[str] = []
    in_double = False
    in_single = False
    escaped = False
    brackets: list[str] = []
    idx = 0
    while idx < len(inner):
        ch = inner[idx]
        if in_double:
            current.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            current.append(ch)
            if ch == "'":
                if idx + 1 < len(inner) and inner[idx + 1] == "'":
                    current.append("'")
                    idx += 1
                else:
                    in_single = False
        else:
            if ch == '"':
                in_double = True
                current.append(ch)
            elif ch == "'":
                in_single = True
                current.append(ch)
            elif ch in ("[", "{"):
                brackets.append(ch)
                current.append(ch)
            elif ch in ("]", "}"):
                expected = "[" if ch == "]" else "{"
                if not brackets or brackets[-1] != expected:
                    raise FrontmatterError("Unbalanced brackets in frontmatter")
                brackets.pop()
                current.append(ch)
            elif ch == "," and not brackets:
                piece = "".join(current).strip()
                if not piece:
                    raise FrontmatterError("Empty item in flow collection")
                items.append(piece)
                current = []
            else:
                current.append(ch)
        idx += 1

    if in_double or in_single or brackets:
        raise FrontmatterError("Unclosed quote or bracket in flow collection")
    tail = "".join(current).strip()
    if not tail:
        raise FrontmatterError("Trailing comma in flow collection")
    items.append(tail)
    return items


def _parse_scalar(raw: str, *, in_flow: bool = False) -> object:
    value = raw.strip()
    if not value:
        raise FrontmatterError("Empty scalar value in frontmatter")
    if value.startswith('"'):
        if len(value) < 2 or not value.endswith('"'):
            raise FrontmatterError("Unclosed double-quoted string in frontmatter")
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise FrontmatterError(f"Invalid double-quoted string: {exc}") from exc
        if not isinstance(parsed, str):
            raise FrontmatterError("Expected string scalar")
        return parsed
    if value.startswith("'"):
        if len(value) < 2 or not value.endswith("'"):
            raise FrontmatterError("Unclosed single-quoted string in frontmatter")
        interior = value[1:-1]
        if "'" in interior.replace("''", ""):
            raise FrontmatterError("Unescaped single quote in frontmatter string")
        return interior.replace("''", "'")
    if in_flow:
        if any(ch in value for ch in "[]{},"):
            raise FrontmatterError("Malformed collection value in frontmatter")
    elif value[0] in ("[", "{", "]", "}", ",", "|", ">"):
        raise FrontmatterError("Malformed scalar value in frontmatter")
    if value in ("true", "True", "TRUE"):
        return True
    if value in ("false", "False", "FALSE"):
        return False
    if value in ("null", "Null", "NULL", "~"):
        return None
    if INT_PATTERN.match(value):
        return int(value)
    return value


def _split_flow_pair(entry: str) -> tuple[str, str]:
    in_double = False
    in_single = False
    escaped = False
    idx = 0
    while idx < len(entry):
        ch = entry[idx]
        if in_double:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                if idx + 1 < len(entry) and entry[idx + 1] == "'":
                    idx += 1
                else:
                    in_single = False
        elif ch == '"':
            in_double = True
        elif ch == "'":
            in_single = True
        elif ch == ":":
            raw_key = entry[:idx].strip()
            raw_after = entry[idx + 1 :]
            if not raw_key.startswith(('"', "'")) and raw_after and not raw_after[0].isspace():
                raise FrontmatterError("Missing space after colon in flow mapping entry")
            return raw_key, raw_after.strip()
        idx += 1
    raise FrontmatterError("Missing colon in flow mapping entry")


def _parse_inline_value(raw: str, *, in_flow: bool = False) -> object:
    value = raw.strip()
    if value.startswith("["):
        if not value.endswith("]"):
            raise FrontmatterError("Unclosed list in frontmatter")
        try:
            parsed = _json_loads_strict(value)
            if isinstance(parsed, list):
                return parsed
        except ValueError:
            pass
        return [_parse_scalar(item, in_flow=True) for item in _split_flow_items(value[1:-1])]
    if value.startswith("{"):
        if not value.endswith("}"):
            raise FrontmatterError("Unclosed mapping in frontmatter")
        try:
            parsed = _json_loads_strict(value)
            if type(parsed) is dict:
                return parsed
        except ValueError as exc:
            if "Duplicate JSON key" in str(exc):
                raise FrontmatterError(str(exc)) from exc
        result: dict[str, object] = {}
        for entry in _split_flow_items(value[1:-1]):
            raw_key, raw_val = _split_flow_pair(entry)
            if raw_key.startswith(('"', "'")):
                key_obj = _parse_scalar(raw_key, in_flow=True)
                if not isinstance(key_obj, str) or not key_obj:
                    raise FrontmatterError("Invalid flow mapping key")
                key = key_obj
            else:
                if not KEY_PATTERN.match(raw_key):
                    raise FrontmatterError(f"Invalid flow mapping key: {raw_key}")
                key = raw_key
            if key in result:
                raise FrontmatterError(f"Duplicate key '{key}' in flow mapping")
            result[key] = None if not raw_val else _parse_inline_value(raw_val, in_flow=True)
        return result
    return _parse_scalar(value, in_flow=in_flow)


def _fold_block_lines(lines: list[str]) -> str:
    if not lines:
        return ""
    out: list[str] = [lines[0]]
    for idx in range(1, len(lines)):
        prev = lines[idx - 1]
        cur = lines[idx]
        if prev == "" or cur == "" or prev.startswith(" ") or cur.startswith(" "):
            out.append("\n" + cur)
        else:
            out.append(" " + cur)
    return "".join(out)


def parse_frontmatter(content: str) -> dict[str, object]:
    lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0] != "---":
        raise FrontmatterError("SKILL.md must start with '---' frontmatter delimiter")
    closing_index = None
    for idx in range(1, len(lines)):
        if lines[idx] == "---":
            closing_index = idx
            break
    if closing_index is None:
        raise FrontmatterError("SKILL.md is missing closing '---' frontmatter delimiter")

    fm_lines = lines[1:closing_index]
    joined = "\n".join(fm_lines).strip()
    if not joined:
        raise FrontmatterError("SKILL.md frontmatter must not be empty")
    if joined.startswith("{"):
        try:
            parsed = _json_loads_strict(joined)
        except ValueError as exc:
            raise FrontmatterError(f"Invalid JSON frontmatter: {exc}") from exc
        if type(parsed) is not dict:
            raise FrontmatterError("SKILL.md frontmatter must be a key-value mapping")
        return parsed

    data: dict[str, object] = {}
    idx = 0
    while idx < len(fm_lines):
        line = fm_lines[idx]
        if not line.strip():
            idx += 1
            continue
        if "\t" in line:
            raise FrontmatterError("Tabs are not allowed in YAML frontmatter")
        indent = len(line) - len(line.lstrip(" "))
        if indent != 0:
            raise FrontmatterError("Unexpected indentation at top level of frontmatter")
        raw_key, sep, raw_rest = line.partition(":")
        if sep != ":" or not KEY_PATTERN.match(raw_key) or (raw_rest and not raw_rest.startswith(" ")):
            raise FrontmatterError(f"Invalid frontmatter entry: {line}")
        if raw_key in data:
            raise FrontmatterError(f"Duplicate frontmatter key: {raw_key}")

        rest = raw_rest.strip()
        if rest in ("|", "|-", "|+", ">", ">-", ">+"):
            style = rest[0]
            chomp = rest[1:] if len(rest) > 1 else ""
            cursor = idx + 1
            raw_block: list[str] = []
            block_indent: int | None = None
            while cursor < len(fm_lines):
                cur_line = fm_lines[cursor]
                if "\t" in cur_line:
                    raise FrontmatterError("Tabs are not allowed in YAML frontmatter")
                if cur_line.strip(" ") == "":
                    raw_block.append(cur_line)
                    cursor += 1
                    continue
                cur_indent = len(cur_line) - len(cur_line.lstrip(" "))
                if cur_indent == 0:
                    break
                if block_indent is None:
                    if any(len(prev_blank) > cur_indent for prev_blank in raw_block):
                        raise FrontmatterError(f"Invalid block scalar indentation under '{raw_key}'")
                    block_indent = cur_indent
                elif cur_indent < block_indent:
                    raise FrontmatterError(f"Invalid block scalar indentation under '{raw_key}'")
                raw_block.append(cur_line)
                cursor += 1
            if block_indent is None:
                data[raw_key] = ""
                idx = cursor
                continue
            trimmed = [
                b_line[block_indent:] if len(b_line) >= block_indent else ""
                for b_line in raw_block
            ]
            trailing_empty = 0
            while trimmed and trimmed[-1] == "":
                trimmed.pop()
                trailing_empty += 1
            body = "\n".join(trimmed) if style == "|" else _fold_block_lines(trimmed)
            if chomp == "-":
                data[raw_key] = body
            elif chomp == "+":
                data[raw_key] = body + "\n" * (1 + trailing_empty)
            else:
                data[raw_key] = body + ("\n" if trimmed else "")
            idx = cursor
            continue

        if rest:
            data[raw_key] = _parse_inline_value(rest)
            idx += 1
            continue

        next_idx = idx + 1
        while next_idx < len(fm_lines) and not fm_lines[next_idx].strip():
            next_idx += 1
        if next_idx >= len(fm_lines):
            data[raw_key] = None
            idx = next_idx
            continue

        next_line = fm_lines[next_idx]
        if "\t" in next_line:
            raise FrontmatterError("Tabs are not allowed in YAML frontmatter")
        next_indent = len(next_line) - len(next_line.lstrip(" "))
        next_stripped = next_line.strip()

        if next_indent == 0 and not next_stripped.startswith("-"):
            data[raw_key] = None
            idx = next_idx
            continue

        if next_stripped == "-" or next_stripped.startswith("- "):
            items: list[object] = []
            seq_indent = next_indent
            cursor = next_idx
            while cursor < len(fm_lines):
                cur_line = fm_lines[cursor]
                if not cur_line.strip():
                    cursor += 1
                    continue
                if "\t" in cur_line:
                    raise FrontmatterError("Tabs are not allowed in YAML frontmatter")
                cur_indent = len(cur_line) - len(cur_line.lstrip(" "))
                cur_stripped = cur_line.strip()
                if cur_indent == 0 and not cur_stripped.startswith("-"):
                    break
                if cur_indent != seq_indent or not (
                    cur_stripped == "-" or cur_stripped.startswith("- ")
                ):
                    raise FrontmatterError(f"Invalid list syntax under '{raw_key}'")
                item_str = cur_stripped[1:].strip()
                if not item_str:
                    raise FrontmatterError(f"Empty list item under '{raw_key}'")
                items.append(_parse_inline_value(item_str))
                cursor += 1
            data[raw_key] = items
            idx = cursor
            continue

        submap: dict[str, object] = {}
        map_indent = next_indent
        cursor = next_idx
        while cursor < len(fm_lines):
            cur_line = fm_lines[cursor]
            if not cur_line.strip():
                cursor += 1
                continue
            if "\t" in cur_line:
                raise FrontmatterError("Tabs are not allowed in YAML frontmatter")
            cur_indent = len(cur_line) - len(cur_line.lstrip(" "))
            cur_stripped = cur_line.strip()
            if cur_indent == 0:
                if cur_stripped.startswith("-"):
                    raise FrontmatterError(f"Unexpected list item under '{raw_key}'")
                break
            if cur_indent != map_indent:
                raise FrontmatterError(f"Inconsistent indentation under '{raw_key}'")
            sub_key, sub_sep, sub_rest = cur_stripped.partition(":")
            if sub_sep != ":" or not KEY_PATTERN.match(sub_key) or (sub_rest and not sub_rest.startswith(" ")):
                raise FrontmatterError(f"Invalid mapping entry under '{raw_key}'")
            if sub_key in submap:
                raise FrontmatterError(f"Duplicate key '{sub_key}' under '{raw_key}'")
            sub_val = sub_rest.strip()
            submap[sub_key] = None if not sub_val else _parse_inline_value(sub_val)
            cursor += 1
        data[raw_key] = submap
        idx = cursor

    return data


def _validate_relative_dir(field_name: str, raw_path: object, root: Path, errors: list[str]) -> Path | None:
    if not isinstance(raw_path, str) or not raw_path.strip() or raw_path != raw_path.strip():
        errors.append(f"skills.json '{field_name}' must be a non-empty relative path string")
        return None
    if "\\" in raw_path or raw_path.startswith("/"):
        errors.append(f"skills.json '{field_name}' must be a relative POSIX path: {raw_path}")
        return None
    parts = raw_path.split("/")
    if not parts or any(part in ("", ".", "..") for part in parts):
        errors.append(f"skills.json '{field_name}' contains invalid path segments: {raw_path}")
        return None
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            errors.append(f"skills.json '{field_name}' must not traverse symlinks: {raw_path}")
            return None
        if not current.exists():
            errors.append(f"skills.json '{field_name}' directory does not exist: {raw_path}")
            return None
        if not current.is_dir():
            errors.append(f"skills.json '{field_name}' path is not a directory: {raw_path}")
            return None
    resolved = current.resolve()
    if not resolved.is_relative_to(root) or resolved == root:
        errors.append(f"skills.json '{field_name}' must resolve inside repository root: {raw_path}")
        return None
    return resolved


def _validate_upstream(upstream: object, errors: list[str]) -> None:
    if not isinstance(upstream, str) or not upstream.strip():
        errors.append("skills.json 'upstream' must be a non-empty '<owner>/<repo>' string")
        return
    parts = upstream.split("/")
    if len(parts) != 2 or any(
        part in ("", ".", "..") or not UPSTREAM_SEGMENT_PATTERN.match(part)
        for part in parts
    ):
        errors.append(f"skills.json 'upstream' must match '<owner>/<repo>': {upstream}")


def _validate_skill_file(
    skill_file: Path,
    expected_slug: str,
    rel_label: str,
    seen_names: dict[str, str],
    errors: list[str],
) -> None:
    try:
        content = skill_file.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"{rel_label}: unable to read file: {exc}")
        return
    except UnicodeDecodeError as exc:
        errors.append(f"{rel_label}: file is not valid UTF-8: {exc}")
        return

    try:
        frontmatter = parse_frontmatter(content)
    except FrontmatterError as exc:
        errors.append(f"{rel_label}: {exc}")
        return

    missing_keys = sorted(REQUIRED_FRONTMATTER_KEYS - set(frontmatter.keys()))
    for key in missing_keys:
        errors.append(f"{rel_label}: missing required frontmatter field '{key}'")

    unknown_keys = sorted(set(frontmatter.keys()) - ALLOWED_FRONTMATTER_KEYS)
    for key in unknown_keys:
        errors.append(f"{rel_label}: unknown frontmatter field '{key}'")

    if "name" in frontmatter:
        name = frontmatter["name"]
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            errors.append(f"{rel_label}: 'name' must be a non-empty string")
        else:
            if not SLUG_PATTERN.match(name):
                errors.append(f"{rel_label}: 'name' must be a lowercase kebab-case slug, got '{name}'")
            if name != expected_slug:
                errors.append(
                    f"{rel_label}: frontmatter name '{name}' does not match directory slug '{expected_slug}'"
                )
            if name in seen_names:
                errors.append(
                    f"{rel_label}: duplicate skill name '{name}' already defined in {seen_names[name]}"
                )
            else:
                seen_names[name] = rel_label

    for text_field in ("description", "owner"):
        if text_field in frontmatter:
            val = frontmatter[text_field]
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{rel_label}: '{text_field}' must be a non-empty string")

    if "connectors" in frontmatter:
        connectors = frontmatter["connectors"]
        if not isinstance(connectors, list):
            errors.append(f"{rel_label}: 'connectors' must be a list of connector IDs")
        else:
            seen_connectors: set[str] = set()
            for item in connectors:
                if (
                    not isinstance(item, str)
                    or not item.strip()
                    or item != item.strip()
                    or any(ch.isspace() for ch in item)
                ):
                    errors.append(
                        f"{rel_label}: each entry in 'connectors' must be a non-empty connector ID string"
                    )
                elif item in seen_connectors:
                    errors.append(f"{rel_label}: duplicate connector ID '{item}' in 'connectors'")
                else:
                    seen_connectors.add(item)

    if "policy" in frontmatter:
        policy = frontmatter["policy"]
        if type(policy) is not dict:
            errors.append(f"{rel_label}: 'policy' must be a mapping with 'auto_ship' and 'auto_heal'")
        else:
            missing_policy = sorted(REQUIRED_POLICY_KEYS - set(policy.keys()))
            for key in missing_policy:
                errors.append(f"{rel_label}: policy missing required field '{key}'")
            extra_policy = sorted(set(policy.keys()) - REQUIRED_POLICY_KEYS)
            for key in extra_policy:
                errors.append(f"{rel_label}: policy contains unknown field '{key}'")
            for key in REQUIRED_POLICY_KEYS:
                if key in policy and type(policy[key]) is not bool:
                    errors.append(f"{rel_label}: policy '{key}' must be a boolean")


def _check_no_symlinks_in_skill_dir(
    skill_dir: Path,
    repo_root: Path,
    errors: list[str],
    skip: Path | None = None,
) -> None:
    stack = [skill_dir]
    while stack:
        current = stack.pop()
        children = sorted(current.iterdir(), key=lambda p: p.name)
        subdirs: list[Path] = []
        for child in children:
            if skip is not None and child == skip:
                continue
            rel_child = child.relative_to(repo_root).as_posix()
            if child.is_symlink():
                errors.append(f"{rel_child}: symlinks are not allowed in skill directory")
                continue
            if not child.resolve().is_relative_to(repo_root):
                errors.append(f"{rel_child}: path escapes repository root")
                continue
            if child.is_dir():
                subdirs.append(child)
        for subdir in reversed(subdirs):
            stack.append(subdir)


def validate_repo(root: Path | str) -> list[str]:
    root_path = Path(root)
    if not root_path.exists() or not root_path.is_dir():
        return [f"Repository root is not a valid directory: {root}"]
    repo_root = root_path.resolve()
    errors: list[str] = []
    config_path = repo_root / "skills.json"
    if config_path.is_symlink():
        errors.append("skills.json must not be a symlink")
        return errors
    if not config_path.exists():
        errors.append("skills.json is missing at repository root")
        return errors
    if not config_path.is_file() or not config_path.resolve().is_relative_to(repo_root):
        errors.append("skills.json must be a regular file at repository root")
        return errors

    try:
        raw_config = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        errors.append(f"skills.json could not be read: {exc}")
        return errors

    try:
        config = _json_loads_strict(raw_config)
    except ValueError as exc:
        errors.append(f"skills.json is not valid JSON: {exc}")
        return errors

    if type(config) is not dict:
        errors.append("skills.json root value must be a JSON object")
        return errors

    missing_cfg = sorted(REQUIRED_CONFIG_KEYS - set(config.keys()))
    for key in missing_cfg:
        errors.append(f"skills.json missing required key '{key}'")

    extra_cfg = sorted(set(config.keys()) - REQUIRED_CONFIG_KEYS)
    for key in extra_cfg:
        errors.append(f"skills.json contains unknown key '{key}'")

    if "schema_version" in config:
        version = config["schema_version"]
        if type(version) is not int or version != 1:
            errors.append("skills.json 'schema_version' must be integer 1")

    if "upstream" in config:
        _validate_upstream(config["upstream"], errors)

    core_dir = (
        _validate_relative_dir("core_dir", config["core_dir"], repo_root, errors)
        if "core_dir" in config
        else None
    )
    org_dir = (
        _validate_relative_dir("org_dir", config["org_dir"], repo_root, errors)
        if "org_dir" in config
        else None
    )

    if core_dir is not None and org_dir is not None:
        if (
            core_dir == org_dir
            or core_dir.is_relative_to(org_dir)
            or org_dir.is_relative_to(core_dir)
        ):
            errors.append("skills.json 'core_dir' and 'org_dir' must be distinct non-overlapping directories")
            return errors

    seen_names: dict[str, str] = {}
    seen_slugs: dict[str, str] = {}

    for skill_root in (core_dir, org_dir):
        if skill_root is None:
            continue
        rel_root = skill_root.relative_to(repo_root).as_posix()
        for entry in sorted(skill_root.iterdir(), key=lambda p: p.name):
            rel_entry = entry.relative_to(repo_root).as_posix()
            if entry.is_symlink():
                errors.append(f"{rel_entry}: symlinks are not allowed inside {rel_root}")
                continue
            if entry.name == ".gitkeep" and entry.is_file():
                continue
            if not entry.is_dir():
                errors.append(f"{rel_entry}: unexpected non-directory entry inside {rel_root}")
                continue
            if not entry.resolve().is_relative_to(repo_root):
                errors.append(f"{rel_entry}: skill directory escapes repository root")
                continue
            slug = entry.name
            if not SLUG_PATTERN.match(slug):
                errors.append(f"{rel_entry}: directory name '{slug}' must be a lowercase kebab-case slug")
            if slug in seen_slugs:
                errors.append(
                    f"{rel_entry}: duplicate skill directory slug '{slug}' also exists at {seen_slugs[slug]}"
                )
            else:
                seen_slugs[slug] = rel_entry

            skill_md = entry / "SKILL.md"
            rel_skill_md = f"{rel_entry}/SKILL.md"
            if skill_md.is_symlink():
                errors.append(f"{rel_skill_md}: SKILL.md must not be a symlink")
                _check_no_symlinks_in_skill_dir(entry, repo_root, errors, skip=skill_md)
                continue
            if not skill_md.is_file():
                errors.append(f"{rel_entry}: missing required SKILL.md")
                _check_no_symlinks_in_skill_dir(entry, repo_root, errors)
                continue
            if not skill_md.resolve().is_relative_to(repo_root):
                errors.append(f"{rel_skill_md}: SKILL.md escapes repository root")
                continue

            _check_no_symlinks_in_skill_dir(entry, repo_root, errors, skip=skill_md)
            _validate_skill_file(skill_md, slug, rel_skill_md, seen_names, errors)

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Camp skills repository contract.")
    parser.add_argument(
        "root",
        nargs="?",
        default=str(Path(__file__).resolve().parent.parent),
        help="Path to the skills repository root.",
    )
    args = parser.parse_args(argv)
    errors = validate_repo(Path(args.root))
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
