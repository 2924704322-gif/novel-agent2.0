"""临时冒烟测试：模块导入与 JSON 提取。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.llm import ChatMessage, ModelRegistry  # noqa: F401
from src.llm.structured import extract_json

assert extract_json('{"a": 1}') == {"a": 1}
assert extract_json('前缀 ```json\n{"a": 1}\n``` 后缀') == {"a": 1}
assert extract_json('说明文字 {"b": [1, 2]} 结尾') == {"b": [1, 2]}
print("llm-layer-ok")
