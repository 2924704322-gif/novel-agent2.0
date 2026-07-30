"""Web 审阅界面增强测试（v2.0 P2）。

不触发真实生成/探活：临时造一部含 draft 章节 + 审查报告的小说，
用 FastAPI TestClient 校验 /api/queue 只读接口；再直接调
ReviewSession._enrich_chapter_payload / snapshot 校验重稿 diff 与评分趋势。
结束后清理临时目录。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_web_review_ux.py
"""

from __future__ import annotations

import os
import shutil
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402

from src.config.settings import get_settings  # noqa: E402
from src.memory.md_store import MdStore  # noqa: E402
from src.web.server import ReviewSession, create_app  # noqa: E402

NOVEL_ID = "_web_ux_smoke_test"

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1


def _seed(novel_dir):
    store = MdStore(novel_dir, auto_git=False)
    # 已定稿章节（不应出现在待审队列）
    store.write(
        MdStore.chapter_rel_path(1, 1),
        "# 第1章 起\n\n正文。",
        {"chapter": 1, "title": "起", "volume": 1, "status": "approved",
         "first_review_passed": True, "score": 8.0},
    )
    # 起草中章节（应出现在队列，升序在第 3 章之前）
    store.write(
        MdStore.chapter_rel_path(3, 1),
        "# 第3章 转\n\n草稿正文。",
        {"chapter": 3, "title": "转", "volume": 1, "status": "draft", "attempt": 2},
    )
    store.write(
        MdStore.chapter_rel_path(2, 1),
        "# 第2章 承\n\n草稿正文。",
        {"chapter": 2, "title": "承", "volume": 1, "status": "draft", "attempt": 1},
    )
    # 第 3 章已有一份审查报告（队列项应附 overall）
    store.write(
        MdStore.review_rel_path(3),
        "# 第3章 审查\n\n评分见 frontmatter。",
        {"chapter": 3, "attempt": 1, "overall": 6.5, "verdict": "reject"},
    )


def test_queue_api():
    novel_dir = get_settings().novels_dir / NOVEL_ID
    if novel_dir.exists():
        shutil.rmtree(novel_dir)
    _seed(novel_dir)
    try:
        client = TestClient(create_app(NOVEL_ID))

        r = client.get("/api/queue")
        check(r.status_code == 200, "queue 接口 200")
        q = r.json()["queue"]
        check(len(q) == 2, "只返回 2 个 draft 章节（approved 排除）")
        check([x["chapter"] for x in q] == [2, 3], "待审队列按章号升序")
        check(q[0]["attempt"] == 1 and q[1]["attempt"] == 2, "attempt 透传")
        check("overall" not in q[0], "无审查报告的章节不含 overall")
        check(q[1].get("overall") == 6.5, "有审查报告的章节附带 overall")

        # status 仍暴露 review_history 字段（初始为空）
        s = client.get("/api/status").json()
        check(s.get("review_history") == [], "status 暴露空 review_history")
    finally:
        shutil.rmtree(novel_dir, ignore_errors=True)


def test_enrich_and_history():
    sess = ReviewSession(NOVEL_ID)

    # 第 1 稿：无上一稿，累积一条评分历史
    p1 = sess._enrich_chapter_payload({
        "type": "chapter_review", "chapter": 5, "attempt": 1,
        "draft_text": "第一行\n第二行\n第三行",
        "review": {"consistency": 8, "plot": 8, "continuity": 8, "prose": 8},
    })
    check("previous_draft" not in p1, "首稿无 previous_draft")
    check(len(sess._review_history) == 1, "首稿记录一条评分历史")
    check(sess._review_history[0]["overall"] == 8.0, "首稿 overall=8.0")

    # 第 2 稿：应附带第 1 稿全文 + previous_attempt，再累积一条历史
    p2 = sess._enrich_chapter_payload({
        "type": "chapter_review", "chapter": 5, "attempt": 2,
        "draft_text": "第一行\n第二行改\n第三行\n第四行",
        "review": {"consistency": 9, "plot": 9, "continuity": 8, "prose": 8},
    })
    check(p2.get("previous_attempt") == 1, "重稿 previous_attempt=1")
    check(p2.get("previous_draft") == "第一行\n第二行\n第三行", "重稿附带上一稿全文")
    check(len(sess._review_history) == 2, "重稿再记录一条历史")
    check(sess._review_history[1]["overall"] == 8.5, "重稿 overall=8.5")

    # 非章节 payload（大纲）不改写、不入历史
    outline_payload = {"type": "outline_review", "outline": {}}
    out = sess._enrich_chapter_payload(outline_payload)
    check(out is outline_payload, "大纲 payload 原样返回")
    check(len(sess._review_history) == 2, "大纲不计入评分历史")

    # snapshot 暴露累积的评分历史
    snap = sess.snapshot()
    check(len(snap["review_history"]) == 2, "snapshot 暴露 2 条评分历史")


def main():
    test_queue_api()
    test_enrich_and_history()
    print(f"web-review-ux-tests-ok | {passed} assertions passed")


if __name__ == "__main__":
    main()
