"""Protocol schema validation tests (strict JSON Schema enforcement + runtime parity)."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import pytest

from site_copilot import load_skills_dir, validate_page_context
from site_copilot.models import is_safe_in_site_route

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_DIR = REPO_ROOT / "protocol"
DEMO_SKILLS_DIR = REPO_ROOT / "examples" / "fastapi-demo" / "skills"


def _check_type(expected: str, value: Any) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def _compile_ecma_pattern(pattern: str) -> re.Pattern[str]:
    # Translate ECMA-262 \uXXXX escapes into literal characters and anchor ^/$ as \A/\Z.
    translated = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), pattern)
    if translated.startswith("^"):
        translated = r"\A" + translated[1:]
    if translated.endswith("$") and not translated.endswith(r"\$"):
        translated = translated[:-1] + r"\Z"
    return re.compile(translated)


def validate_against_schema(instance: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Strict recursive validator covering all keywords used in protocol/*.schema.json."""
    errors: list[str] = []

    if "oneOf" in schema:
        matches = 0
        for variant in schema["oneOf"]:
            errs = validate_against_schema(instance, variant, path)
            if not errs:
                matches += 1
        if matches != 1:
            errors.append(f"{path}: expected exactly 1 oneOf match, got {matches}")
        return errors

    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: expected const {schema['const']!r}, got {instance!r}")

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: value {instance!r} not in enum {schema['enum']!r}")

    if "type" in schema and not _check_type(schema["type"], instance):
        errors.append(f"{path}: expected type {schema['type']}, got {type(instance).__name__}")
        return errors

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: string shorter than minLength {schema['minLength']}")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append(f"{path}: string longer than maxLength {schema['maxLength']}")
        if "pattern" in schema and not _compile_ecma_pattern(schema["pattern"]).search(instance):
            errors.append(f"{path}: string {instance!r} does not match pattern {schema['pattern']!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: value {instance} < minimum {schema['minimum']}")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: array length < minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: array length > maxItems {schema['maxItems']}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(instance):
                errors.extend(validate_against_schema(item, item_schema, f"{path}[{idx}]"))

    if isinstance(instance, dict):
        if "maxProperties" in schema and len(instance) > schema["maxProperties"]:
            errors.append(f"{path}: too many properties")
        prop_names_schema = schema.get("propertyNames")
        if isinstance(prop_names_schema, dict):
            for key in instance.keys():
                errors.extend(validate_against_schema(key, prop_names_schema, f"{path}.<key:{key}>"))
        for req_key in schema.get("required") or []:
            if req_key not in instance:
                errors.append(f"{path}: missing required key {req_key!r}")
        props = schema.get("properties") or {}
        addl = schema.get("additionalProperties", True)
        for key, val in instance.items():
            if key in props:
                errors.extend(validate_against_schema(val, props[key], f"{path}.{key}"))
            elif addl is False:
                errors.append(f"{path}: unexpected additional property {key!r}")
            elif isinstance(addl, dict):
                errors.extend(validate_against_schema(val, addl, f"{path}.{key}"))

    return errors


