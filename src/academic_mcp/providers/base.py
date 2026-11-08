"""Provider 接口协议。新增数据源 = 实现协议 + 在 providers/registry.py 注册。"""
from __future__ import annotations

from typing import Protocol

from ..models import Author, Paper, WebResult


class PaperProvider(Protocol):
    """学术文献数据源。"""

    name: str

    async def search_papers(
        self, query: str, limit: int, offset: int, year: str | None
    ) -> list[Paper]: ...

    async def get_paper(self, paper_id: str) -> Paper | None:
        """paper_id 可为 DOI 或该源自身 id。"""

    async def get_citations(
        self, paper_id: str, direction: str, limit: int
    ) -> list[Paper]: ...


class AuthorProvider(Protocol):
    name: str

    async def search_authors(self, query: str, limit: int) -> list[Author]: ...

    async def get_author_works(
        self, author_id: str, limit: int, offset: int, year: str | None
    ) -> list[Paper]: ...


class WebProvider(Protocol):
    """通用网页检索/提取，具体实现由配置选择（Tavily、Brave、AnySearch…）。"""

    name: str

    async def search(self, query: str, limit: int) -> list[WebResult]: ...

    async def extract(self, url: str) -> WebResult | None: ...
