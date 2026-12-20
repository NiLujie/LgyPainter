"""Validate JSONL generation plans without submitting them to a provider.

The preflight layer is deliberately storage- and transport-agnostic: plan rows
hold managed asset IDs only, while binary bytes remain in the asset library.
It is safe to use before an upstream provider's reference-media payload is
verified, because it never sends a generation request.
"""
from __future__ import annotations

import json
from collections import Counter
from typing import Callable

from pydantic import ValidationError

from task_schema import GenerationJob


MAX_PIPELINE_JOBS = 1000
MAX_JSONL_BYTES = 10 * 1024 * 1024


class PipelinePreflightError(ValueError):
    pass


def _asset_capability_name(kind: str) -> str:
    return {"image": "images", "video": "videos", "audio": "audios"}[kind]


def parse_jobs_jsonl(raw: bytes | str) -> list[GenerationJob]:
    """Parse strict, one-JSON-object-per-line task input without filesystem access."""
    if isinstance(raw, bytes):
        if len(raw) > MAX_JSONL_BYTES:
            raise PipelinePreflightError("jobs.jsonl 不能超过 10 MB")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PipelinePreflightError("jobs.jsonl 必须为 UTF-8 编码") from exc
    else:
        text = raw
        if len(text.encode("utf-8")) > MAX_JSONL_BYTES:
            raise PipelinePreflightError("jobs.jsonl 不能超过 10 MB")

    jobs: list[GenerationJob] = []
    ids: set[str] = set()
    for line_number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if len(jobs) >= MAX_PIPELINE_JOBS:
            raise PipelinePreflightError(f"单个 jobs.jsonl 最多 {MAX_PIPELINE_JOBS} 条任务")
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PipelinePreflightError(f"第 {line_number} 行不是有效 JSON") from exc
        try:
            job = GenerationJob.model_validate(value)
        except ValidationError as exc:
            raise PipelinePreflightError(f"第 {line_number} 行任务结构无效：{exc.errors()[0]['msg']}") from exc
        if job.job_id in ids:
            raise PipelinePreflightError(f"第 {line_number} 行 job_id 重复：{job.job_id}")
        ids.add(job.job_id)
        jobs.append(job)
    if not jobs:
        raise PipelinePreflightError("jobs.jsonl 中没有有效任务")
    return jobs


def preflight_jobs(raw: bytes | str, *, image_models: dict, video_models: dict,
                   get_asset: Callable[[str], dict]) -> dict:
    """Validate asset IDs, types and declared model limits.

    A plan is `ready_for_submission` only when every reference transport is
    verified.  Current catalog entries remain parseable and actionable for
    planning, but are explicitly blocked from submission until their upstream
    payload adapter has passed a real smoke test.
    """
    jobs = parse_jobs_jsonl(raw)
    warnings: list[dict] = []
    blocked: list[dict] = []
    referenced_asset_ids: set[str] = set()

    for job in jobs:
        catalog = image_models if job.media_type == "image" else video_models
        model = catalog.get(job.model)
        if not model:
            blocked.append({"job_id": job.job_id, "message": f"未知或已下架模型：{job.model}"})
            continue
        capabilities = model.get("input_capabilities") or {}
        transport = capabilities.get("transport") or {}
        counts = Counter(asset.kind for asset in job.input_assets)
        for reference in job.input_assets:
            try:
                asset = get_asset(reference.asset_id)
            except Exception:
                blocked.append({"job_id": job.job_id, "message": f"素材不存在：{reference.asset_id}"})
                continue
            if asset.get("kind") != reference.kind:
                blocked.append({"job_id": job.job_id, "message": f"素材类型不匹配：{reference.asset_id}"})
            referenced_asset_ids.add(reference.asset_id)
        for asset_kind, quantity in counts.items():
            capability = capabilities.get(_asset_capability_name(asset_kind), {})
            status = capability.get("status", "unknown")
            maximum = capability.get("max_items")
            if status == "unsupported":
                blocked.append({"job_id": job.job_id, "message": f"{model.get('label', job.model)} 不支持{asset_kind}参考素材"})
            elif maximum is not None and quantity > maximum:
                blocked.append({"job_id": job.job_id, "message": f"{asset_kind}参考素材超过模型上限（{quantity}/{maximum}）"})
            elif status != "verified":
                warnings.append({"job_id": job.job_id, "message": f"{asset_kind}参考能力尚未通过真实接口验证"})
        if job.input_assets and transport.get("status") != "verified":
            blocked.append({"job_id": job.job_id, "message": "参考素材传输字段尚未验证，计划只可预检，不能提交"})

    return {
        "schema_version": "1.0",
        "job_count": len(jobs),
        "asset_count": len(referenced_asset_ids),
        "ready_for_submission": not blocked,
        "warnings": warnings,
        "blocked": blocked,
        "jobs": [job.model_dump(mode="json") for job in jobs],
    }
