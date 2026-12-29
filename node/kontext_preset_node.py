"""
提示词内容提取预设节点 - V3 版本
"""

from typing import Dict

from comfy_api.latest import io
from .base.base_node import BaseNode


class KontextPresetNode(BaseNode, io.ComfyNode):
    """
    提示词内容提取预设节点（V3）
    允许用户选择一个 KonText（上下文），读取其配置并格式化输出预设的系统提示词。
    """

    @classmethod
    def _load_config(cls) -> Dict[str, str]:
        """兼容旧版系统提示词内的 kontexts，以及独立的 kontext_presets。"""
        from ..config_manager import config_manager

        prompts = config_manager.get_system_prompts() or {}
        options = {}
        for entry in prompts.get('kontexts') or []:
            if isinstance(entry, dict) and entry.get('name'):
                options[entry['name']] = entry.get('prompt') or ''

        config = config_manager.load_kontext_presets() or {}
        presets = config.get('kontext_presets') or {}
        for key, entry in presets.items():
            if not isinstance(entry, dict) or not entry.get('content'):
                continue
            parts = (config.get('kontext_prefix'), entry['content'], config.get('kontext_suffix'))
            options.setdefault(entry.get('name') or key, '\n\n'.join(part for part in parts if part))

        # 旧版只读到占位选项时，已保存的工作流仍须能通过 Combo 校验。
        options.setdefault('默认提取预设', next(iter(options.values()), ''))
        return options

    @classmethod
    def define_schema(cls):
        kontext_options = list(cls._load_config())
            
        return io.Schema(
            node_id="KontextPresetNode",
            display_name="✨KonText Extractor",
            category="✨Prompt Assistant",
            description="Extract and format prompt templates from a selected KonText",
            inputs=[
                io.Combo.Input(
                    "kontext",
                    options=kontext_options,
                    default=kontext_options[0] if kontext_options else None,
                    tooltip="选择一个 KonText 预设，输出预设内容及其公共前后缀；旧版预设仍按原文输出",
                ),
            ],
            outputs=[
                io.String.Output(
                    "system_prompt",
                    tooltip="所选 KonText 预设的系统提示词，供下游节点使用"
                ),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, kontext=None):
        config = cls._load_config()
        return hash((kontext, config.get(kontext) if kontext is not None else tuple(config.items())))

    @classmethod
    def execute(cls, kontext):
        return io.NodeOutput(cls._load_config().get(kontext, ''))
