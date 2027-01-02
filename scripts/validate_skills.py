import argparse
import json
from pathlib import Path, PurePosixPath
import re
import sys

EXPECTED_SCHEMA_VERSION = 1
REQUIRED_CONFIG_KEYS = ("schema_version", "upstream", "core_dir", "org_dir")
REQUIRED_SKILL_KEYS = ("name", "description", "owner")
OPTIONAL_SKILL_KEYS = ("connectors", "policy")
ALLOWED_SKILL_KEYS = frozenset(REQUIRED_SKILL_KEYS + OPTIONAL_SKILL_KEYS)
ALLOWED_POLICY_KEYS = frozenset(("auto_ship", "auto_heal"))
ALLOWED_META_FILES = frozenset((".gitkeep",))
SLUG_PATTERN = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KEY_PATTERN = re.compile(r"\A[A-Za-z0-9_-]+\Z")
UPSTREAM_PATTERN = re.compile(r"\A(?!\.{1,2}/)[A-Za-z0-9_.-]+/(?!\.{1,2}\Z)[A-Za-z0-9_.-]+\Z")
INT_PATTERN = re.compile(r"\A-?\d+\Z")
PLAIN_COLON_PATTERN = re.compile(r":(?:[ \t]|\Z)")
FLOW_INDICATOR_CHARS = frozenset(",[]{}")


def no_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key '{key}'")
        result[key] = value
    return result


