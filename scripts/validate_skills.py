import argparse
import json
from pathlib import Path
import re
import sys

REQUIRED_MANIFEST_KEYS = frozenset({"schema_version", "upstream", "core_dir", "org_dir"})
REQUIRED_SKILL_KEYS = frozenset({"name", "description", "owner"})
OPTIONAL_SKILL_KEYS = frozenset({"connectors", "policy"})
ALLOWED_SKILL_KEYS = REQUIRED_SKILL_KEYS | OPTIONAL_SKILL_KEYS
ALLOWED_POLICY_KEYS = frozenset({"auto_ship", "auto_heal"})
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
UPSTREAM_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
INT_RE = re.compile(r"^-?[0-9]+$")
FLOAT_RE = re.compile(r"^-?[0-9]+\.[0-9]+$")
REPO_ROOT = Path(__file__).resolve().parent.parent


def load_json_no_duplicates(raw):
    def hook(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate key '{key}'")
            result[key] = value
        return result

    return json.loads(raw, object_pairs_hook=hook)


def split_top_level(text, delimiter):
    parts = []
    current = []
    quote = None
    escaped = False
    depth = 0
    for ch in text:
        if escaped:
            current.append(ch)
            escaped = False
            continue
        if quote is not None:
            current.append(ch)
            if ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            current.append(ch)
        elif ch in ("[", "{"):
            depth += 1
            current.append(ch)
        elif ch in ("]", "}"):
            depth -= 1
            if depth < 0:
                raise ValueError("unbalanced closing delimiter")
            current.append(ch)
        elif ch == delimiter and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    if quote is not None:
        raise ValueError("unterminated quoted string")
    if depth != 0:
        raise ValueError("unbalanced opening delimiter")
    parts.append("".join(current))
    return parts


def parse_scalar(raw):
    value = raw.strip()
    if value == "":
        return ""
    if value.startswith('"'):
        if len(value) < 2 or not value.endswith('"'):
            raise ValueError(f"invalid double-quoted string: {value}")
        parsed = json.loads(value)
        if not isinstance(parsed, str):
            raise ValueError(f"invalid string literal: {value}")
        return parsed
    if value.startswith("'"):
        if len(value) < 2 or not value.endswith("'"):
            raise ValueError(f"invalid single-quoted string: {value}")
        return value[1:-1].replace("''", "'")
    if value == "true":
        return True
    if value == "false":
        return False
    if value in ("null", "~"):
        return None
    if INT_RE.match(value):
        return int(value)
    if FLOAT_RE.match(value):
        return float(value)
    return value


def parse_flow_list(raw):
    try:
        parsed = load_json_no_duplicates(raw)
        if isinstance(parsed, list):
            return parsed
    except ValueError as exc:
        if "duplicate key" in str(exc):
            raise
    inner = raw[1:-1].strip()
    if inner == "":
        return []
    items = []
    for part in split_top_level(inner, ","):
        token = part.strip()
        if token == "":
            raise ValueError(f"empty item in flow list: {raw}")
        items.append(parse_value(token))
    return items


def parse_flow_mapping(raw):
    try:
        parsed = load_json_no_duplicates(raw)
        if isinstance(parsed, dict):
            return parsed
    except ValueError as exc:
        if "duplicate key" in str(exc):
            raise
    inner = raw[1:-1].strip()
    if inner == "":
        return {}
    mapping = {}
    for part in split_top_level(inner, ","):
        entry = part.strip()
        if entry == "":
            raise ValueError(f"empty entry in flow mapping: {raw}")
        pieces = split_top_level(entry, ":")
        if len(pieces) < 2:
            raise ValueError(f"invalid mapping entry: {entry}")
        key_raw = pieces[0].strip()
        val_raw = ":".join(pieces[1:]).strip()
        key = parse_key(key_raw)
        if key in mapping:
            raise ValueError(f"duplicate key '{key}'")
        mapping[key] = parse_value(val_raw)
    return mapping


def parse_key(raw):
    key = parse_scalar(raw)
    if not isinstance(key, str) or key == "" or key != key.strip():
        raise ValueError(f"invalid key: {raw}")
    return key


def parse_value(raw):
    value = raw.strip()
    if value.startswith("["):
        if not value.endswith("]"):
            raise ValueError(f"unterminated flow list: {value}")
        return parse_flow_list(value)
    if value.startswith("{"):
        if not value.endswith("}"):
            raise ValueError(f"unterminated flow mapping: {value}")
        return parse_flow_mapping(value)
    return parse_scalar(value)


def split_frontmatter(text):
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0] != "---":
        raise ValueError("missing opening frontmatter delimiter '---'")
    for index in range(1, len(lines)):
        if lines[index] == "---":
            return lines[1:index]
    raise ValueError("missing closing frontmatter delimiter '---'")


