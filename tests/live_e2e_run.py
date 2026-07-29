"""T1.9 端到端真实 API 联调：自动审阅驱动器（大纲 → 逐章生成，自动通过）。

非交互地驱动 LangGraph：遇到 outline_review / chapter_review 中断时自动 approve，
用真实 DeepSeek API 生成整本，供 status 指标抽检。

运行：
  conda run -n langchain1.2 --no-capture-output python tests/live_e2e_run.py \
      --novel-id live-e2e --chapters 10 --words 1500
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from langgraph.types import Command  # noqa: E402

from src.orchestrator.bootstrap import build_app  # noqa: E402


def _auto_decision(payload: dict) -> dict:
    """自动审阅：大纲与章节一律通过（联调冒烟，不做人工打回）。"""
    ptype = payload.get("type")
    if ptype == "outline_review":
        outline = payload.get("outline", {})
        vols = outline.get("volumes", [])
        nch = sum(len(v.get("chapters", [])) for v in vols)
        print(f"[auto] 大纲就绪：《{outline.get('book_title','')}》 {len(vols)}卷/{nch}章 → approve",
              flush=True)
        return {"action": "approve"}
    if ptype == "chapter_review":
        ch = payload.get("chapter")
        review = payload.get("review", {}) or {}
        overall = None
        if review:
            overall = round((review.get("consistency", 0) + review.get("plot", 0)
                             + review.get("continuity", 0) + review.get("prose", 0)) / 4, 2)
        exceeded = "（重试超限）" if payload.get("retry_exceeded") else ""
        print(f"[auto] 第{ch}章 第{payload.get('attempt',1)}稿 评分={overall}{exceeded} → approve",
              flush=True)
        return {"action": "approve"}
    raise RuntimeError(f"未知 interrupt 类型: {payload}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--novel-id", default="live-e2e")
    parser.add_argument("--chapters", type=int, default=10)
    parser.add_argument("--words", type=int, default=1500)
    parser.add_argument("--brief", default="东方玄幻，少年林风偶得残破功法，于宗门倾轧中逆袭崛起，暗藏上古封印之谜。")
    args = parser.parse_args()

    t0 = time.time()
    pipe, graph = build_app(args.novel_id, target_words=args.words)
    print("[e2e] 探活 ...", flush=True)
    pipe.registry.probe_all()
    print("[e2e] 探活通过，开始真实生成\n", flush=True)

    config = {"configurable": {"thread_id": args.novel_id}, "recursion_limit": 500}
    initial = {
        "novel_id": args.novel_id,
        "brief": args.brief,
        "total_chapters": args.chapters,
        "target_words": args.words,
    }
    # 断点续跑：若已有 checkpoint 状态且未完成，则以 None 恢复（不重启大纲）。
    snapshot = graph.get_state(config)
    if snapshot.values and not snapshot.values.get("done"):
        print(f"[e2e] 检测到断点，从第 {snapshot.values.get('current_chapter', '?')} 章恢复",
              flush=True)
        result = graph.invoke(None, config)
    else:
        result = graph.invoke(initial, config)
    while "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        decision = _auto_decision(payload)
        result = graph.invoke(Command(resume=decision), config)

    dt = time.time() - t0
    print(f"\n[e2e] 全部完成，用时 {dt:.0f}s", flush=True)
    print("live-e2e-run-ok | done", flush=True)


if __name__ == "__main__":
    main()
