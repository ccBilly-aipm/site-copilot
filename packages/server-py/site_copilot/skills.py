"""Zero-dependency SKILL.md loader (YAML front matter + Markdown body)."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from .models import GuideSpec, SkillDescriptor, ToolSpec

_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,79}$")
_TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
_SAFE_ROUTE_RE = re.compile(r"^(/|#/)")


def _parse_scalar(raw: str) -> Any:
    value = raw.strip()
    if value == "" or value in ("null", "~"):
        return None
    if value == "true":
        return True
    if value == "false":
        return False
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        quote = value[0]
        inner = value[1:-1]
        if quote == '"':
            try:
                return json.loads(value)
            except ValueError:
                return inner
        return inner.replace("''", "'")
    if (value.startswith("[") and value.endswith("]")) or (value.startswith("{") and value.endswith("}")):
        try:
            return json.loads(value)
        except ValueError:
            if value.startswith("[") and value.endswith("]"):
                inner = value[1:-1].strip()
                if not inner:
                    return []
                return [_parse_scalar(part) for part in inner.split(",")]
            return value
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value


def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def parse_yaml_subset(text: str) -> dict[str, Any]:
    """Parse standard YAML front matter (mappings, nested maps, block/inline lists, scalars)."""
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        cleaned = _strip_comment(raw)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.strip()))

    if not lines:
        return {}

    def parse_block(index: int, min_indent: int) -> tuple[Any, int]:
        indent, content = lines[index]
        if content.startswith("- ") or content == "-":
            return parse_list(index, indent)
        return parse_map(index, indent)

    def parse_list(index: int, list_indent: int) -> tuple[list[Any], int]:
        items: list[Any] = []
        while index < len(lines):
            indent, content = lines[index]
            if indent < list_indent or not (content.startswith("- ") or content == "-"):
                break
            if indent > list_indent:
                break
            rest = content[1:].strip()
            if not rest:
                index += 1
                if index < len(lines) and lines[index][0] > list_indent:
                    child, index = parse_block(index, lines[index][0])
                    items.append(child)
                else:
                    items.append(None)
                continue

            # Inline dict item: "- key: val" or "- key:" (must have space or EOL after colon)
            mapping_match = (
                re.match(r"^([^\s:]+):(?:\s+(.*)|$)", rest)
                if not rest.startswith(("{", "[", '"', "'"))
                else None
            )
            if mapping_match:
                key = mapping_match.group(1).strip()
                val = (mapping_match.group(2) or "").strip()
                if key:
                    item_map: dict[str, Any] = {}
                    index += 1
                    if val == "":
                        if index < len(lines) and lines[index][0] > list_indent + 2:
                            child, index = parse_block(index, lines[index][0])
                            item_map[key] = child
                        else:
                            item_map[key] = None
                    else:
                        item_map[key] = _parse_scalar(val)
                    # Consume sibling keys belonging to this list item mapping
                    while index < len(lines) and lines[index][0] > list_indent:
                        sub_indent, sub_content = lines[index]
                        if sub_content.startswith("- "):
                            break
                        sub_match = re.match(r"^([^\s:]+):(?:\s+(.*)|$)", sub_content)
                        if not sub_match:
                            break
                        sub_key = sub_match.group(1).strip()
                        sub_val = (sub_match.group(2) or "").strip()
                        index += 1
                        if sub_val == "":
                            if index < len(lines) and lines[index][0] > sub_indent:
                                child, index = parse_block(index, lines[index][0])
                                item_map[sub_key] = child
                            else:
                                item_map[sub_key] = None
                        else:
                            item_map[sub_key] = _parse_scalar(sub_val)
                    items.append(item_map)
                    continue

            items.append(_parse_scalar(rest))
            index += 1
        return items, index

    def parse_map(index: int, map_indent: int) -> tuple[dict[str, Any], int]:
        mapping: dict[str, Any] = {}
        while index < len(lines):
            indent, content = lines[index]
            if indent < map_indent:
                break
            if indent > map_indent:
                break
            if content.startswith("- "):
                break
            key, sep, val = content.partition(":")
            if not sep:
                raise ValueError(f"Invalid front matter line: {content}")
            key = key.strip()
            val = val.strip()
            index += 1
            if val == "":
                if index < len(lines) and lines[index][0] > map_indent:
                    child, index = parse_block(index, lines[index][0])
                    mapping[key] = child
                else:
                    mapping[key] = None
            else:
                mapping[key] = _parse_scalar(val)
        return mapping, index

    parsed, _ = parse_block(0, lines[0][0])
    if not isinstance(parsed, dict):
        raise ValueError("Front matter root must be a YAML mapping")
    return parsed


def _split_front_matter(markdown_text: str) -> tuple[dict[str, Any], str]:
    normalized = markdown_text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        raise ValueError("SKILL.md must start with YAML front matter delimited by ---")
    end_marker = normalized.find("\n---", 4)
    if end_marker < 0:
        raise ValueError("SKILL.md missing closing --- front matter delimiter")
    raw_front = normalized[4:end_marker]
    body = normalized[end_marker + 4 :].lstrip("\n")
    return parse_yaml_subset(raw_front), body


def _as_str_tuple(value: Any) -> tuple[str, ...]:
    if not value:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    raise ValueError("Expected list of strings")


def parse_skill_markdown(markdown_text: str, *, fallback_id: str = "") -> SkillDescriptor:
    """Parse a SKILL.md document into a validated SkillDescriptor."""
    front, body = _split_front_matter(markdown_text)

    skill_id = str(front.get("id") or fallback_id).strip()
    if not _ID_RE.match(skill_id):
        raise ValueError(f"Invalid skill id: {skill_id!r}")

    name = str(front.get("name") or skill_id).strip()
    description = str(front.get("description") or "").strip()
    if not description:
        raise ValueError(f"Skill {skill_id!r} requires a description")

    required_scopes = _as_str_tuple(front.get("required_scopes"))

    match_obj = front.get("match") or {}
    if not isinstance(match_obj, dict):
        raise ValueError(f"Skill {skill_id!r} match must be a mapping")
    routes = _as_str_tuple(match_obj.get("routes"))
    intents = _as_str_tuple(match_obj.get("intents"))

    raw_tools = front.get("tools") or []
    if not isinstance(raw_tools, list):
        raise ValueError(f"Skill {skill_id!r} tools must be a list")

    tools: list[ToolSpec] = []
    for raw_tool in raw_tools:
        if not isinstance(raw_tool, dict):
            raise ValueError(f"Skill {skill_id!r} tool entry must be a mapping")
        tool_name = str(raw_tool.get("name") or "").strip()
        if not _TOOL_NAME_RE.match(tool_name):
            raise ValueError(f"Invalid tool name: {tool_name!r}")
        risk = str(raw_tool.get("risk") or "read").strip()
        if risk not in ("read", "write", "sensitive"):
            raise ValueError(f"Invalid risk level {risk!r} for tool {tool_name!r}")
        confirmation = str(
            raw_tool.get("confirmation") or ("required" if risk in ("write", "sensitive") else "none")
        ).strip()
        if confirmation not in ("none", "required"):
            raise ValueError(f"Invalid confirmation mode {confirmation!r} for tool {tool_name!r}")
        if risk in ("write", "sensitive"):
            confirmation = "required"
        params = raw_tool.get("parameters")
        if params is None:
            params = {"type": "object", "properties": {}, "additionalProperties": False}
        elif not isinstance(params, dict):
            raise ValueError(f"Tool {tool_name!r} parameters must be a JSON Schema object")

        tools.append(
            ToolSpec(
                name=tool_name,
                label=str(raw_tool.get("label") or tool_name).strip(),
                description=str(raw_tool.get("description") or "").strip() or tool_name,
                risk=risk,  # type: ignore[arg-type]
                confirmation=confirmation,  # type: ignore[arg-type]
                required_scopes=_as_str_tuple(raw_tool.get("required_scopes")),
                parameters=params,
            )
        )

    guide: GuideSpec | None = None
    raw_guide = front.get("guide")
    if isinstance(raw_guide, dict):
        links: list[dict[str, str]] = []
        for raw_link in raw_guide.get("links") or []:
            if not isinstance(raw_link, dict):
                continue
            route = str(raw_link.get("route") or "").strip()
            label = str(raw_link.get("label") or route).strip()
            if route and _SAFE_ROUTE_RE.match(route) and not route.startswith("//"):
                links.append({"label": label, "route": route})
        guide = GuideSpec(
            title=str(raw_guide.get("title") or name).strip(),
            summary=str(raw_guide.get("summary") or description).strip(),
            steps=_as_str_tuple(raw_guide.get("steps")),
            links=tuple(links),
        )

    return SkillDescriptor(
        id=skill_id,
        name=name,
        description=description,
        routes=routes,
        intents=intents,
        tools=tuple(tools),
        required_scopes=required_scopes,
        guide=guide,
        instructions=body.strip(),
    )


def load_skills_dir(directory: str | Path) -> list[SkillDescriptor]:
    """Load all */SKILL.md files under directory in deterministic sorted order."""
    root = Path(directory)
    if not root.is_dir():
        return []
    skills: list[SkillDescriptor] = []
    for path in sorted(root.glob("*/SKILL.md")):
        content = path.read_text(encoding="utf-8")
        skills.append(parse_skill_markdown(content, fallback_id=path.parent.name))
    return skills
