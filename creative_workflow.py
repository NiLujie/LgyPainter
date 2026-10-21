"""创作需求单、覆盖计划与程序预检；不执行模型或生成请求。"""
from __future__ import annotations

import hashlib
import json
import random
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from config import IMAGE_MODELS, MAX_IMAGES_PER_BATCH, MAX_VIDEOS_PER_BATCH
from video_models import build_video_payload

METHOD_VERSION = "cctv-seven-layer/1.0.0"
LAYER_LABELS = {
    "viewpoint": "视角与机位", "imaging": "成像特征", "environment": "时空与环境",
    "subjects": "主体与物体", "action": "关键行为或状态", "visibility": "尺度与可见性",
    "style": "风格与约束",
}


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=80)
    media_type: Literal["image", "video"] = "image"
    model: str
    size: str = "1024x1024"
    prompts: list[str] = Field(default_factory=list, max_length=1000)
    target_count: int = Field(default=5, ge=1, le=1000)
    count_per_prompt: int = Field(default=1, ge=1, le=1000)
    seconds: int = Field(default=10, ge=1, le=60)
    resolution: str = ""
    fps: int | None = None


def validate_draft(data: dict) -> dict:
    draft = Draft.model_validate(data).model_dump()
    draft["title"] = draft["title"].strip()
    if not draft["title"]:
        raise ValueError("请填写任务名称")
    prompts = [" ".join(p.split()).strip() for p in draft["prompts"]]
    if any(not p or len(p) > 20000 for p in prompts):
        raise ValueError("提示词不能为空或超过20000字")
    if len(set(prompts)) != len(prompts):
        raise ValueError("存在重复提示词，请修改重复项")
    draft["prompts"] = prompts
    limit = MAX_IMAGES_PER_BATCH if draft["media_type"] == "image" else MAX_VIDEOS_PER_BATCH
    if max(len(prompts), draft["target_count"]) * draft["count_per_prompt"] > limit:
        raise ValueError(f"当前媒介单批最多生成 {limit} 个结果，请减少条数或每条生成数量")
    if len(prompts) > draft["target_count"]:
        raise ValueError("当前提示词条数超过目标条数")
    if draft["media_type"] == "image":
        spec = IMAGE_MODELS.get(draft["model"])
        if not spec or draft["size"] not in spec["sizes"]:
            raise ValueError("图片模型或尺寸不可用")
    else:
        build_video_payload(model=draft["model"], prompt="预检", seconds=draft["seconds"],
                            size=draft["size"], resolution=draft["resolution"], fps=draft["fps"])
    return draft


class Layers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    viewpoint: str = Field(default="", max_length=2000)
    imaging: str = Field(default="", max_length=2000)
    environment: str = Field(default="", max_length=2000)
    subjects: str = Field(default="", max_length=2000)
    action: str = Field(default="", max_length=2000)
    visibility: str = Field(default="", max_length=2000)
    style: str = Field(default="", max_length=2000)


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str = Field(default="", max_length=4000)
    layers: Layers = Field(default_factory=Layers)
    locked: list[str] = Field(default_factory=list, max_length=40)
    variable_pools: dict[str, list[str]] = Field(default_factory=dict)
    forbidden_visuals: list[str] = Field(default_factory=list, max_length=40)
    omit_terms: list[str] = Field(default_factory=list, max_length=40)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    questions: list[str] = Field(default_factory=list, max_length=8)
    task: Draft


def validate_brief(value):
    brief = Brief.model_validate(value).model_dump()
    brief["task"] = validate_draft({**brief["task"], "prompts": []})
    if len(brief["variable_pools"]) > 12:
        raise ValueError("变化维度最多12个")
    for field in ("locked", "forbidden_visuals", "omit_terms", "assumptions", "questions"):
        if any(not s.strip() or len(s) > 2000 for s in brief[field]):
            raise ValueError("需求条目不能为空或过长")
    for key, values in brief["variable_pools"].items():
        if not key or len(key) > 80 or not values or len(values) > 100:
            raise ValueError("每个变化维度需要1至100个候选项")
        if any(not s.strip() or len(s) > 500 for s in values):
            raise ValueError("变化项不能为空或过长")
        brief["variable_pools"][key] = list(dict.fromkeys(values))
    return brief


def missing_information(brief):
    questions = list(brief["questions"])
    if not brief["goal"].strip():
        questions.append("这批图片或视频主要想表现什么？")
    if not brief["layers"]["subjects"].strip():
        questions.append("画面中的主要对象是什么？")
    if not brief["layers"]["action"].strip():
        questions.append("需要表现哪一种动作或状态？")
    return list(dict.fromkeys(questions))


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def snapshot(data):
    return digest({"brief": data["brief"], "draft": data["draft"], "method": METHOD_VERSION})


def plan_variations(brief, seed):
    """每个维度均衡抽样；固定随机种子确保停止/恢复不改变分配。"""
    rng = random.Random(seed)
    count = brief["task"]["target_count"]
    columns = {}
    for name, values in brief["variable_pools"].items():
        column = (values * ((count + len(values) - 1) // len(values)))[:count]
        rng.shuffle(column)
        columns[name] = column
    return [{"id": i + 1, "variables": {name: column[i] for name, column in columns.items()}}
            for i in range(count)]


def local_issues(prompt, brief, existing):
    issues = []
    if not prompt.strip() or len(prompt) > 20000:
        issues.append("提示词为空或过长")
    if prompt in existing:
        issues.append("与已有提示词完全重复")
    for term in brief["omit_terms"]:
        if term.casefold() in prompt.casefold():
            issues.append(f"包含要求不描述的词：{term}")
    return issues
