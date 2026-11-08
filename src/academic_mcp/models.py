"""统一数据模型：所有 provider 的返回都映射到这些结构。"""
from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Paper(BaseModel):
    """统一论文结构，强制携带溯源字段。"""

    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    doi: str | None = None
    abstract: str | None = None
    citation_count: int | None = None
    url: str | None = None
    pdf_url: str | None = None  # 仅合法 OA 链接
    source: str  # 数据源标识，如 "semantic_scholar"
    source_id: str  # 数据源内唯一 id
    source_url: str  # 数据源记录地址（溯源）
    retrieved_at: datetime = Field(default_factory=utcnow)

    @property
    def dedup_key(self) -> str:
        if self.doi:
            return f"doi:{self.doi.lower()}"
        normalized = "".join(
            ch for ch in self.title.lower() if ch.isalnum() or ch.isspace()
        )
        return "title:" + " ".join(normalized.split())


class Author(BaseModel):
    name: str
    author_id: str | None = None
    affiliation: str | None = None
    works_count: int | None = None
    citation_count: int | None = None
    url: str | None = None
    source: str
    source_url: str
    retrieved_at: datetime = Field(default_factory=utcnow)


class WebResult(BaseModel):
    title: str
    url: str
    snippet: str | None = None
    content: str | None = None  # extract_webpage 时填充
    source: str
    retrieved_at: datetime = Field(default_factory=utcnow)


class ToolError(BaseModel):
    """工具失败时返回该结构，不向 Agent 抛异常。"""

    error: str
    hint: str | None = None
