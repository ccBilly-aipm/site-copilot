"""ConversationStore abstraction with MemoryConversationStore and 0o600 JsonlConversationStore."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import time
from typing import Any
import uuid

from .models import ModelSettings
from .security import PermissionDeniedError, ValidationError


@dataclass
class ConversationRecord:
    id: str
    owner: str
    title: str
    created: float
    updated: float
    provider: str = ""
    model: str = ""
    thinking: str = ""
    messages: list[dict[str, Any]] = field(default_factory=list)

    def to_summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "created": self.created,
            "updated": self.updated,
            "provider": self.provider,
            "model": self.model,
            "thinking": self.thinking,
        }


class ConversationStore(ABC):
    @abstractmethod
    def list_conversations(self, owner: str, limit: int = 50) -> list[dict[str, Any]]:
        ...

    @abstractmethod
    def create_conversation(self, owner: str, title: str = "New Conversation") -> dict[str, Any]:
        ...

    @abstractmethod
    def get_conversation(self, owner: str, conversation_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        ...

    @abstractmethod
    def append_message(self, owner: str, conversation_id: str, message: dict[str, Any]) -> None:
        ...

    @abstractmethod
    def update_metadata(
        self,
        owner: str,
        conversation_id: str,
        *,
        title: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        thinking: str | None = None,
    ) -> None:
        ...

    @abstractmethod
    def get_settings(self, owner: str) -> ModelSettings:
        ...

    @abstractmethod
    def save_settings(self, owner: str, settings: ModelSettings) -> ModelSettings:
        ...


def _validate_uuid(conversation_id: str) -> str:
    try:
        parsed = uuid.UUID(conversation_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValidationError("Invalid conversation id") from exc
    if str(parsed) != conversation_id:
        raise ValidationError("Invalid conversation id")
    return conversation_id


class MemoryConversationStore(ConversationStore):
    """In-memory ConversationStore ideal for demos, stateless prototypes, and tests."""

    def __init__(self) -> None:
        self._conversations: dict[str, ConversationRecord] = {}
        self._settings: dict[str, ModelSettings] = {}

    def _require(self, owner: str, conversation_id: str) -> ConversationRecord:
        _validate_uuid(conversation_id)
        rec = self._conversations.get(conversation_id)
        if rec is None or rec.owner != owner:
            raise PermissionDeniedError("Conversation not found")
        return rec

    def list_conversations(self, owner: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = [c for c in self._conversations.values() if c.owner == owner]
        rows.sort(key=lambda c: c.updated, reverse=True)
        return [c.to_summary() for c in rows[:limit]]

    def create_conversation(self, owner: str, title: str = "New Conversation") -> dict[str, Any]:
        now = time.time()
        conv_id = str(uuid.uuid4())
        rec = ConversationRecord(id=conv_id, owner=owner, title=title, created=now, updated=now)
        self._conversations[conv_id] = rec
        return rec.to_summary()

    def get_conversation(self, owner: str, conversation_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        rec = self._require(owner, conversation_id)
        return rec.to_summary(), [dict(m) for m in rec.messages]

    def append_message(self, owner: str, conversation_id: str, message: dict[str, Any]) -> None:
        rec = self._require(owner, conversation_id)
        rec.messages.append(dict(message))
        rec.updated = time.time()

    def update_metadata(
        self,
        owner: str,
        conversation_id: str,
        *,
        title: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        thinking: str | None = None,
    ) -> None:
        rec = self._require(owner, conversation_id)
        if title is not None and rec.title == "New Conversation":
            rec.title = title[:80]
        if provider is not None:
            rec.provider = provider
        if model is not None:
            rec.model = model
        if thinking is not None:
            rec.thinking = thinking
        rec.updated = time.time()

    def get_settings(self, owner: str) -> ModelSettings:
        return self._settings.get(owner, ModelSettings())

    def save_settings(self, owner: str, settings: ModelSettings) -> ModelSettings:
        self._settings[owner] = settings
        return settings


class JsonlConversationStore(ConversationStore):
    """File-backed JSONL ConversationStore enforcing 0o700 directories and 0o600 files."""

    def __init__(self, root_dir: str | Path) -> None:
        self._root = Path(root_dir).resolve()
        self._sessions_dir = self._root / "sessions"
        self._settings_file = self._root / "settings.json"
        self._ensure_private_dirs()

    def _ensure_private_dirs(self) -> None:
        for folder in (self._root, self._sessions_dir):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(folder, 0o700)

    def _session_path(self, conversation_id: str) -> Path:
        _validate_uuid(conversation_id)
        target = (self._sessions_dir / f"{conversation_id}.jsonl").resolve()
        if target.parent != self._sessions_dir:
            raise ValidationError("Invalid conversation path")
        return target

    def _write_line(self, path: Path, record: dict[str, Any]) -> None:
        payload = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, payload)
        finally:
            os.close(fd)

    def _read_session(self, path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not path.is_file():
            raise PermissionDeniedError("Conversation not found")
        meta: dict[str, Any] = {}
        messages: list[dict[str, Any]] = []
        # Split strictly on '\n' so Unicode line separators (U+2028/U+2029) inside JSON text never break lines.
        for raw_line in path.read_text(encoding="utf-8").split("\n"):
            line = raw_line.rstrip("\r")
            if not line.strip():
                continue
            item = json.loads(line)
            kind = item.get("type")
            if kind == "meta":
                meta.update(item["data"])
            elif kind == "message":
                messages.append(item["data"])
        if not meta:
            raise PermissionDeniedError("Conversation metadata missing")
        return meta, messages

    def create_conversation(self, owner: str, title: str = "New Conversation") -> dict[str, Any]:
        self._ensure_private_dirs()
        now = time.time()
        conv_id = str(uuid.uuid4())
        meta = {
            "id": conv_id,
            "owner": owner,
            "title": title,
            "created": now,
            "updated": now,
            "provider": "",
            "model": "",
            "thinking": "",
        }
        path = self._session_path(conv_id)
        self._write_line(path, {"type": "meta", "data": meta})
        return {k: v for k, v in meta.items() if k != "owner"}

    def list_conversations(self, owner: str, limit: int = 50) -> list[dict[str, Any]]:
        self._ensure_private_dirs()
        results: list[dict[str, Any]] = []
        for path in self._sessions_dir.glob("*.jsonl"):
            try:
                meta, _ = self._read_session(path)
            except Exception:
                continue
            if meta.get("owner") == owner:
                results.append({k: v for k, v in meta.items() if k != "owner"})
        results.sort(key=lambda item: item.get("updated", 0), reverse=True)
        return results[:limit]

    def get_conversation(self, owner: str, conversation_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        path = self._session_path(conversation_id)
        meta, messages = self._read_session(path)
        if meta.get("owner") != owner:
            raise PermissionDeniedError("Conversation does not belong to caller")
        return {k: v for k, v in meta.items() if k != "owner"}, messages

    def append_message(self, owner: str, conversation_id: str, message: dict[str, Any]) -> None:
        path = self._session_path(conversation_id)
        meta, _ = self._read_session(path)
        if meta.get("owner") != owner:
            raise PermissionDeniedError("Conversation does not belong to caller")
        self._write_line(path, {"type": "message", "data": dict(message)})
        self._write_line(path, {"type": "meta", "data": {"updated": time.time()}})

    def update_metadata(
        self,
        owner: str,
        conversation_id: str,
        *,
        title: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        thinking: str | None = None,
    ) -> None:
        path = self._session_path(conversation_id)
        meta, _ = self._read_session(path)
        if meta.get("owner") != owner:
            raise PermissionDeniedError("Conversation does not belong to caller")
        patch: dict[str, Any] = {"updated": time.time()}
        if title is not None and meta.get("title") == "New Conversation":
            patch["title"] = title[:80]
        if provider is not None:
            patch["provider"] = provider
        if model is not None:
            patch["model"] = model
        if thinking is not None:
            patch["thinking"] = thinking
        self._write_line(path, {"type": "meta", "data": patch})

    def _load_all_settings(self) -> dict[str, dict[str, str]]:
        if not self._settings_file.is_file():
            return {}
        try:
            data = json.loads(self._settings_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def get_settings(self, owner: str) -> ModelSettings:
        row = self._load_all_settings().get(owner)
        if not isinstance(row, dict):
            return ModelSettings()
        return ModelSettings(
            provider=str(row.get("provider", "")),
            model=str(row.get("model", "")),
            thinking=str(row.get("thinking", "")),
        )

    def save_settings(self, owner: str, settings: ModelSettings) -> ModelSettings:
        self._ensure_private_dirs()
        all_rows = self._load_all_settings()
        all_rows[owner] = settings.to_dict()
        payload = json.dumps(all_rows, ensure_ascii=False, indent=2).encode("utf-8")
        fd = os.open(self._settings_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, payload)
        finally:
            os.close(fd)
        return settings