def parse_block_value(lines, start_index):
    index = start_index
    while index < len(lines) and lines[index].strip() == "":
        index += 1
    if index >= len(lines):
        return None, index
    line = lines[index]
    if "\t" in line[: len(line) - len(line.lstrip(" \t"))]:
        raise ValueError("tabs are not allowed for indentation")
    indent = len(line) - len(line.lstrip(" "))
    stripped = line.lstrip(" ")
    if stripped == "-" or stripped.startswith("- "):
        items = []
        while index < len(lines):
            current = lines[index]
            if current.strip() == "":
                index += 1
                continue
            if "\t" in current[: len(current) - len(current.lstrip(" \t"))]:
                raise ValueError("tabs are not allowed for indentation")
            cur_indent = len(current) - len(current.lstrip(" "))
            cur_stripped = current.lstrip(" ")
            if cur_indent < indent:
                break
            if cur_indent != indent or not (cur_stripped == "-" or cur_stripped.startswith("- ")):
                if cur_indent == 0:
                    break
                raise ValueError(f"invalid list item indentation: {current}")
            item_raw = cur_stripped[1:].strip()
            if item_raw == "":
                raise ValueError("empty block list item")
            items.append(parse_value(item_raw))
            index += 1
        return items, index
    if indent == 0:
        return None, start_index
    mapping = {}
    while index < len(lines):
        current = lines[index]
        if current.strip() == "":
            index += 1
            continue
        if "\t" in current[: len(current) - len(current.lstrip(" \t"))]:
            raise ValueError("tabs are not allowed for indentation")
        cur_indent = len(current) - len(current.lstrip(" "))
        if cur_indent < indent:
            break
        if cur_indent != indent:
            raise ValueError(f"invalid mapping indentation: {current}")
        cur_stripped = current.lstrip(" ")
        if ":" not in cur_stripped:
            raise ValueError(f"invalid frontmatter line: {current}")
        key_raw, val_raw = cur_stripped.split(":", 1)
        key = parse_key(key_raw)
        if key in mapping:
            raise ValueError(f"duplicate frontmatter key '{key}'")
        val_trimmed = val_raw.strip()
        if val_trimmed == "":
            raise ValueError(f"missing value for nested key '{key}'")
        mapping[key] = parse_value(val_trimmed)
        index += 1
    return mapping, index


def parse_frontmatter(lines):
    data = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.strip() == "":
            index += 1
            continue
        if "\t" in line[: len(line) - len(line.lstrip(" \t"))]:
            raise ValueError("tabs are not allowed for indentation")
        if line.startswith(" "):
            raise ValueError(f"unexpected indentation: {line}")
        if ":" not in line:
            raise ValueError(f"invalid frontmatter line: {line}")
        key_raw, val_raw = line.split(":", 1)
        key = parse_key(key_raw)
        if key in data:
            raise ValueError(f"duplicate frontmatter key '{key}'")
        val_trimmed = val_raw.strip()
        if val_trimmed == "":
            value, index = parse_block_value(lines, index + 1)
            data[key] = value
        else:
            data[key] = parse_value(val_trimmed)
            index += 1
    return data


def validate_relative_dir(root, raw_dir, field_name):
    errors = []
    if not isinstance(raw_dir, str) or raw_dir == "" or raw_dir != raw_dir.strip():
        return None, [f"skills.json: '{field_name}' must be a non-empty string"]
    rel = Path(raw_dir)
    if rel.is_absolute():
        return None, [f"skills.json: '{field_name}' must be a relative path"]
    root_resolved = root.resolve()
    target = (root_resolved / rel).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError:
        return None, [f"skills.json: '{field_name}' must stay inside the repository root"]
    if target == root_resolved:
        return None, [f"skills.json: '{field_name}' must not point to the repository root"]
    if not target.is_dir():
        errors.append(f"skills.json: '{field_name}' directory does not exist: {raw_dir}")
        return None, errors
    return target, errors


def validate_manifest(root):
    manifest_path = root / "skills.json"
    if not manifest_path.is_file():
        return None, ["skills.json: file not found"]
    try:
        raw_text = manifest_path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, [f"skills.json: failed to read file ({exc})"]
    try:
        data = load_json_no_duplicates(raw_text)
    except ValueError as exc:
        return None, [f"skills.json: invalid JSON ({exc})"]
    if not isinstance(data, dict):
        return None, ["skills.json: root value must be a JSON object"]
    errors = []
    missing = sorted(REQUIRED_MANIFEST_KEYS - set(data.keys()))
    extra = sorted(set(data.keys()) - REQUIRED_MANIFEST_KEYS)
    if missing:
        errors.append(f"skills.json: missing required key(s): {', '.join(missing)}")
    if extra:
        errors.append(f"skills.json: unexpected key(s): {', '.join(extra)}")
    schema_version = data.get("schema_version")
    if type(schema_version) is not int or schema_version != 1:
        errors.append("skills.json: 'schema_version' must be integer 1")
    upstream = data.get("upstream")
    if not isinstance(upstream, str) or not UPSTREAM_RE.match(upstream):
        errors.append("skills.json: 'upstream' must match '<owner>/<repo>'")
    core_path, core_errors = validate_relative_dir(root, data.get("core_dir"), "core_dir")
    org_path, org_errors = validate_relative_dir(root, data.get("org_dir"), "org_dir")
    errors.extend(core_errors)
    errors.extend(org_errors)
    if core_path is not None and org_path is not None and core_path == org_path:
        errors.append("skills.json: 'core_dir' and 'org_dir' must be different directories")
    if errors:
        return None, errors
    return (core_path, org_path), []


