"""Web 跨卷审查展示 + 并行模式冒烟测试（C3）。

不触发真实生成/探活：只在 novels_dir 下临时造一部含跨卷审查报告的小说，
用 FastAPI TestClient 校验只读接口渲染与并行标识；结束后清理临时目录。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_web_crossvol.py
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
from src.web.server import create_app  # noqa: E402

NOVEL_ID = "_xvol_smoke_test"

passed = 0


def check(cond: bool, label: str) -> None:
    global passed
    assert cond, f"断言失败: {label}"
    passed += 1


def _seed(novel_dir):
    store = MdStore(novel_dir, auto_git=False)
    store.write(
        MdStore.chapter_rel_path(1, 1),
        "# 第1章 起\n\n正文。",
        {"chapter": 1, "title": "起", "volume": 1, "status": "approved",
         "first_review_passed": True, "score": 8.0},
    )
    # 一致的跨卷报告（波次 2）
    store.write(
        "reviews/cross-vol-wave-02.review.md",
        "# 跨卷一致性合并审查（波次 2：卷 2、3）\n\n**结论：一致 ✓**\n\n**总评**：设定统一。\n",
        {"wave": 2, "volumes": [2, 3], "consistent": True, "issue_count": 0},
    )
    # 存在冲突的跨卷报告（波次 3）
    store.write(
        "reviews/cross-vol-wave-03.review.md",
        "# 跨卷一致性合并审查（波次 3：卷 4、5）\n\n**结论：存在 major 冲突 ✗**\n\n"
        "## 冲突标注\n\n1. **[major/卷4,5]** 时间线矛盾\n   - 建议：统一纪年\n",
        {"wave": 3, "volumes": [4, 5], "consistent": False, "issue_count": 1},
    )


def main():
    novel_dir = get_settings().novels_dir / NOVEL_ID
    if novel_dir.exists():
        shutil.rmtree(novel_dir)
    _seed(novel_dir)
    try:
        app = create_app(NOVEL_ID)
        client = TestClient(app)

        # 1) 跨卷审查报告接口
        r = client.get("/api/cross-volume")
        check(r.status_code == 200, "cross-volume 接口 200")
        reports = r.json()["reports"]
        check(len(reports) == 2, "返回 2 份跨卷报告")
        check([x["wave"] for x in reports] == [2, 3], "按波次升序")
        ok_report = reports[0]
        bad_report = reports[1]
        check(ok_report["consistent"] is True, "波次2 一致")
        check(ok_report["volumes"] == [2, 3], "波次2 卷号")
        check(bad_report["consistent"] is False, "波次3 存在冲突")
        check(bad_report["issue_count"] == 1, "波次3 问题数=1")
        check("<" in bad_report["html"] and "时间线矛盾" in bad_report["html"],
              "报告正文渲染为 HTML")

        # 2) status 默认非并行
        s = client.get("/api/status").json()
        check(s["parallel"] is False, "默认非并行模式")
        check("last_wave" in s, "status 暴露 last_wave 字段")

        # 3) 章节接口正常（未受影响）
        chs = client.get("/api/chapters").json()["chapters"]
        check(len(chs) == 1 and chs[0]["chapter"] == 1, "章节列表正常")

        print(f"web-crossvol-tests-ok | {passed} assertions passed")
    finally:
        shutil.rmtree(novel_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
