"""结构化输出健壮性与断点重新生成测试。

覆盖：①extract_json 修复能力（字符串内裸引号/裸换行/尾逗号/截断补齐，
及既有路径回归）②chat_structured 破损 JSON 一次修复成功（不浪费重试）、
错误反馈重试、连续失败抛 StructuredOutputError ③异常会话重置：
resume_existing 对 error 会话先重置再续跑、健康会话仍 409 语义、
start 提示改用断点恢复、active_ids 排除 error 会话 ④/api/resume 端点级验证。
全程 Mock，不调用任何 API。

运行：
  $env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
  conda run --no-capture-output -n langchain1.2 python tests/test_structured_repair.py
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import src.web.server as srv  # noqa: E402
from src.agents.schemas import ReviewOutput  # noqa: E402
from src.llm.base import ChatMessage, ChatResult  # noqa: E402
from src.llm.structured import (  # noqa: E402
    StructuredOutputError,
    chat_structured,
    extract_json,
)

passed = 0


def check(cond, label):
    global passed
    if not cond:
        raise AssertionError(f"FAILED: {label}")
    passed += 1
    print(f"  ok - {label}")


class _SeqRegistry:
    """按序返回预置回复，记录每次调用的消息列表。"""

    def __init__(self, replies: list[str]):
        self._replies = list(replies)
        self.calls: list[list[str]] = []

    def chat_as(self, role, messages, **kwargs):
        idx = min(len(self.calls), len(self._replies) - 1)
        self.calls.append([m.content for m in messages])
        return ChatResult(content=self._replies[idx], model="mock",
                          provider_name="mock", usage={"completion_tokens": 10})


# Editor 实际场景的典型破损输出：quote 引用原文带裸引号 + 裸换行 + 尾逗号
BROKEN_REVIEW = """{
  "consistency": 8, "plot": 8, "continuity": 8, "prose": 6,
  "issues": [
    {"dimension": "prose", "severity": "minor",
     "description": "文风：他说"随便"过于口语",
     "quote": "他说"随便"
便走了",
     "suggestion": "改为冷硬短句"}
  ],
  "comment": "总体合格",
}"""

VALID_REVIEW = ('{"consistency": 9, "plot": 9, "continuity": 9, "prose": 9,'
                ' "issues": [], "comment": "合格"}')


# ---------- ① extract_json 修复能力 ----------

def test_extract_json():
    # 回归：既有三条路径不受影响
    check(extract_json('{"a": 1}') == {"a": 1}, "直接解析（回归）")
    check(extract_json('前言\n```json\n{"b": 2}\n```\n后记') == {"b": 2},
          "代码块提取（回归）")
    check(extract_json('说明 {"c": {"k": [1]}} 结束') == {"c": {"k": [1]}},
          "花括号截取（回归）")

    data = extract_json(BROKEN_REVIEW)
    check(data["prose"] == 6 and len(data["issues"]) == 1,
          "裸引号+裸换行+尾逗号综合修复")
    issue = data["issues"][0]
    check('"随便"' in issue["description"], "字符串内裸引号转义保留原文")
    check("\n" in issue["quote"], "字符串内裸换行转义为合法换行")

    check(extract_json('{"a": 1, "b": [2, 3,],}') == {"a": 1, "b": [2, 3]},
          "尾逗号清理")

    truncated = '{"consistency": 8, "plot": 8, "continuity": 8, "prose": 7, "issues": [], "comment": "被截断的总评'
    data = extract_json(truncated)
    check(data["comment"] == "被截断的总评", "截断输出补齐字符串与括号")
    check(ReviewOutput.model_validate(data).overall > 0, "截断修复结果可过 schema 校验")

    truncated_arr = '{"issues": [{"dimension": "prose", "severity": "minor", "description": "问题'
    data = extract_json(truncated_arr)
    check(data["issues"][0]["description"] == "问题", "嵌套数组截断逐层补齐")

    try:
        extract_json("完全不是 JSON 的文字")
        check(False, "无 JSON 时仍应抛错")
    except Exception:
        check(True, "无 JSON 时仍抛 JSONDecodeError")


# ---------- ② chat_structured 重试链路 ----------

def test_chat_structured():
    # 破损但可修复：首次调用即成功，不消耗重试
    reg = _SeqRegistry([BROKEN_REVIEW])
    out = chat_structured(reg, "editor", [ChatMessage("user", "审查")], ReviewOutput)
    check(out.prose == 6 and len(reg.calls) == 1, "破损 JSON 一次修复成功（无重试）")
    check("『』或「」" in reg.calls[0][-1], "schema 提示含引号规避约束")

    # 不可修复的垃圾 → 携错误反馈重试 → 第二次成功
    reg = _SeqRegistry(["这不是 JSON", VALID_REVIEW])
    out = chat_structured(reg, "editor", [ChatMessage("user", "审查")], ReviewOutput)
    check(out.overall == 9 and len(reg.calls) == 2, "垃圾输出触发错误反馈重试")
    check(any("无法解析" in m for m in reg.calls[1]), "重试消息携带解析错误反馈")

    # 连续失败 → StructuredOutputError
    reg = _SeqRegistry(["垃圾"])
    try:
        chat_structured(reg, "editor", [ChatMessage("user", "审查")], ReviewOutput)
        check(False, "连续失败应抛异常")
    except StructuredOutputError:
        check(len(reg.calls) == 3, "连续 3 次失败后抛 StructuredOutputError")


# ---------- ③ 异常会话重置（断点重新生成） ----------

def test_session_reset():
    ran: list[tuple] = []

    def _fake_run(self, brief, chapters, mode):
        ran.append((brief, chapters, mode))

    orig_run = srv.ReviewSession._run
    srv.ReviewSession._run = _fake_run
    try:
        # error 会话：resume 先重置再续跑
        s = srv.ReviewSession("_repair_test_book")
        s._started = True
        s._error = "角色[editor]结构化输出连续 3 次解析失败: ..."
        s.resume_existing(parallel=True, workers=2)
        s._worker.join(timeout=5)
        snap = s.snapshot()
        check(snap["started"] and snap["error"] is None,
              "error 会话 resume 后重置并重新启动")
        check(ran and ran[-1][2] == "resume" and snap["parallel"],
              "断点重跑以 resume 模式携带并行参数")

        # error 会话再调 start：提示改用断点恢复
        s2 = srv.ReviewSession("_repair_test_book2")
        s2._started = True
        s2._error = "模拟异常"
        try:
            s2.start("brief", 5)
            check(False, "error 会话 start 应被拒")
        except RuntimeError as exc:
            check("断点重新生成" in str(exc), "error 会话 start 提示改用断点恢复")

        # 健康运行中的会话：resume 仍拒绝（无 error 不重置）
        s3 = srv.ReviewSession("_repair_test_book3")
        s3._started = True
        try:
            s3.resume_existing()
            check(False, "运行中会话 resume 应被拒")
        except RuntimeError as exc:
            check("会话已启动" in str(exc), "健康会话 resume 仍拒绝")

        # active_ids：error 会话不算活跃（不阻塞删书）
        hub = srv.SessionHub()
        se = hub.get_or_create("_repair_err")
        se._started = True
        se._error = "模拟异常"
        sr = hub.get_or_create("_repair_run")
        sr._started = True
        ids = hub.active_ids()
        check("_repair_err" not in ids and "_repair_run" in ids,
              "active_ids 排除异常会话、保留运行中会话")
    finally:
        srv.ReviewSession._run = orig_run


# ---------- ④ /api/resume 端点级验证 ----------

def test_resume_endpoint():
    ran: list[tuple] = []

    def _fake_run(self, brief, chapters, mode):
        ran.append((brief, chapters, mode))

    orig_run = srv.ReviewSession._run
    srv.ReviewSession._run = _fake_run
    try:
        app = srv.create_app("_repair_api_book")
        client = TestClient(app)
        sess = app.state.hub.get_or_create("_repair_api_book")
        sess._started = True
        sess._error = "角色[editor]结构化输出连续 3 次解析失败: ..."

        r = client.post("/api/resume", json={"parallel": False})
        check(r.status_code == 200, "error 会话 POST /api/resume 返回 200")
        sess._worker.join(timeout=5)
        r = client.get("/api/status")
        snap = r.json()
        check(snap["started"] and snap["error"] is None,
              "status 显示会话已重启且 error 清空")

        r = client.post("/api/resume", json={})
        check(r.status_code == 409, "重启后（运行中）再 resume 409")
    finally:
        srv.ReviewSession._run = orig_run


def main() -> None:
    test_extract_json()
    test_chat_structured()
    test_session_reset()
    test_resume_endpoint()
    print(f"structured-repair-tests-ok | {passed}/{passed} passed")


if __name__ == "__main__":
    main()
