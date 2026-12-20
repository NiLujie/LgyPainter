"""Versioned, storage-independent task contracts for generation pipelines.

The current application still creates text-only batches.  These models make the
future asset workflow explicit without coupling jobs to a local directory, a
cloud bucket, or a particular model provider.
"""
from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


TASK_SCHEMA_VERSION = "1.0"
_ASSET_KINDS = Literal["image", "video", "audio"]
_MEDIA_TYPES = Literal["image", "video"]


def new_job_id() -> str:
    """Create an opaque, globally unique job ID suitable for retry and resume."""
    return f"job_{uuid.uuid4().hex}"


class AssetReference(BaseModel):
    """A reference to a managed asset; paths, URLs, and binary data are excluded."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    asset_id: str = Field(min_length=3, max_length=180, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
    kind: _ASSET_KINDS
    role: str = Field(default="reference", min_length=1, max_length=40)


class GenerationJob(BaseModel):
    """The one-job-per-JSONL-line contract used by future pipeline imports."""
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[TASK_SCHEMA_VERSION] = TASK_SCHEMA_VERSION
    job_id: str = Field(default_factory=new_job_id, min_length=12, max_length=80,
                        pattern=r"^job_[A-Za-z0-9_-]+$")
    media_type: _MEDIA_TYPES
    model: str = Field(min_length=1, max_length=120)
    prompt: str = Field(min_length=1, max_length=20000)
    input_assets: list[AssetReference] = Field(default_factory=list, max_length=64)
    parameters: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list, max_length=30)
    source: str = Field(default="interactive", min_length=1, max_length=40)

    @field_validator("prompt")
    @classmethod
    def normalize_prompt(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Prompt 不能为空")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values if value.strip()]
        if len(normalized) != len(set(normalized)):
            raise ValueError("标签不能重复")
        return normalized

    @model_validator(mode="after")
    def validate_assets(self):
        identities = [(asset.asset_id, asset.role) for asset in self.input_assets]
        if len(identities) != len(set(identities)):
            raise ValueError("同一素材不能以相同角色重复引用")
        return self


class GenerationManifest(BaseModel):
    """Batch-level JSON contract; jobs may later be streamed as JSONL instead."""
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[TASK_SCHEMA_VERSION] = TASK_SCHEMA_VERSION
    batch_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=80)
    defaults: dict[str, Any] = Field(default_factory=dict)


def build_generation_job(*, media_type: _MEDIA_TYPES, model: str, prompt: str,
                         parameters: dict[str, Any] | None = None,
                         output: dict[str, Any] | None = None,
                         input_assets: list[AssetReference] | None = None,
                         source: str = "interactive") -> dict[str, Any]:
    """Create a serializable job dict for existing batch persistence.

    Callers use this even for today's text-only flows, keeping old and future
    workflows on the same durable task contract.
    """
    return GenerationJob(
        media_type=media_type,
        model=model,
        prompt=prompt,
        parameters=parameters or {},
        output=output or {},
        input_assets=input_assets or [],
        source=source,
    ).model_dump(mode="json")
