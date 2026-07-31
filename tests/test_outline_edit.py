"""大纲编辑落盘测试（资料库页人工改稿 → PUT /api/outline → 后续正文以此为准）。

不触发真实生成：临时造小说目录，用 FastAPI TestClient 校验 PUT /api/outline 的
落盘（frontmatter volumes + 正文）、章号连续校验、书名/主题回落，
并验证写回后可被 parallel_runner.load_outline 与 graph._load_outline_md 读取
（证明串行/并行两种正文生成模式都以修改后的大纲为准）。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_outline_edit.py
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
from src.orchestrator.graph import _load_outline_md  # noqa: E402
from src.orchestrator.parallel_runner import load_outline  # noqa: E402
from src.web.server import create_app  # noqa: E402

BOOK = "_outline_edit_test"

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1
    print(f"  ok - {label}")


def _seed_book() -> MdStore:
    """造一部书：已有大纲（书名/主题 + 单卷 2 章），模拟 Architect 已产出。"""
    store = MdStore(get_settings().novels_dir / BOOK, auto_git=False)
    volumes = [{
        "volume": 1,
        "title": "初章",
        "depends_on": [],
        "chapters": [
            {"chapter": 1, "title": "旧标题1", "outline": "旧大纲1", "characters": ["林墨"]},
            {"chapter": 2, "title": "旧标题2", "outline": "旧大纲2", "characters": []},
        ],
    }]
    store.write("settings/outline.md", "# 原书名",
                {"title": "原书名", "theme": "原主题", "volumes": volumes})
    return store


def _cleanup() -> None:
    shutil.rmtree(get_settings().novels_dir / BOOK, ignore_errors=True)


def _payload(volumes: list, book_title: str = "", theme: str = "") -> dict:
    return {"book_title": book_title, "theme": theme, "volumes": volumes}


def main() -> None:
    _cleanup()
    store = _seed_book()
    try:
        app = create_app(BOOK)
        client = TestClient(app)

        # 1) 正常保存：改标题/大纲/角色 → 落盘 frontmatter volumes + 正文
        edited = [{
            "volume": 1,
            "title": "初章（改）",
            "depends_on": [],
            "chapters": [
                {"chapter": 1, "title": "新标题1", "outline": "新大纲1", "characters": ["林墨", "苏晚晴"]},
                {"chapter": 2, "title": "新标题2", "outline": "新大纲2", "characters": ["林墨"]},
            ],
        }]
        r = client.put(f"/api/outline?novel={BOOK}", json=_payload(edited))
        check(r.status_code == 200 and r.json()["ok"], "正常保存返回 200 ok")
        check(r.json()["chapters"] == 2, "返回落盘章数=2")

        meta = store.read("settings/outline.md").metadata
        check(meta["volumes"][0]["title"] == "初章（改）", "卷标题改动已落盘")
        ch1 = meta["volumes"][0]["chapters"][0]
        check(ch1["title"] == "新标题1" and ch1["outline"] == "新大纲1", "章标题/大纲改动已落盘")
        check(ch1["characters"] == ["林墨", "苏晚晴"], "出场角色改动已落盘")
        body = store.read("settings/outline.md").content
        check("新标题1" in body and "苏晚晴" in body, "正文 Markdown 已同步渲染改动")

        # 2) 书名/主题未传 → 回落既有值，避免误清空
        check(meta["title"] == "原书名" and meta["theme"] == "原主题",
              "book_title/theme 未传时回落既有值")

        # 3) 显式传书名/主题 → 覆盖
        r = client.put(f"/api/outline?novel={BOOK}",
                       json=_payload(edited, book_title="新书名", theme="新主题"))
        meta = store.read("settings/outline.md").metadata
        check(r.status_code == 200 and meta["title"] == "新书名" and meta["theme"] == "新主题",
              "显式传入 book_title/theme 覆盖既有值")

        # 4) 章号跳号 → 400
        bad_gap = [{"volume": 1, "title": "v", "depends_on": [],
                    "chapters": [{"chapter": 1, "title": "a"}, {"chapter": 3, "title": "c"}]}]
        r = client.put(f"/api/outline?novel={BOOK}", json=_payload(bad_gap))
        check(r.status_code == 400, "章号跳号返回 400")

        # 5) 章号重复 → 400
        bad_dup = [{"volume": 1, "title": "v", "depends_on": [],
                    "chapters": [{"chapter": 1, "title": "a"}, {"chapter": 1, "title": "b"}]}]
        r = client.put(f"/api/outline?novel={BOOK}", json=_payload(bad_dup))
        check(r.status_code == 400, "章号重复返回 400")

        # 6) 空大纲 → 400
        r = client.put(f"/api/outline?novel={BOOK}", json=_payload([]))
        check(r.status_code == 400, "空大纲返回 400")
        r = client.put(f"/api/outline?novel={BOOK}",
                       json=_payload([{"volume": 1, "title": "v", "depends_on": [], "chapters": []}]))
        check(r.status_code == 400, "有卷无章返回 400")

        # 7) 失败请求不改动既有落盘（仍是步骤 3 的「新书名」+ 新标题）
        meta = store.read("settings/outline.md").metadata
        check(meta["title"] == "新书名"
              and meta["volumes"][0]["chapters"][0]["title"] == "新标题1",
              "400 请求未污染既有大纲")

        # 8) 跨卷多卷保存：章号连续（跨卷累计 1..N）
        multi = [
            {"volume": 1, "title": "卷一", "depends_on": [],
             "chapters": [{"chapter": 1, "title": "a", "outline": "o", "characters": []},
                          {"chapter": 2, "title": "b", "outline": "o", "characters": []}]},
            {"volume": 2, "title": "卷二", "depends_on": [1],
             "chapters": [{"chapter": 3, "title": "c", "outline": "o", "characters": []}]},
        ]
        r = client.put(f"/api/outline?novel={BOOK}", json=_payload(multi))
        check(r.status_code == 200 and r.json()["chapters"] == 3, "跨卷连续章号保存成功（3 章）")

        # 9) 写回后可被并行模式 load_outline 读取（并行/续跑以此为准）
        po = load_outline(store)
        check(po is not None and len(po["volumes"]) == 2
              and sum(len(v["chapters"]) for v in po["volumes"]) == 3,
              "parallel_runner.load_outline 能读到修改后的大纲")

        # 10) 写回后可被串行图 _load_outline_md 读取（串行 assemble_context 以此为准）
        go = _load_outline_md(store)
        check(go is not None and go["book_title"] == "新书名"
              and go["volumes"][1]["depends_on"] == [1],
              "graph._load_outline_md 能读到修改后的大纲（含卷依赖）")

        print(f"outline-edit-tests-ok | {passed} assertions passed")
    finally:
        _cleanup()


if __name__ == "__main__":
    main()
