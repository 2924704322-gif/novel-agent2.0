"""运行时装配：配置 → Registry/Store/Memory/Agents → 编译图。"""

from __future__ import annotations

from src.agents.architect import Architect
from src.agents.editor import Editor
from src.agents.summarizer import Summarizer
from src.agents.writer import Writer
from src.config.app_config import get_app_config
from src.config.settings import get_settings, load_models_config
from src.llm.registry import ModelRegistry
from src.memory.embedder import build_embedder
from src.memory.md_store import MdStore
from src.memory.memory_manager import MemoryManager
from src.memory.vector_factory import build_vector_index
from src.orchestrator.graph import Pipeline, build_graph
from src.skills import image_gen  # noqa: F401  内置 Skill 导入即注册（@register）
from src.skills.base import SkillContext
from src.skills.memory_bus import MemoryBus
from src.skills.registry import SkillRegistry
from src.utils.logger import get_logger, setup_logging

logger = get_logger(__name__)


def build_pipeline(novel_id: str, target_words: int = 3000) -> Pipeline:
    """按 novel_id 装配全套运行时依赖。"""
    settings = get_settings()
    setup_logging(settings.log_level, settings.runtime_dir / "logs" / f"{novel_id}.log")

    config = load_models_config()
    registry = ModelRegistry(config)

    store = MdStore(settings.novels_dir / novel_id)
    embedder = build_embedder(config.embedding)
    app_config = get_app_config()
    index = build_vector_index(app_config.vector_store, novel_id, embedder)
    memory = MemoryManager(store, index)

    # Skill 扩展装配（T3.3）：总线 + 已启用 Skill 实例（订阅事件自动挂接）
    bus = MemoryBus()
    skills = SkillRegistry(
        SkillContext(novel_id=novel_id, store=store, memory=memory, registry=registry),
        bus=bus,
    ).build_enabled(app_config.skills)

    return Pipeline(
        registry=registry,
        store=store,
        memory=memory,
        architect=Architect(registry, store),
        writer=Writer(registry, target_words=target_words),
        editor=Editor(registry, store),
        summarizer=Summarizer(registry),
        bus=bus,
        skills=skills,
        gen_config=app_config.generation,
    )


def build_app(novel_id: str, target_words: int = 3000):
    """返回 (pipeline, compiled_graph)。"""
    settings = get_settings()
    pipe = build_pipeline(novel_id, target_words)
    graph = build_graph(pipe, settings.checkpoint_db)
    return pipe, graph