def split_flow_items(inner: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    quote: str | None = None
    escaped = False
    stack: list[str] = []
    for ch in inner:
        if escaped:
            current.append(ch)
            escaped = False
            continue
        if quote == '"' and ch == "\\":
            current.append(ch)
            escaped = True
            continue
        if quote is not None:
            current.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            current.append(ch)
            continue
        if ch == "[":
            stack.append("]")
            current.append(ch)
            continue
        if ch == "{":
            stack.append("}")
            current.append(ch)
            continue
        if ch in ("]", "}"):
            if not stack or stack[-1] != ch:
                raise ValueError(f"unexpected '{ch}' in flow value")
            stack.pop()
            current.append(ch)
            continue
        if ch == "," and not stack:
            items.append("".join(current).strip())
            current = []
            continue
        current.append(ch)
    if quote is not None:
        raise ValueError("unterminated quoted value")
    if stack:
        raise ValueError(f"unterminated nested flow value expecting '{stack[-1]}'")
    tail = "".join(current).strip()
    if items or tail:
        items.append(tail)
    return items


def split_mapping_entry(text: str, allow_adjacent_quoted: bool = False) -> tuple[str, str]:
    stripped = text.lstrip(" ")
    if allow_adjacent_quoted and stripped and stripped[0] in ('"', "'"):
        quote = stripped[0]
        idx = 1
        while idx < len(stripped):
            ch = stripped[idx]
            if quote == '"' and ch == "\\":
                idx += 2
                continue
            if ch == quote:
                if quote == "'" and idx + 1 < len(stripped) and stripped[idx + 1] == "'":
                    idx += 2
                    continue
                rest = stripped[idx + 1 :]
                ws_trimmed = rest.lstrip(" \t")
                if ws_trimmed.startswith(":"):
                    return stripped[: idx + 1], ws_trimmed[1:]
                raise ValueError(f"invalid mapping entry '{text}'")
            idx += 1
        raise ValueError("unterminated quoted value")
    match = PLAIN_COLON_PATTERN.search(text)
    if match is None:
        raise ValueError(f"invalid mapping entry '{text}'")
    return text[: match.start()], text[match.start() + 1 :]


def parse_scalar(raw: str, in_flow: bool = False) -> object:
    text = raw.strip()
    if not text:
        raise ValueError("empty value")
    if text[0] == '"':
        parsed = json.loads(text)
        if not isinstance(parsed, str):
            raise ValueError("invalid double-quoted string")
        return parsed
    if text[0] == "'":
        if len(text) < 2 or text[-1] != "'":
            raise ValueError("unterminated single-quoted string")
        inner = text[1:-1]
        i = 0
        out: list[str] = []
        while i < len(inner):
            if inner[i] == "'":
                if i + 1 < len(inner) and inner[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                raise ValueError("invalid single-quoted string")
            out.append(inner[i])
            i += 1
        return "".join(out)
    if text == "true":
        return True
    if text == "false":
        return False
    if text in ("null", "~"):
        return None
    if INT_PATTERN.match(text):
        return int(text)
    if PLAIN_COLON_PATTERN.search(text):
        raise ValueError("unquoted ':' must not be followed by whitespace or end of line")
    if in_flow and any(ch in FLOW_INDICATOR_CHARS for ch in text):
        raise ValueError("unquoted flow indicator character is not allowed in value")
    return text


def parse_flow_list(raw: str) -> list[object]:
    text = raw.strip()
    if not text.endswith("]"):
        raise ValueError("unterminated list value")
    inner = text[1:-1].strip()
    if not inner:
        return []
    try:
        parsed = json.loads(text, object_pairs_hook=no_duplicate_pairs)
        if isinstance(parsed, list):
            return parsed
    except ValueError as exc:
        if "duplicate key" in str(exc):
            raise
    parts = split_flow_items(inner)
    result: list[object] = []
    for part in parts:
        if not part:
            raise ValueError("empty item in list value")
        result.append(parse_value(part, in_flow=True))
    return result


def parse_flow_mapping(raw: str) -> dict[str, object]:
    text = raw.strip()
    if not text.endswith("}"):
        raise ValueError("unterminated mapping value")
    inner = text[1:-1].strip()
    if not inner:
        return {}
    try:
        parsed = json.loads(text, object_pairs_hook=no_duplicate_pairs)
        if isinstance(parsed, dict):
            return parsed
    except ValueError as exc:
        if "duplicate key" in str(exc):
            raise
    parts = split_flow_items(inner)
    result: dict[str, object] = {}
    for part in parts:
        if not part:
            raise ValueError(f"invalid mapping entry '{part}'")
        key_raw, value_raw = split_mapping_entry(part, allow_adjacent_quoted=True)
        key_obj = parse_scalar(key_raw, in_flow=True)
        if not isinstance(key_obj, str) or not KEY_PATTERN.match(key_obj):
            raise ValueError(f"invalid mapping key '{key_raw.strip()}'")
        if key_obj in result:
            raise ValueError(f"duplicate key '{key_obj}'")
        result[key_obj] = parse_value(value_raw, in_flow=True)
    return result


def parse_value(raw: str, in_flow: bool = False) -> object:
    text = raw.strip()
    if not text:
        raise ValueError("empty value")
    if text[0] == "[":
        return parse_flow_list(text)
    if text[0] == "{":
        return parse_flow_mapping(text)
    return parse_scalar(text, in_flow=in_flow)


def parse_block_lines(block: list[tuple[int, str]]) -> object:
    non_blank = [(line_no, line) for line_no, line in block if line.strip()]
    if not non_blank:
        return None
    for line_no, line in non_blank:
        leading = line[: len(line) - len(line.lstrip(" \t"))]
        if "\t" in leading:
            raise ValueError(f"line {line_no}: tabs are not allowed in indentation")
    first_indent = len(non_blank[0][1]) - len(non_blank[0][1].lstrip(" "))
    first_stripped = non_blank[0][1].lstrip(" ")
    if first_stripped == "-" or first_stripped.startswith(("- ", "-\t")):
        items: list[object] = []
        for line_no, line in non_blank:
            indent = len(line) - len(line.lstrip(" "))
            stripped = line.lstrip(" ")
            if indent != first_indent:
                raise ValueError(f"line {line_no}: inconsistent list indentation")
            if not stripped.startswith(("- ", "-\t")):
                raise ValueError(f"line {line_no}: invalid list item '{stripped}'")
            try:
                items.append(parse_value(stripped[2:]))
            except ValueError as exc:
                raise ValueError(f"line {line_no}: {exc}") from exc
        return items
    mapping: dict[str, object] = {}
    for line_no, line in non_blank:
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.lstrip(" ")
        if indent != first_indent:
            raise ValueError(f"line {line_no}: inconsistent mapping indentation")
        try:
            key_raw, value_raw = split_mapping_entry(stripped)
        except ValueError as exc:
            raise ValueError(f"line {line_no}: {exc}") from exc
        key = key_raw.strip()
        if not KEY_PATTERN.match(key):
            raise ValueError(f"line {line_no}: invalid key '{key}'")
        if key in mapping:
            raise ValueError(f"line {line_no}: duplicate key '{key}'")
        if not value_raw.strip():
            raise ValueError(f"line {line_no}: missing value for key '{key}'")
        try:
            mapping[key] = parse_value(value_raw)
        except ValueError as exc:
            raise ValueError(f"line {line_no}: {exc}") from exc
    return mapping


def parse_frontmatter(text: str) -> dict[str, object]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0].rstrip(" ") != "---":
        raise ValueError("missing opening '---' frontmatter delimiter")
    end_index: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].rstrip(" ") == "---":
            end_index = idx
            break
    if end_index is None:
        raise ValueError("missing closing '---' frontmatter delimiter")
    data: dict[str, object] = {}
    idx = 1
    while idx < end_index:
        line_no = idx + 1
        raw_line = lines[idx]
        if not raw_line.strip():
            idx += 1
            continue
        if raw_line[0] in (" ", "\t"):
            raise ValueError(f"line {line_no}: unexpected indentation")
        try:
            key_raw, value_raw = split_mapping_entry(raw_line)
        except ValueError as exc:
            raise ValueError(f"line {line_no}: expected 'key: value' pair") from exc
        key = key_raw.strip()
        if not KEY_PATTERN.match(key):
            raise ValueError(f"line {line_no}: invalid key '{key}'")
        if key in data:
            raise ValueError(f"line {line_no}: duplicate key '{key}'")
        if value_raw.strip():
            try:
                data[key] = parse_value(value_raw)
            except ValueError as exc:
                raise ValueError(f"line {line_no}: {exc}") from exc
            idx += 1
            continue
        idx += 1
        block: list[tuple[int, str]] = []
        while idx < end_index:
            next_line = lines[idx]
            if (
                not next_line.strip()
                or next_line[0] in (" ", "\t")
                or next_line == "-"
                or next_line.startswith(("- ", "-\t"))
            ):
                block.append((idx + 1, next_line))
                idx += 1
                continue
            break
        data[key] = parse_block_lines(block)
    return data


