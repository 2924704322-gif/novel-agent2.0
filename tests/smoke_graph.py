"""编排层冒烟测试：验证图结构编译、状态展开逻辑与 CLI 导入（不发真实 API 请求）。"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_state_helpers():
    from src.orchestrator.state import chapter_plans, plan_for_chapter

    outline = {
        "book_title": "测试书",
        "volumes": [
            {
                "volume": 1,
                "title": "第一卷",
                "chapters": [
                    {"chapter": 1, "title": "开端", "outline": "主角登场"},
                    {"chapter": 2, "title": "转折", "outline": "危机来临"},
                ],
            },
            {
                "volume": 2,
                "title": "第二卷",
                "chapters": [{"chapter": 3, "title": "高潮", "outline": "决战"}],
            },
        ],
    }
    state = {"outline": outline}
    plans = chapter_plans(state)
    assert len(plans) == 3, f"应展开 3 章，实际 {len(plans)}"
    assert plans[0]["volume"] == 1 and plans[2]["volume"] == 2

    p = plan_for_chapter(state, 2)
    assert p and p["title"] == "转折"
    assert plan_for_chapter(state, 99) is None
    print("state-helpers-ok")


def test_graph_compiles():
    """用哑元 Pipeline 编译图：验证节点/边/checkpointer 装配无误。"""
    from src.orchestrator.graph import Pipeline, build_graph

    pipe = Pipeline(
        registry=None,
        store=None,
        memory=None,
        architect=None,
        writer=None,
        editor=None,
        summarizer=None,
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        graph = build_graph(pipe, Path(td) / "ckpt.sqlite")
        nodes = set(graph.get_graph().nodes)
        expected = {
            "architect",
            "outline_review",
            "assemble_context",
            "writer",
            "editor",
            "human_review",
            "writeback",
        }
        missing = expected - nodes
        assert not missing, f"缺少节点: {missing}"
    print("graph-compile-ok |", len(nodes), "nodes")


def test_editor_verdict():
    from src.agents.editor import verdict_of

    assert verdict_of(9.0) == "pass"
    assert verdict_of(8.0) == "pass"
    assert verdict_of(7.0) == "partial_rewrite"
    assert verdict_of(6.0) == "partial_rewrite"
    assert verdict_of(5.9) == "full_rewrite"
    print("verdict-ok")


def test_cli_imports():
    from src.cli.main import app  # noqa: F401
    from src.orchestrator.bootstrap import build_pipeline  # noqa: F401

    print("cli-import-ok")


if __name__ == "__main__":
    test_state_helpers()
    test_editor_verdict()
    test_graph_compiles()
    test_cli_imports()
    print("orchestrator-smoke-ok")
