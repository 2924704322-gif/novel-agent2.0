"""书目「完结」状态测试（修复：跑完后书架/顶栏一直显示「生成中」）。

不触发真实生成：临时造小说目录并直接操作 SessionHub 会话状态，
用 FastAPI TestClient 校验 /api/books 的 active / finished 字段、
active_ids 排除 done、以及已完结的书允许删除（不再 409）。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_book_finish.py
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
from src.web.server import SessionHub, create_app  # noqa: E402

BOOK_DEF = "_fin_test_def"    # 默认书
BOOK_FULL = "_fin_test_full"  # 计划 3 章、全部定稿 → 完结（能扛重启）
BOOK_PART = "_fin_test_part"  # 计划 3 章、定稿 2 章 → 未完结
BOOK_SESS = "_fin_test_sess"  # 计划 2 章、靠会话 _done 标记完结

ALL_BOOKS = (BOOK_DEF, BOOK_FULL, BOOK_PART, BOOK_SESS)

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1
    print(f"  ok - {label}")


def _seed_book(novel_id: str, title: str, planned: int, approved: int) -> None:
    """造一部书：outline.md 计划 planned 章（单卷），已定稿 approved 章。"""
    store = MdStore(get_settings().novels_dir / novel_id, auto_git=False)
    volumes = [{
        "volume": 1,
        "title": "第一卷",
        "depends_on": [],
        "chapters": [{"chapter": i + 1, "title": f"c{i + 1}"} for i in range(planned)],
    }]
    store.write("settings/outline.md", f"# {title}",
                {"title": title, "volumes": volumes})
    for ch in range(1, approved + 1):
        store.write(MdStore.chapter_rel_path(1, ch), f"# 第{ch}章\n\n正文。",
                    {"chapter": ch, "volume": 1, "title": f"c{ch}",
                     "status": "approved", "first_review_passed": True, "score": 8.5})


def _cleanup() -> None:
    for nid in ALL_BOOKS:
        shutil.rmtree(get_settings().novels_dir / nid, ignore_errors=True)


def main() -> None:
    _cleanup()
    _seed_book(BOOK_DEF, "默认书", planned=1, approved=0)
    _seed_book(BOOK_FULL, "已完结书", planned=3, approved=3)
    _seed_book(BOOK_PART, "进行中书", planned=3, approved=2)
    _seed_book(BOOK_SESS, "会话完结书", planned=2, approved=2)
    try:
        app = create_app(BOOK_DEF)
        client = TestClient(app)
        hub: SessionHub = app.state.hub

        # 1) 计划章数达标 → finished（不依赖会话，能扛重启）
        books = {b["novel_id"]: b for b in client.get("/api/books").json()["books"]}
        check(books[BOOK_FULL]["finished"] and not books[BOOK_FULL]["active"],
              "定稿数达到计划章数 → finished=True、active=False")
        check(not books[BOOK_PART]["finished"] and not books[BOOK_PART]["active"],
              "定稿数未达计划 → finished=False")

        # 2) 会话已 done → active=False、finished=True（done 路径）
        sess = hub.get_or_create(BOOK_SESS)
        sess._started = True
        sess._done = True
        check(BOOK_SESS not in hub.active_ids(), "已完结会话不在 active_ids 中")
        check(BOOK_SESS in hub.done_ids(), "已完结会话在 done_ids 中")
        books = {b["novel_id"]: b for b in client.get("/api/books").json()["books"]}
        check(not books[BOOK_SESS]["active"] and books[BOOK_SESS]["finished"],
              "会话 done 的书 active=False、finished=True")

        # 3) 会话进行中（started 未 done）→ active=True、finished=False
        part = hub.get_or_create(BOOK_PART)
        part._started = True
        check(BOOK_PART in hub.active_ids(), "started 未 done 的会话算 active")
        books = {b["novel_id"]: b for b in client.get("/api/books").json()["books"]}
        check(books[BOOK_PART]["active"] and not books[BOOK_PART]["finished"],
              "进行中会话 active=True、finished=False")
        part._started = False

        # 4) 进行中会话即使定稿数达标，也优先显示 active 而非 finished
        full = hub.get_or_create(BOOK_FULL)
        full._started = True
        books = {b["novel_id"]: b for b in client.get("/api/books").json()["books"]}
        check(books[BOOK_FULL]["active"] and not books[BOOK_FULL]["finished"],
              "进行中优先于完结：active=True 时 finished=False")
        full._started = False

        # 5) 已完结的书允许删除（不再被 409 拦）
        r = client.delete(f"/api/books/{BOOK_FULL}")
        check(r.status_code == 200 and r.json()["ok"], "已完结书可删除（不再 409）")
        check(not (get_settings().novels_dir / BOOK_FULL).exists(), "删书后目录已清除")

        print(f"book-finish-tests-ok | {passed} assertions passed")
    finally:
        _cleanup()


if __name__ == "__main__":
    main()