def test_protocol_schemas_are_valid_json_documents() -> None:
    expected = {
        "page-context.schema.json": "PageContext v1",
        "skill.schema.json": "SkillDescriptor v1",
        "agent-event.schema.json": "AgentEvent v1",
    }
    for filename, title in expected.items():
        path = PROTOCOL_DIR / filename
        assert path.is_file(), f"Missing schema: {filename}"
        schema = json.loads(path.read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["title"] == title


def test_page_context_schema_and_runtime_strict_parity() -> None:
    schema = json.loads((PROTOCOL_DIR / "page-context.schema.json").read_text(encoding="utf-8"))
    assert schema["additionalProperties"] is False

    valid_sample = {
        "version": "1",
        "route": "#/orders",
        "pageId": "orders",
        "title": "Orders Overview",
        "text": "Total Orders 42",
        "hints": {"section": "commerce", "count": 42},
    }
    assert validate_against_schema(valid_sample, schema) == []
    parsed = validate_page_context(valid_sample)
    assert parsed is not None and parsed.route == "#/orders"

    # Parity check: missing version, privileged fields, unsafe routes, 65-char hint key, trailing newline pageId!
    bad_samples = [
        {"route": "/orders"},  # missing version
        {"version": "2", "route": "/orders"},
        {"version": "1", "route": "/", "role": "admin"},
        {"version": "1", "route": "/", "scopes": ["admin:all"]},
        {"version": "1", "route": "https://evil.example/x"},
        {"version": "1", "route": "//evil.example/x"},
        {"version": "1", "route": "/\\evil.example/x"},
        {"version": "1", "route": "#//evil.example/x"},
        {"version": "1", "route": "#/\\evil.example/x"},
        {"version": "1", "route": "/orders\n"},
        {"version": "1", "route": "/orders\ufeff"},
        {"version": "1", "route": "/orders\u0085"},
        {"version": "1", "route": "/orders\x9f"},
        {"version": "1", "route": " /orders"},
        {"version": "1", "route": "/orders "},
        {"version": "1", "route": "/" + "a" * 512},  # 513 chars
        {"version": "1", "route": "/orders", "pageId": "orders\n"},
        {"version": "1", "route": "/orders", "hints": {"k" * 65: "v"}},
        {"version": "1", "route": "/orders", "hints": {"": "v"}},
    ]
    for sample in bad_samples:
        assert validate_against_schema(sample, schema), f"Schema should reject {sample}"
        with pytest.raises(ValueError):
            validate_page_context(sample)

    # Non-BMP 300-emoji route (301 Unicode code points <= 512) accepted by BOTH Schema and runtime!
    emoji_route = "/" + ("😀" * 300)
    emoji_sample = {"version": "1", "route": emoji_route}
    assert validate_against_schema(emoji_sample, schema) == []
    assert validate_page_context(emoji_sample) is not None

    for bad_route in (
        "//evil",
        "/\\evil",
        "#//evil",
        "#/\\evil",
        "/orders\n",
        "/orders\ufeff",
        "/orders\u0085",
        "/orders\x9f",
        " /orders",
        "/orders ",
        "/" + "a" * 512,
        "javascript:alert(1)",
        "https://a.example",
    ):
        assert not is_safe_in_site_route(bad_route)
    for good_route in ("/", "/orders", "/orders/123?page=2", "#/", "#/settings", emoji_route):
        assert is_safe_in_site_route(good_route)


def test_demo_skills_validate_against_skill_schema() -> None:
    schema = json.loads((PROTOCOL_DIR / "skill.schema.json").read_text(encoding="utf-8"))
    skills = load_skills_dir(DEMO_SKILLS_DIR)
    assert [s.id for s in skills] == ["feedback", "page-summary"]

    for skill in skills:
        data = skill.to_dict()
        assert validate_against_schema(data, schema) == []
        for tool in data["tools"]:
            if tool["risk"] in ("write", "sensitive"):
                assert tool["confirmation"] == "required"


def test_agent_events_validate_against_agent_event_schema() -> None:
    schema = json.loads((PROTOCOL_DIR / "agent-event.schema.json").read_text(encoding="utf-8"))

    valid_events = [
        {
            "event": "meta",
            "data": {
                "conversation_id": "conv-1",
                "turn_id": "turn-1",
                "route_decision": {"state": "execute", "matched_skills": ["page-summary"], "allowed_tools": ["get_page_metrics"], "reason": "ok"},
                "trace": {"trace_id": "trc_1", "bridge": "mock", "route_state": "execute", "matched_skills": ["page-summary"], "exposed_tools": ["get_page_metrics"], "pruned_tool_count": 0, "steps": [{"stage": "route", "detail": "ok", "duration_ms": 1.2}]},
            },
        },
        {"event": "delta", "data": {"text": "Hello"}},
        {"event": "tool", "data": {"name": "get_page_metrics", "label": "Metrics", "status": "done"}},
        {"event": "ui", "data": {"type": "confirm", "token": "cfm_1234567890abcdef", "tool": "submit_feedback", "title": "Confirm", "summary": "Write", "arguments": {"category": "bug"}, "risk": "write", "expires_at": 1234567890.0}},
        {"event": "ui", "data": {"type": "ask", "question": "Pick one", "options": [{"label": "A"}], "multiple": False, "allow_other": True}},
        {"event": "ui", "data": {"type": "link", "label": "Settings", "route": "#/settings"}},
        {"event": "ui", "data": {"type": "guide", "title": "Guide", "summary": "Steps", "steps": ["Step 1"], "links": [{"label": "Orders", "route": "#/orders"}]}},
        {"event": "status", "data": {"text": "Retrying"}},
        {"event": "stopped", "data": {"reason": "user_aborted"}},
        {"event": "done", "data": {"text": "Done", "model": "m1", "provider": "mock"}},
        {"event": "error", "data": {"code": "internal_error", "message": "Safe error"}},
    ]
    for ev in valid_events:
        assert validate_against_schema(ev, schema) == [], f"Failed schema validation: {ev}"

    # Unsafe double-slash link route rejected by AgentEvent schema
    bad_link = {"event": "ui", "data": {"type": "link", "label": "Bad", "route": "//evil.example"}}
    assert validate_against_schema(bad_link, schema)
