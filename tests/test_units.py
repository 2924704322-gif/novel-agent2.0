"""纯逻辑单元测试（无 API / 无 ChromaDB 依赖），覆盖 M1 各层核心函数。

运行：conda run -n langchain1.2 python tests/test_units.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PASSED = 0


def check(name: str, fn) -> None:
    global PASSED
    fn()
    PASSED += 1
    print(f"  ok - {name}")


# ---------- llm.structured.extract_json ----------

def t_extract_json_direct():
    from src.llm.structured import extract_json

    assert extract_json('{"a": 1}') == {"a": 1}


def t_extract_json_fenced():
    from src.llm.structured import extract_json

    text = '好的，以下是结果：\n```json\n{"title": "测试", "n": 2}\n```\n希望有帮助'
    assert extract_json(text) == {"title": "测试", "n": 2}


def t_extract_json_braces():
    from src.llm.structured import extract_json

    text = '前置说明 {"nested": {"k": [1, 2]}} 尾部文字'
    assert extract_json(text) == {"nested": {"k": [1, 2]}}


# ---------- agents.prompt_loader ----------

def t_render_prompt_ok():
    from src.agents.prompt_loader import render_prompt

    out = render_prompt(
        "summarizer", chapter="3", chapter_text="正文内容", foreshadowing="（无）",
        finale_directive="", state_board="（空）",
    )
    assert "正文内容" in out and "{{" not in out


def t_render_prompt_missing_var():
    from src.agents.prompt_loader import render_prompt

    try:
        render_prompt("summarizer", chapter="3")  # 缺 chapter_text/foreshadowing
    except (KeyError, ValueError):
        return
    raise AssertionError("缺失变量应 Fail-Fast")


# ---------- agents.schemas ----------

def t_review_overall():
    from src.agents.schemas import ReviewOutput

    r = ReviewOutput(consistency=8, plot=9, continuity=7, prose=8, comment="", issues=[])
    assert r.overall == 8.0


def t_outline_schema_roundtrip():
    from src.agents.schemas import OutlineOutput

    data = {
        "book_title": "书名",
        "theme": "主题",
        "volumes": [
            {
                "volume": 1,
                "title": "卷一",
                "summary": "概要",
                "chapters": [
                    {"chapter": 1, "title": "第一章", "outline": "细纲", "characters": ["主角"]}
                ],
            }
        ],
        "foreshadowing": [
            {"id": "F1", "desc": "神秘玉佩", "planted_ch": 1, "resolve_ch": 8}
        ],
    }
    o = OutlineOutput.model_validate(data)
    dumped = o.model_dump()
    assert dumped["volumes"][0]["chapters"][0]["title"] == "第一章"
    assert dumped["foreshadowing"][0]["id"] == "F1"


# ---------- memory.retriever.chunk_markdown ----------

def t_chunk_markdown():
    from src.memory.retriever import chunk_markdown

    text = "# 标题A\n\n" + "内容甲。" * 30 + "\n\n## 标题B\n\n" + "内容乙。" * 200
    chunks = chunk_markdown(text)
    assert len(chunks) >= 2
    assert all(len(c) <= 600 for c in chunks), "分块应 ≤600 字"


# ---------- memory.md_store ----------

def t_slugify():
    from src.memory.md_store import slugify

    assert slugify("林 风") == "林-风"
    assert slugify("Hello World!") == "Hello-World"
    assert slugify("!!!") == "unnamed"


def t_chapter_paths():
    from src.memory.md_store import MdStore

    assert MdStore.chapter_rel_path(1, 3) == "chapters/vol-01/ch-003.md"
    assert MdStore.summary_rel_path(12) == "summaries/ch-012.summary.md"
    assert MdStore.review_rel_path(5) == "reviews/ch-005.review.md"


# ---------- config.settings 占位符解析 ----------

def t_env_placeholder():
    import os

    from src.config.settings import _resolve_env_placeholders

    os.environ["UT_FAKE_KEY"] = "sk-test-123"
    try:
        data = {"api_key": "${UT_FAKE_KEY}", "keep": "${UT_NOT_SET}", "n": 1}
        out = _resolve_env_placeholders(data)
        assert out["api_key"] == "sk-test-123"
        assert out["keep"] == "${UT_NOT_SET}"  # 未设置保留原文，探活时报错
        assert out["n"] == 1
    finally:
        del os.environ["UT_FAKE_KEY"]


# ---------- orchestrator.state ----------

def t_chapter_plans_sorted():
    from src.orchestrator.state import chapter_plans

    state = {
        "outline": {
            "volumes": [
                {"volume": 2, "chapters": [{"chapter": 3, "title": "c", "outline": ""}]},
                {
                    "volume": 1,
                    "chapters": [
                        {"chapter": 2, "title": "b", "outline": ""},
                        {"chapter": 1, "title": "a", "outline": ""},
                    ],
                },
            ]
        }
    }
    plans = chapter_plans(state)
    assert [p["chapter"] for p in plans] == [1, 2, 3]


if __name__ == "__main__":
    tests = [
        ("extract_json 直接解析", t_extract_json_direct),
        ("extract_json 代码块提取", t_extract_json_fenced),
        ("extract_json 花括号范围", t_extract_json_braces),
        ("render_prompt 变量替换", t_render_prompt_ok),
        ("render_prompt 缺失变量 Fail-Fast", t_render_prompt_missing_var),
        ("ReviewOutput.overall 四维平均", t_review_overall),
        ("OutlineOutput 序列化往返", t_outline_schema_roundtrip),
        ("chunk_markdown 两级分块", t_chunk_markdown),
        ("slugify 中文保留", t_slugify),
        ("章节路径约定", t_chapter_paths),
        ("${ENV_VAR} 占位符解析", t_env_placeholder),
        ("chapter_plans 排序", t_chapter_plans_sorted),
    ]
    for name, fn in tests:
        check(name, fn)
    print(f"\nunit-tests-ok | {PASSED}/{len(tests)} passed")
