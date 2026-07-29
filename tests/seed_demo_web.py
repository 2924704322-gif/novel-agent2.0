"""生成 Web 审阅界面演示数据（不调用任何 API），写入 data/novels/demo-web。

用途：在无 API Key 情况下验证 Web 审阅界面的章节渲染、审查报告、进度看板。
运行：conda run -n langchain1.2 python tests/seed_demo_web.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config.settings import get_settings
from src.memory.md_store import MdStore

NOVEL_ID = "demo-web"

CHAPTERS = [
    (1, "灵气初醒", "approved", 8.75, True,
     "青云村的清晨，薄雾未散。**林风**扛着柴刀走向后山，怀里那枚祖传玉佩忽然发烫。\n\n"
     "他停下脚步，掌心摊开——玉佩泛起幽幽青光，一缕缕温热的灵气顺着经脉游走。"
     "十六年来被视为废柴的少年，第一次感到体内有什么东西正在苏醒。\n\n"
     "「这是……修炼者的灵气？」林风瞳孔骤缩。山风掠过，卷起满地枯叶，"
     "而他知道，命运的齿轮已然转动。"),
    (2, "灵剑宗试炼", "approved", 7.5, False,
     "灵剑宗的入门考核在三日后举行。**林风**攥着玉佩，混在数百名少年之中。\n\n"
     "测灵石一块块亮起，轮到他时，石面却毫无反应。哄笑声四起。就在执事挥手要将他逐出时，"
     "玉佩再度异动，测灵石轰然炸裂，青光冲天而起。\n\n"
     "全场死寂。长老们对视一眼，眼中精光闪动：「此子……收下了。」"),
    (3, "同门切磋", "approved", 9.0, True,
     "宗门大比在即。演武场上，**林风**与内门师兄过招。\n\n"
     "对方剑势凌厉，他却凭着玉佩流转的灵气，剑法愈发灵动。三十招后，"
     "师兄的长剑被震飞，全场哗然。\n\n"
     "「你的剑意里，有一种我看不懂的东西。」师兄凝视着他，若有所思。"
     "林风握紧玉佩，那股神秘力量，似乎与这方天地的规则暗暗相连。"),
]

REVIEWS = {
    1: ("# 第 1 章审查报告（第 1 稿）\n\n**总分：8.75** → pass\n\n"
        "| 维度 | 得分 |\n|------|------|\n| 设定一致性 | 9 |\n| 大纲符合度 | 9 |\n"
        "| 衔接连贯性 | 8 |\n| 文笔质量 | 9 |\n\n**总评**：开篇钩子有力，灵气觉醒场景描写到位。\n",
        8.75),
    2: ("# 第 2 章审查报告（第 2 稿）\n\n**总分：7.5** → partial_rewrite→人审\n\n"
        "| 维度 | 得分 |\n|------|------|\n| 设定一致性 | 8 |\n| 大纲符合度 | 7 |\n"
        "| 衔接连贯性 | 7 |\n| 文笔质量 | 8 |\n\n**总评**：考核冲突略显仓促，建议补充心理描写。\n"
        "\n## 问题标注\n\n1. **[minor/plot]** 测灵石炸裂的因果交代不足\n   - 建议：补一句玉佩与测灵石共鸣的伏笔\n",
        7.5),
    3: ("# 第 3 章审查报告（第 1 稿）\n\n**总分：9.0** → pass\n\n"
        "| 维度 | 得分 |\n|------|------|\n| 设定一致性 | 9 |\n| 大纲符合度 | 9 |\n"
        "| 衔接连贯性 | 9 |\n| 文笔质量 | 9 |\n\n**总评**：切磋节奏明快，伏笔铺垫自然。\n",
        9.0),
}


def main() -> None:
    novel_dir = get_settings().novels_dir / NOVEL_ID
    store = MdStore(novel_dir, auto_git=False)

    # 大纲
    store.write(
        "settings/outline.md",
        "# 灵剑纪元\n\n> 主题：废柴少年凭祖传玉佩逆天改命\n\n"
        "## 第1卷 觉醒\n\n### 第1章 灵气初醒\n### 第2章 灵剑宗试炼\n### 第3章 同门切磋\n",
        metadata={"title": "灵剑纪元", "theme": "废柴逆袭", "volumes": [
            {"volume": 1, "title": "觉醒", "depends_on": [],
             "chapters": [{"chapter": 1, "title": "灵气初醒", "outline": "玉佩觉醒", "characters": ["林风"]}]},
            {"volume": 2, "title": "入宗", "depends_on": [1],
             "chapters": [{"chapter": 2, "title": "灵剑宗试炼", "outline": "入门考核", "characters": ["林风"]}]},
            {"volume": 3, "title": "历练", "depends_on": [1],
             "chapters": [{"chapter": 3, "title": "同门切磋", "outline": "演武场切磋", "characters": ["林风"]}]},
        ]},
    )
    # 伏笔表
    store.write(
        "settings/foreshadowing.md",
        "# 伏笔表",
        metadata={"items": [
            {"id": "f001", "desc": "祖传玉佩的真正来历", "planted_ch": 1, "resolve_ch": 10, "status": "open"},
            {"id": "f002", "desc": "测灵石共鸣异象", "planted_ch": 2, "resolve_ch": 6, "status": "open"},
            {"id": "f003", "desc": "剑意中的神秘规则", "planted_ch": 3, "resolve_ch": 3, "status": "resolved"},
        ]},
    )
    # 章节 + 审查报告
    for ch, title, status, score, first_pass, content in CHAPTERS:
        store.write(
            store.chapter_rel_path(1, ch),
            f"# 第{ch}章 {title}\n\n{content}",
            metadata={
                "chapter": ch, "volume": 1, "title": title, "status": status,
                "score": score, "first_review_passed": first_pass,
                "characters": ["林风"],
            },
        )
        report, ov = REVIEWS[ch]
        store.write(store.review_rel_path(ch), report,
                    metadata={"chapter": ch, "overall": ov})

    print(f"seed-ok | novel={NOVEL_ID} dir={novel_dir}")


if __name__ == "__main__":
    main()
