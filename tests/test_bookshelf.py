"""多书管理与书架测试（v2.0 P4-B）。

不触发真实生成：临时造两部小说目录，用 FastAPI TestClient 校验
/api/books 列表、novel 参数路由隔离、新建书骨架、非法 ID 拒绝与缺省兼容。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_bookshelf.py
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

BOOK_A = "_shelf_test_a"
BOOK_B = "_shelf_test_b"
BOOK_NEW = "_shelf_test_new"

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1
    print(f"  ok - {label}")


def _seed_book(novel_id: str, title: str, approved: int, drafts: int) -> None:
    store = MdStore(get_settings().novels_dir / novel_id, auto_git=False)
    store.write("settings/outline.md", f"# {title}",
                {"title": title, "volumes": []})
    ch = 0
    for _ in range(approved):
        ch += 1
        store.write(MdStore.chapter_rel_path(1, ch), f"# 第{ch}章\n\n正文。",
                    {"chapter": ch, "volume": 1, "title": f"c{ch}",
                     "status": "approved", "first_review_passed": True, "score": 8.5})
    for _ in range(drafts):
        ch += 1
        store.write(MdStore.chapter_rel_path(1, ch), f"# 第{ch}章\n\n草稿。",
                    {"chapter": ch, "volume": 1, "title": f"c{ch}",
                     "status": "draft", "attempt": 1})


def _cleanup() -> None:
    for nid in (BOOK_A, BOOK_B, BOOK_NEW):
        shutil.rmtree(get_settings().novels_dir / nid, ignore_errors=True)


def main() -> None:
    _cleanup()
    _seed_book(BOOK_A, "书甲", approved=2, drafts=1)
    _seed_book(BOOK_B, "书乙", approved=1, drafts=0)
    try:
        app = create_app(BOOK_A)
        client = TestClient(app)

        # 1) /api/books 列表与元信息
        r = client.get("/api/books")
        check(r.status_code == 200, "books 接口 200")
        books = {b["novel_id"]: b for b in r.json()["books"]}
        check(BOOK_A in books and BOOK_B in books, "书架枚举出两部书")
        a, b = books[BOOK_A], books[BOOK_B]
        check(a["title"] == "书甲" and b["title"] == "书乙",
              "书名取 outline.md frontmatter title")
        check(a["chapters"] == 3 and a["approved"] == 2, "书甲 章节数/approved 正确")
        check(b["chapters"] == 1 and b["approved"] == 1, "书乙 章节数/approved 正确")
        check(a["is_default"] and not b["is_default"], "默认书标记正确")
        check(not a["active"] and not b["active"], "未启动会话时 active=False")

        # 2) novel 参数路由到独立 session（两书状态隔离）
        ra = client.get("/api/chapters").json()["chapters"]
        rb = client.get(f"/api/chapters?novel={BOOK_B}").json()["chapters"]
        check(len(ra) == 3 and len(rb) == 1, "chapters 按 novel 参数路由隔离")
        sa = client.get("/api/status").json()
        sb = client.get(f"/api/status?novel={BOOK_B}").json()
        check(sa["novel_id"] == BOOK_A and sb["novel_id"] == BOOK_B,
              "status 会话按书隔离")
        check(sa["metrics"]["approved"] == 2 and sb["metrics"]["approved"] == 1,
              "metrics 按书独立计算")
        qb = client.get(f"/api/queue?novel={BOOK_B}").json()["queue"]
        check(qb == [], "书乙无 draft 队列（与书甲隔离）")
        hub: SessionHub = app.state.hub
        check(hub.get_or_create(BOOK_A) is not hub.get_or_create(BOOK_B),
              "hub 为两书维护独立 session 实例")
        check(app.state.session is hub.get_or_create(BOOK_A),
              "app.state.session 兼容属性指向默认书")

        # 3) 新建书骨架落盘
        r = client.post("/api/books", json={"novel_id": BOOK_NEW})
        check(r.status_code == 200 and r.json()["ok"], "新建书返回 ok")
        new_dir = get_settings().novels_dir / BOOK_NEW
        check(all((new_dir / sub).is_dir()
                  for sub in ("chapters", "settings", "summaries", "reviews")),
              "新书四目录骨架落盘")
        books2 = {x["novel_id"] for x in client.get("/api/books").json()["books"]}
        check(BOOK_NEW in books2, "新书出现在书架列表")
        r = client.post("/api/books", json={"novel_id": BOOK_NEW})
        check(r.status_code == 409, "重复新建同名书返回 409")

        # 4) 非法 novel_id 拒绝
        r = client.post("/api/books", json={"novel_id": "../evil"})
        check(r.status_code == 400, "路径穿越 ID 新建被拒 400")
        r = client.post("/api/books", json={"novel_id": "含中文"})
        check(r.status_code == 400, "非 slug 字符 ID 新建被拒 400")
        r = client.get("/api/status?novel=../evil")
        check(r.status_code == 400, "非法 novel query 参数被拒 400")

        # 5) 缺省参数兼容旧行为（不带 novel 即默认书）
        r = client.get("/api/status")
        check(r.status_code == 200 and r.json()["novel_id"] == BOOK_A,
              "缺省 novel 参数走默认书（兼容旧行为）")
        r = client.get("/api/chapters/1")
        check(r.status_code == 200 and r.json()["chapter"] == 1,
              "章节详情缺省参数兼容")

        # 6) 删书（v2.0 书架删除功能）
        r = client.delete("/api/books/../evil")
        check(r.status_code in (400, 404), "路径穿越 ID 删书被拒")
        r = client.delete("/api/books/_shelf_test_none")
        check(r.status_code == 404, "删除不存在的书返回 404")
        r = client.delete(f"/api/books/{BOOK_A}")
        check(r.status_code == 409, "默认书禁删返回 409")
        hub.get_or_create(BOOK_NEW)._started = True
        r = client.delete(f"/api/books/{BOOK_NEW}")
        check(r.status_code == 409, "生成中的书禁删返回 409")
        hub.get_or_create(BOOK_NEW)._started = False
        r = client.delete(f"/api/books/{BOOK_B}")
        check(r.status_code == 200 and r.json()["ok"], "删书返回 ok")
        check(not (get_settings().novels_dir / BOOK_B).exists(), "删书后目录已清除")
        books3 = {x["novel_id"] for x in client.get("/api/books").json()["books"]}
        check(BOOK_B not in books3, "删书后从书架列表消失")

        print(f"bookshelf-tests-ok | {passed} assertions passed")
    finally:
        _cleanup()


if __name__ == "__main__":
    main()
