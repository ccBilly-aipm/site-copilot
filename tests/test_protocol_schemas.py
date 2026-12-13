"""Protocol schema validation tests for PageContext v1, SkillDescriptor v1, and AgentEvent v1."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from site_copilot import load_skills_dir, validate_page_context

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_DIR = REPO_ROOT / "protocol"
DEMO_SKILLS_DIR = REPO_ROOT / "examples" / "fastapi-demo" / "skills"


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


def test_page_context_schema_forbids_client_roles_and_scopes() -> None:
    schema = json.loads((PROTOCOL_DIR / "page-context.schema.json").read_text(encoding="utf-8"))
    assert schema["additionalProperties"] is False
    props = set(schema["properties"].keys())
    assert props == {"version", "route", "pageId", "title", "text", "hints"}
    for forbidden in ("role", "roles", "scope", "scopes", "permissions", "principal"):
        assert forbidden not in props


def test_page_context_runtime_validator_matches_schema() -> None:
    valid = validate_page_context(
        {
            "version": "1",
            "route": "#/orders",
            "pageId": "orders",
            "title": "Orders Overview",
            "text": "Total Orders 42",
            "hints": {"section": "commerce", "count": 42},
        }
    )
    assert valid is not None
    assert valid.route == "#/orders"

    # Rejects client-supplied privilege fields
    with pytest.raises(ValueError):
        validate_page_context({"version": "1", "route": "/", "role": "admin"})
    with pytest.raises(ValueError):
        validate_page_context({"version": "1", "route": "/", "scopes": ["admin:all"]})
    # Rejects unsafe external route
    with pytest.raises(ValueError):
        validate_page_context({"version": "1", "route": "https://evil.example/x"})
    with pytest.raises(ValueError):
        validate_page_context({"version": "1", "route": "//evil.example/x"})
    # Rejects wrong version
    with pytest.raises(ValueError):
        validate_page_context({"version": "2", "route": "/"})


def test_demo_skills_conform_to_skill_schema() -> None:
    schema = json.loads((PROTOCOL_DIR / "skill.schema.json").read_text(encoding="utf-8"))
    required_top = set(schema["required"])
    skills = load_skills_dir(DEMO_SKILLS_DIR)
    assert [s.id for s in skills] == ["feedback", "page-summary"]

    for skill in skills:
        data = skill.to_dict()
        assert required_top.issubset(data.keys())
        assert isinstance(data["match"]["routes"], list)
        assert isinstance(data["match"]["intents"], list)
        for tool in data["tools"]:
            assert tool["risk"] in ("read", "write", "sensitive")
            assert tool["confirmation"] in ("none", "required")
            if tool["risk"] in ("write", "sensitive"):
                assert tool["confirmation"] == "required"


def test_agent_event_schema_covers_all_eight_events_and_four_ui_cards() -> None:
    schema = json.loads((PROTOCOL_DIR / "agent-event.schema.json").read_text(encoding="utf-8"))
    variants = schema["oneOf"]
    event_names = {v["properties"]["event"]["const"] for v in variants}
    assert event_names == {"meta", "delta", "tool", "ui", "status", "stopped", "done", "error"}

    ui_variant = next(v for v in variants if v["properties"]["event"]["const"] == "ui")
    ui_types = {card["properties"]["type"]["const"] for card in ui_variant["properties"]["data"]["oneOf"]}
    assert ui_types == {"confirm", "ask", "link", "guide"}

    meta_variant = next(v for v in variants if v["properties"]["event"]["const"] == "meta")
    meta_props = meta_variant["properties"]["data"]["properties"]
    assert "route_decision" in meta_props
    assert "trace" in meta_props
