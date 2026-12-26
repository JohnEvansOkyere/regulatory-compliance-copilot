"""Runtime prompt templates (`prompts/<area>/<name>.v<N>.md`; INV-03, INV-05).

* Every template is read and checked once, at startup.
* The file's SHA-256 travels with each model call's prompt version, so a trace shows exactly
  which words were sent, even if somebody edits a released file.
* Untrusted text only ever goes into the user part, between the tags the template provides. A
  look-alike of one of those tags inside the text is defused, so document text can't close its
  own block and speak as the prompt.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import JsonValue

from financial_docs_copilot.ports.llm import PromptRef

_FILE = re.compile(r"^(?P<name>[a-z][a-z0-9_]*)\.v(?P<version>[1-9][0-9]*)\.md$")
_PARTS = re.compile(
    r"\A---\n(?P<meta>.*?)\n---\n## System\n(?P<system>.*?)\n## User\n(?P<user>.*)\Z", re.DOTALL
)
_SLOT = re.compile(r"\{\{([a-z_]+)\}\}")
_TAG = re.compile(r"<([a-z_]+)>")
# Tags `render_value` and the adapters add around single items.
_ITEM_TAGS = ("provision", "turn", "item")


class PromptError(ValueError):
    """A prompt file is missing, malformed, or used with the wrong inputs."""


@dataclass(frozen=True)
class RenderedPrompt:
    system: str
    user: str


@dataclass(frozen=True)
class PromptTemplate:
    ref: PromptRef
    system: str
    user: str
    sha256: str

    @property
    def slots(self) -> frozenset[str]:
        return frozenset(_SLOT.findall(self.user))

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(_TAG.findall(self.user)) | frozenset(_ITEM_TAGS)

    def render(self, inputs: Mapping[str, JsonValue]) -> RenderedPrompt:
        if set(inputs) != self.slots:
            msg = f"{self.ref.label}: expected inputs {sorted(self.slots)}, got {sorted(inputs)}"
            raise PromptError(msg)
        # One pass over the template: a "{{slot}}" inside a value is never expanded.
        user = _SLOT.sub(lambda m: render_value(inputs[m[1]], self.tags), self.user)
        return RenderedPrompt(system=self.system, user=user)


def defuse(text: str, tags: frozenset[str]) -> str:
    """Break any opening or closing look-alike of `tags` in untrusted text. Other text is
    unchanged, so quotes of ordinary provisions still match their source."""
    names = "|".join(sorted(re.escape(t) for t in tags))
    return re.sub(rf"<(?=\s*/?\s*(?:{names})\b)", "[", text, flags=re.IGNORECASE)


def _attribute(value: object, tags: frozenset[str]) -> str:
    return defuse(str(value), tags).replace('"', "'").replace("\n", " ")


def render_value(value: JsonValue, tags: frozenset[str]) -> str:
    """Text as itself; a list of records as one tagged block each, long text in the body."""
    if value is None or value == [] or value == "":
        return "(none)"
    if isinstance(value, str):
        return defuse(value, tags)
    if isinstance(value, list):
        blocks: list[str] = []
        for item in value:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                tag = "provision" if "evidence_id" in item else "turn"
                attributes = " ".join(
                    f'{key}="{_attribute(v, tags)}"'
                    for key, v in item.items()
                    if key != "text" and v is not None
                )
                blocks.append(f"<{tag} {attributes}>\n{defuse(str(item['text']), tags)}\n</{tag}>")
            else:
                text = item if isinstance(item, str) else json.dumps(item, sort_keys=True)
                blocks.append(f"- {defuse(text, tags)}")
        return "\n".join(blocks)
    return defuse(json.dumps(value, sort_keys=True), tags)


def _load(path: Path, area: str) -> PromptTemplate:
    match = _FILE.match(path.name)
    if match is None:
        msg = f"prompt file {area}/{path.name} must be named '<name>.v<N>.md'"
        raise PromptError(msg)
    raw = path.read_bytes()
    parts = _PARTS.match(raw.decode("utf-8"))
    ref = PromptRef(prompt_id=f"{area}/{match['name']}", version=int(match["version"]))
    if parts is None:
        msg = f"prompt {ref.label} needs front matter, '## System' and '## User'"
        raise PromptError(msg)
    meta = yaml.safe_load(parts["meta"])
    if (meta.get("id"), meta.get("version")) != (ref.prompt_id, ref.version):
        msg = f"prompt {ref.label}: front matter doesn't match the file name"
        raise PromptError(msg)
    if _SLOT.search(parts["system"]):
        msg = f"prompt {ref.label}: inputs may only appear in the user part (INV-03)"
        raise PromptError(msg)
    return PromptTemplate(
        ref=ref,
        system=parts["system"].strip(),
        user=parts["user"].strip(),
        sha256=hashlib.sha256(raw).hexdigest(),
    )


class PromptLibrary:
    def __init__(self, templates: Mapping[str, PromptTemplate]) -> None:
        self._templates = dict(templates)

    @classmethod
    def load(cls, root: Path) -> PromptLibrary:
        templates = [_load(path, path.parent.name) for path in sorted(root.glob("*/*.md"))]
        return cls({t.ref.label: t for t in templates})

    @property
    def labels(self) -> frozenset[str]:
        return frozenset(self._templates)

    def get(self, ref: PromptRef) -> PromptTemplate:
        try:
            return self._templates[ref.label]
        except KeyError:
            msg = f"prompt {ref.label} has no file"
            raise PromptError(msg) from None

    def recorded_version(self, ref: PromptRef) -> str:
        """What a trace stores: the label, plus the start of the file's hash if the file exists
        (agents whose real prompts arrive in later milestones have only a label)."""
        template = self._templates.get(ref.label)
        return ref.label if template is None else f"{ref.label}+sha256:{template.sha256[:12]}"
