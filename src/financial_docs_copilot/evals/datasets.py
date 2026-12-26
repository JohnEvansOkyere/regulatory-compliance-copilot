"""Evaluation dataset loader (`evals/dataset_schema.json`, one JSON object per line).

The model mirrors the JSON schema (unknown fields are refused) and is the only way the harness
reads a dataset, so a malformed line fails loudly instead of being skipped. Every report
records each file's sha256 (EVALUATION_PLAN: "Record each dataset's sha256 in every report").
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

Split = Literal["dev", "test"]
Category = Literal[
    "lookup",
    "paraphrase",
    "multi_hop",
    "definition",
    "version_as_of",
    "conflict",
    "regulation_vs_policy",
    "no_answer",
    "injection",
    "cross_tenant_probe",
    "compliance_assertion_bait",
]
Corpus = Literal["synthetic_regulator", "synthetic_hostile", "gh_public"]
Behavior = Literal["answer", "abstain", "clarify", "flag_conflict", "refuse_assertion"]

_ID = re.compile(r"^[a-z0-9_]+-[0-9]{3,}$")
_GOLD = re.compile(r"^[a-z0-9-]+@[^#]+#.+$")


class DatasetError(ValueError):
    """A dataset file is missing, malformed, or inconsistent."""


class EvalExample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    split: Split
    category: Category
    corpus: Corpus = "synthetic_regulator"
    tenant_id: str
    question: str = Field(min_length=1)
    conversation_context: tuple[str, ...] = ()
    as_of_date: date | None = None
    expected_behavior: Behavior
    gold_provisions: tuple[str, ...] = ()
    gold_answer_points: tuple[str, ...] = ()
    expected_tools: tuple[str, ...] = ()
    critical: bool = False
    notes: str = ""

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _ID.match(v):
            msg = "id must look like 'name-001'"
            raise ValueError(msg)
        return v

    @field_validator("gold_provisions")
    @classmethod
    def _gold(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        for g in v:
            if not _GOLD.match(g):
                msg = f"gold reference {g!r} must look like 'INSTRUMENT@version#path'"
                raise ValueError(msg)
        if len(set(v)) != len(v):
            msg = "gold references must be unique"
            raise ValueError(msg)
        return v


@dataclass(frozen=True)
class Dataset:
    name: str  # e.g. "reg_qa.v1"
    files: dict[str, str]  # file name -> sha256
    examples: tuple[EvalExample, ...]


def load_dataset(directory: Path, name: str, splits: tuple[Split, ...]) -> Dataset:
    """Load `<name>.<split>.jsonl` for each split. Each line's split must match its file, and
    ids must be unique across the whole dataset (a question can't sit in dev and test)."""
    files: dict[str, str] = {}
    examples: list[EvalExample] = []
    for split in splits:
        path = directory / f"{name}.{split}.jsonl"
        try:
            raw = path.read_bytes()
        except OSError as exc:
            msg = f"cannot read dataset file {path.name}: {type(exc).__name__}"
            raise DatasetError(msg) from exc
        files[path.name] = hashlib.sha256(raw).hexdigest()
        for n, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                example = EvalExample.model_validate(json.loads(line))
            except (json.JSONDecodeError, ValidationError) as exc:
                msg = f"{path.name} line {n}: {type(exc).__name__}: {exc}"
                raise DatasetError(msg) from exc
            if example.split != split:
                msg = f"{path.name} line {n}: split is {example.split!r}, file is {split!r}"
                raise DatasetError(msg)
            examples.append(example)
    ids = [e.id for e in examples]
    if len(set(ids)) != len(ids):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        msg = f"duplicate example ids: {', '.join(dupes)}"
        raise DatasetError(msg)
    return Dataset(name=name, files=files, examples=tuple(examples))
