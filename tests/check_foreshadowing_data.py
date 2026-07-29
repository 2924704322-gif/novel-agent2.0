"""一次性数据完整性核查：full-30b 伏笔表。"""
import sys
from pathlib import Path
import frontmatter

nid = sys.argv[1] if len(sys.argv) > 1 else "full-30b"
total_ch = int(sys.argv[2]) if len(sys.argv) > 2 else 30
p = Path("data/novels") / nid / "settings/foreshadowing.md"
items = frontmatter.load(str(p)).metadata.get("items", [])
total = len(items)
resolved = [i for i in items if i.get("status") == "resolved"]
anomalies = [i["id"] for i in resolved
             if (i.get("resolved_ch") or 0) < (i.get("planted_ch") or 0)]
unreachable = [i["id"] for i in items if (i.get("resolve_ch") or 0) > total_ch]
op = [i["id"] for i in items if i.get("status") != "resolved"]
rate = len(resolved) / total * 100 if total else 0
print(f"total={total} resolved={len(resolved)} rate={rate:.0f}%")
print("resolved_ch<planted_ch anomalies:", anomalies or "NONE")
print(f"resolve_ch>{total_ch} unreachable:", unreachable or "NONE")
print("open:", op or "NONE")
