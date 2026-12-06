"""立创 PCB 层号统一定义、校验与格式化（全仓铜层层号一律用正整数 int）。

立创 EDA Pro PCB 层 ID 约定：
- 1：顶层（TopLayer）
- 2：底层（BottomLayer）
- 11：板框层（BoardOutLineLayer，非铜层）
- 12：多层/通孔（MultiLayer）
- 15–46：内层铜皮（InnerLayer）
"""

from __future__ import annotations

from typing import Any

TOP_COPPER_LAYER: int = 1
BOTTOM_COPPER_LAYER: int = 2
BOARD_OUTLINE_LAYER: int = 11
MULTI_COPPER_LAYER: int = 12
INNER_COPPER_LAYERS: frozenset[int] = frozenset(range(15, 47))
SURFACE_COPPER_LAYERS: frozenset[int] = frozenset(
    {TOP_COPPER_LAYER, BOTTOM_COPPER_LAYER, MULTI_COPPER_LAYER}
)
COPPER_LAYERS: frozenset[int] = frozenset(
    {TOP_COPPER_LAYER, BOTTOM_COPPER_LAYER, *INNER_COPPER_LAYERS}
)
ALL_COPPER_LAYERS: frozenset[int] = SURFACE_COPPER_LAYERS | INNER_COPPER_LAYERS


def is_layer_id(value: Any) -> bool:
    """校验立创 PCB 层号：必须为严格 int（排除 bool）且为正整数。"""
    return type(value) is int and value > 0


def format_layer(value: Any) -> str:
    """将合法立创 PCB 层号格式化为中文层描述（如「层 1」）；非法值抛 ValueError。"""
    if not is_layer_id(value):
        raise ValueError(f"非法 PCB 层号：{value!r}（必须为正整数 int）")
    return f"层 {value}"