def validate_skill_fields(frontmatter, slug, display_path):
    errors = []
    missing = sorted(REQUIRED_SKILL_KEYS - set(frontmatter.keys()))
    extra = sorted(set(frontmatter.keys()) - ALLOWED_SKILL_KEYS)
    if missing:
        errors.append(f"{display_path}: missing required frontmatter key(s): {', '.join(missing)}")
    if extra:
        errors.append(f"{display_path}: unexpected frontmatter key(s): {', '.join(extra)}")
    name = frontmatter.get("name")
    if not isinstance(name, str) or name == "" or name != name.strip():
        errors.append(f"{display_path}: 'name' must be a non-empty string")
    else:
        if not SLUG_RE.match(name):
            errors.append(f"{display_path}: 'name' must be a lowercase hyphenated slug")
        if name != slug:
            errors.append(f"{display_path}: 'name' ({name}) must match directory slug ({slug})")
    description = frontmatter.get("description")
    if not isinstance(description, str) or not description.strip():
        errors.append(f"{display_path}: 'description' must be a non-empty string")
    owner = frontmatter.get("owner")
    if not isinstance(owner, str) or not owner.strip():
        errors.append(f"{display_path}: 'owner' must be a non-empty string")
    if "connectors" in frontmatter:
        connectors = frontmatter["connectors"]
        if not isinstance(connectors, list):
            errors.append(f"{display_path}: 'connectors' must be a list of strings")
        else:
            seen_connectors = set()
            for item in connectors:
                if not isinstance(item, str) or item == "" or item != item.strip():
                    errors.append(f"{display_path}: 'connectors' entries must be non-empty strings")
                elif item in seen_connectors:
                    errors.append(f"{display_path}: duplicate connector id '{item}'")
                else:
                    seen_connectors.add(item)
    if "policy" in frontmatter:
        policy = frontmatter["policy"]
        if not isinstance(policy, dict):
            errors.append(f"{display_path}: 'policy' must be a mapping")
        else:
            for key, value in policy.items():
                if key not in ALLOWED_POLICY_KEYS:
                    errors.append(f"{display_path}: unexpected policy key '{key}'")
                elif not isinstance(value, bool):
                    errors.append(f"{display_path}: policy.{key} must be a boolean")
    return errors


def validate_skill_dir(root, base_dir, seen_names):
    errors = []
    count = 0
    root_resolved = root.resolve()
    for entry in sorted(base_dir.iterdir(), key=lambda p: p.name):
        if entry.name == ".gitkeep" and entry.is_file():
            continue
        rel_entry = entry.relative_to(root_resolved).as_posix()
        if not entry.is_dir():
            errors.append(f"{rel_entry}: unexpected file in skills directory")
            continue
        slug = entry.name
        if not SLUG_RE.match(slug):
            errors.append(f"{rel_entry}: directory name must be a lowercase hyphenated slug")
        skill_file = entry / "SKILL.md"
        rel_skill = skill_file.relative_to(root_resolved).as_posix()
        if not skill_file.is_file():
            errors.append(f"{rel_skill}: missing SKILL.md")
            continue
        try:
            text = skill_file.read_text(encoding="utf-8")
            fm_lines = split_frontmatter(text)
            frontmatter = parse_frontmatter(fm_lines)
        except (OSError, ValueError) as exc:
            errors.append(f"{rel_skill}: {exc}")
            continue
        count += 1
        errors.extend(validate_skill_fields(frontmatter, slug, rel_skill))
        name = frontmatter.get("name")
        if isinstance(name, str) and name != "":
            if name in seen_names:
                errors.append(
                    f"{rel_skill}: duplicate skill name '{name}' (already defined in {seen_names[name]})"
                )
            else:
                seen_names[name] = rel_skill
    return count, errors


def validate_repo(root):
    root_path = Path(root)
    dirs, manifest_errors = validate_manifest(root_path)
    if manifest_errors:
        return manifest_errors, 0
    core_dir, org_dir = dirs
    errors = []
    seen_names = {}
    core_count, core_errors = validate_skill_dir(root_path, core_dir, seen_names)
    org_count, org_errors = validate_skill_dir(root_path, org_dir, seen_names)
    errors.extend(core_errors)
    errors.extend(org_errors)
    return errors, core_count + org_count


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)
    errors, count = validate_repo(args.root)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(f"Validated {count} skill(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