def resolve_within_root(path: Path, root: Path) -> Path | None:
    try:
        resolved = path.resolve()
        resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None
    return resolved


def normalize_relative_dir(raw: object, field_name: str, repo_root: Path) -> tuple[str | None, Path | None, str | None]:
    if not isinstance(raw, str) or not raw.strip():
        return None, None, f"skills.json: '{field_name}' must be a non-empty string"
    if "\\" in raw:
        return None, None, f"skills.json: '{field_name}' must use forward slashes"
    if raw.startswith("/"):
        return None, None, f"skills.json: '{field_name}' must be a relative path"
    posix = PurePosixPath(raw)
    if not posix.parts or posix.parts == (".",):
        return None, None, f"skills.json: '{field_name}' must point to a subdirectory"
    if ".." in posix.parts:
        return None, None, f"skills.json: '{field_name}' must not contain '..'"
    normalized = posix.as_posix()
    resolved_root = repo_root.resolve()
    resolved_dir = resolve_within_root(resolved_root / normalized, resolved_root)
    if resolved_dir is None:
        return None, None, f"skills.json: '{field_name}' escapes repository root"
    if not resolved_dir.exists() or not resolved_dir.is_dir():
        return None, None, f"skills.json: '{field_name}' directory '{normalized}' does not exist"
    return normalized, resolved_dir, None


def load_config(repo_root: Path) -> tuple[dict[str, tuple[str, Path]] | None, list[str]]:
    errors: list[str] = []
    resolved_root = repo_root.resolve()
    config_path = resolved_root / "skills.json"
    if not config_path.exists() and not config_path.is_symlink():
        return None, ["skills.json: file not found"]
    resolved_config = resolve_within_root(config_path, resolved_root)
    if resolved_config is None:
        return None, ["skills.json: escapes repository root"]
    if not resolved_config.is_file():
        return None, ["skills.json: file not found"]
    try:
        raw_config = json.loads(resolved_config.read_text(encoding="utf-8"), object_pairs_hook=no_duplicate_pairs)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return None, [f"skills.json: invalid JSON ({exc})"]
    if not isinstance(raw_config, dict):
        return None, ["skills.json: root value must be a JSON object"]
    for key in REQUIRED_CONFIG_KEYS:
        if key not in raw_config:
            errors.append(f"skills.json: missing required key '{key}'")
    if errors:
        return None, errors
    schema_version = raw_config["schema_version"]
    if type(schema_version) is not int or schema_version != EXPECTED_SCHEMA_VERSION:
        errors.append(f"skills.json: 'schema_version' must be {EXPECTED_SCHEMA_VERSION}")
    upstream = raw_config["upstream"]
    if not isinstance(upstream, str) or not UPSTREAM_PATTERN.match(upstream):
        errors.append("skills.json: 'upstream' must match '<owner>/<repo>'")
    core_norm, core_path, core_err = normalize_relative_dir(raw_config["core_dir"], "core_dir", resolved_root)
    if core_err:
        errors.append(core_err)
    org_norm, org_path, org_err = normalize_relative_dir(raw_config["org_dir"], "org_dir", resolved_root)
    if org_err:
        errors.append(org_err)
    if core_path is not None and org_path is not None:
        if core_path == org_path:
            errors.append("skills.json: 'core_dir' and 'org_dir' must be distinct directories")
        else:
            core_inside_org = False
            org_inside_core = False
            try:
                core_path.relative_to(org_path)
                core_inside_org = True
            except ValueError:
                pass
            try:
                org_path.relative_to(core_path)
                org_inside_core = True
            except ValueError:
                pass
            if core_inside_org or org_inside_core:
                errors.append("skills.json: 'core_dir' and 'org_dir' must not overlap")
    if errors or core_norm is None or core_path is None or org_norm is None or org_path is None:
        return None, errors
    return {"core_dir": (core_norm, core_path), "org_dir": (org_norm, org_path)}, []


