"""Provider 字段映射单测：使用录制的 API fixture，不发真实请求。"""
import json
from pathlib import Path

from academic_mcp.models import Paper
from academic_mcp.providers.semantic_scholar import _to_paper as s2_to_paper
from academic_mcp.providers.openalex import _to_paper as oa_to_paper, _reconstruct_abstract

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_s2_mapping():
    item = load("s2_paper.json")
    p = s2_to_paper(item)
    assert isinstance(p, Paper)
    assert p.title == "Example Paper on Side Channels"
    assert p.doi == "10.1234/example"
    assert p.citation_count == 42
    assert p.pdf_url == "https://example.org/paper.pdf"
    assert p.source == "semantic_scholar"
    assert p.source_url.startswith("https://api.semanticscholar.org")
    # DOI 归一化去重键
    assert p.dedup_key == "doi:10.1234/example"


def test_s2_dedup_by_title_without_doi():
    item = load("s2_paper.json")
    item["externalIds"] = {}
    item["title"] = "A  Study, on: Channels!"
    p = s2_to_paper(item)
    assert p.dedup_key.startswith("title:a study on channels")


def test_oa_mapping_and_abstract():
    item = load("oa_paper.json")
    p = oa_to_paper(item)
    assert p.source == "openalex"
    assert p.doi == "10.1234/example"
    assert p.authors == ["Alice", "Bob"]
    abstract = _reconstruct_abstract(item)
    assert abstract == "This is an abstract about security."