def validate_frontmatter(data: dict[str, object], slug: str, rel_path: str) -> list[str]:
    errors: list[str] = []
    for key in REQUIRED_SKILL_KEYS:
        if key not in data:
            errors.append(f"{rel_path}: missing required frontmatter field '{key}'")
    unknown_keys = sorted(set(data.keys()) - ALLOWED_SKILL_KEYS)
    for key in unknown_keys:
        errors.append(f"{rel_path}: unknown frontmatter field '{key}'")
    for key in REQUIRED_SKILL_KEYS:
        if key in data:
            value = data[key]
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{rel_path}: '{key}' must be a non-empty string")
    if "name" in data and isinstance(data["name"], str) and data["name"].strip():
        skill_name = data["name"]
        if not SLUG_PATTERN.match(skill_name):
            errors.append(f"{rel_path}: 'name' ('{skill_name}') must be a lowercase kebab-case slug")
        elif skill_name != slug:
            errors.append(f"{rel_path}: 'name' ('{skill_name}') does not match directory slug '{slug}'")
    if "connectors" in data:
        connectors = data["connectors"]
        if not isinstance(connectors, list):
            errors.append(f"{rel_path}: 'connectors' must be a list of non-empty strings")
        else:
            seen_connectors: set[str] = set()
            for item in connectors:
                if not isinstance(item, str) or not item.strip() or item != item.strip():
                    errors.append(f"{rel_path}: 'connectors' entries must be non-empty trimmed strings")
                    continue
                if item in seen_connectors:
                    errors.append(f"{rel_path}: duplicate connector '{item}'")
                seen_connectors.add(item)
    if "policy" in data:
        policy = data["policy"]
        if not isinstance(policy, dict):
            errors.append(f"{rel_path}: 'policy' must be a mapping of boolean flags")
        else:
            for key, value in sorted(policy.items()):
                if key not in ALLOWED_POLICY_KEYS:
                    errors.append(f"{rel_path}: unknown policy key '{key}'")
                    continue
                if not isinstance(value, bool):
                    errors.append(f"{rel_path}: policy.{key} must be a boolean")
    return errors


def validate_repo(repo_root: Path) -> tuple[list[str], int]:
    root = repo_root.resolve()
    dirs, config_errors = load_config(root)
    if config_errors or dirs is None:
        return config_errors, 0
    errors: list[str] = []
    seen_names: dict[str, str] = {}
    skill_count = 0
    for label in ("core_dir", "org_dir"):
        rel_dir, abs_dir = dirs[label]
        for entry in sorted(abs_dir.iterdir(), key=lambda p: p.name):
            resolved_entry = resolve_within_root(entry, root)
            if resolved_entry is None:
                errors.append(f"{rel_dir}/{entry.name}: escapes repository root")
                continue
            if resolved_entry.is_file() and entry.name in ALLOWED_META_FILES:
                continue
            if not resolved_entry.is_dir():
                errors.append(f"{rel_dir}/{entry.name}: unexpected file; skills must be in '<slug>/SKILL.md'")
                continue
            slug = entry.name
            if not SLUG_PATTERN.match(slug):
                errors.append(f"{rel_dir}/{slug}: directory slug must be lowercase kebab-case")
            skill_file = resolved_entry / "SKILL.md"
            rel_skill = f"{rel_dir}/{slug}/SKILL.md"
            if not skill_file.exists() and not skill_file.is_symlink():
                errors.append(f"{rel_skill}: missing SKILL.md")
                continue
            resolved_skill_file = resolve_within_root(skill_file, root)
            if resolved_skill_file is None:
                errors.append(f"{rel_skill}: escapes repository root")
                continue
            if not resolved_skill_file.is_file():
                errors.append(f"{rel_skill}: missing SKILL.md")
                continue
            try:
                content = resolved_skill_file.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                errors.append(f"{rel_skill}: unable to read file ({exc})")
                continue
            try:
                frontmatter = parse_frontmatter(content)
            except ValueError as exc:
                errors.append(f"{rel_skill}: invalid frontmatter ({exc})")
                continue
            skill_errors = validate_frontmatter(frontmatter, slug, rel_skill)
            errors.extend(skill_errors)
            name = frontmatter.get("name")
            if isinstance(name, str) and name.strip():
                if name in seen_names:
                    errors.append(f"{rel_skill}: duplicate skill name '{name}' (already defined in {seen_names[name]})")
                else:
                    seen_names[name] = rel_skill
            skill_count += 1
    return errors, skill_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate S'more Camp skills repository contract.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args(argv)
    errors, count = validate_repo(args.root)
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    print(f"Validated {count} skill(s) across core and org directories.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
