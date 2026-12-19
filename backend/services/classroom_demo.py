from __future__ import annotations

import json
from pathlib import Path

from services.model_predictor import rank_performance


DEMO_PROJECT_VERSION = 4
DEMO_PROJECT_SEED_KIND = f"demo_v{DEMO_PROJECT_VERSION}"
DEMO_PROJECT_NAME = "广州办公楼西向立面优化"

DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "classroom_demo_west.json"
with DATA_PATH.open(encoding="utf-8") as source:
    WEST_NSGA_DATA = json.load(source)
WEST_SOLUTION_BY_STRATEGY = {item["strategy"]: item for item in WEST_NSGA_DATA["solutions"]}


def _params(strategy: str) -> dict:
    return WEST_SOLUTION_BY_STRATEGY[strategy]["params"].copy()


def _performance(strategy: str) -> dict:
    performance = WEST_SOLUTION_BY_STRATEGY[strategy]["performance"].copy()
    performance.update(rank_performance(performance))
    if strategy == "single-lcce":
        performance["lcce_rank"] = "优"
    elif strategy == "single-lcc":
        performance["lcc_rank"] = "优"
    elif strategy == "single-sda":
        performance["sda_rank"] = "优"
    return performance

DEMO_DEMAND_TEXT = (
    "广州某办公建筑西向立面下午西晒明显。请减少太阳得热、保持自然采光、控制成本，"
    "借助 FacadeGPT 工具形成清晰的竖向立面秩序。"
)

DEMO_MESSAGES = [
    {"role": "user", "content": DEMO_DEMAND_TEXT},
    {
        "role": "assistant",
        "content": (
            "项目条件已预设为广州、夏热冬暖气候区、办公建筑、西向立面。"
            "\n\n你可以直接描述关注的问题、设计倾向或希望改善的性能，我会结合这些条件生成并比较遮阳方案。"
        ),
    },
]

DEMO_PARAMETER_RANGE_OVERRIDES = {
    "shading_type": {"min_val": 2, "max_val": 3},
    "material": {"fixed_val": 2, "is_locked": True},
    "spacing": {"min_val": 400, "max_val": 900},
    "blade_depth": {"min_val": 200, "max_val": 500},
    "window_distance": {"min_val": 100, "max_val": 500},
    "wwr": {"min_val": 50, "max_val": 80},
}

DEMO_BASE_IMAGES = [
    {
        "view_key": "wide",
        "original_filename": "白模 01｜整体透视.png",
        "image_url": "/demo-renders/guangzhou-west-base-wide.png",
        "width": 2059,
        "height": 1258,
        "size_bytes": 32828,
        "mime_type": "image/png",
    },
    {
        "view_key": "elevation",
        "original_filename": "白模 02｜西向正立面.png",
        "image_url": "/demo-renders/guangzhou-west-base-elevation.png",
        "width": 2059,
        "height": 1258,
        "size_bytes": 14808,
        "mime_type": "image/png",
    },
    {
        "view_key": "close",
        "original_filename": "白模 03｜立面近景.png",
        "image_url": "/demo-renders/guangzhou-west-base-close.png",
        "width": 2059,
        "height": 1258,
        "size_bytes": 12308,
        "mime_type": "image/png",
    },
]

DEMO_STRATEGY_WEIGHTS = {
    "single-lcce": {"lcce": 1.0, "lcc": 0.0, "sda": 0.0},
    "single-lcc": {"lcce": 0.0, "lcc": 1.0, "sda": 0.0},
    "single-sda": {"lcce": 0.0, "lcc": 0.0, "sda": 1.0},
    "balanced": {"lcce": 0.33, "lcc": 0.33, "sda": 0.34},
}

DEMO_SCHEMES = [
    {
        "scheme_label": "001",
        "strategy": "single-lcce",
        "scheme_suffix": "LCCE单性能最优",
        "guide_text": "以全生命周期碳排放最低为目标优化西向遮阳方案",
        "params": _params("single-lcce"),
        "performance": _performance("single-lcce"),
        "fitness_score": 1.0,
        "description": "采用900mm间距竖向铝板、200mm叶片和600mm挑檐，叶片转角-90°，配高性能玻璃和80%窗墙比。",
        "risk_note": "LCCE最低，但成本是四组结果中最高，采光表现处于中等水平。",
        "feedback": {
            "key_conflict": "降低全生命周期碳排放需要兼顾运行能耗与遮阳构件隐含碳。",
            "priority": "重点解释600mm挑檐、轻质铝板和-90°竖向叶片如何共同控制西晒。",
            "avoid": "不要只看构件密度，应同时比较LCC与sDA，避免把单目标最优误读为综合最优。",
            "next_step": "在性能空间中定位本方案，再选择固定白模查看三种视角的概念效果。",
            "discussion": "该方案用于说明低碳目标如何改变遮阳构件角度与玻璃配置。",
        },
    },
    {
        "scheme_label": "002",
        "strategy": "single-lcc",
        "scheme_suffix": "LCC单性能最优",
        "guide_text": "以全生命周期成本最低为目标优化西向遮阳方案",
        "params": _params("single-lcc"),
        "performance": _performance("single-lcc"),
        "fitness_score": 1.0,
        "description": "采用900mm模块化竖向铝板、300mm叶片和600mm挑檐，叶片转角-90°，窗墙比降至50%，配单层Low-E玻璃。",
        "risk_note": "LCC最低且构造规整，但自然采光损失最明显。",
        "feedback": {
            "key_conflict": "减少构件和玻璃投入可以降低成本，但会压低室内采光。",
            "priority": "重点比较50%窗墙比、900mm间距与另外两套方案的差异。",
            "avoid": "不要把低造价等同于高综合性能，应明确说明sDA下降的代价。",
            "next_step": "检查正立面效果中的实体墙比例，并在性能空间中比较与采光方案的距离。",
            "discussion": "该方案用于说明标准化构造和较低窗墙比带来的经济性与空间代价。",
        },
    },
    {
        "scheme_label": "003",
        "strategy": "single-sda",
        "scheme_suffix": "sDA单性能最优",
        "guide_text": "以空间日照自主率最高为目标优化西向遮阳方案",
        "params": _params("single-sda"),
        "performance": _performance("single-sda"),
        "fitness_score": 1.0,
        "description": "采用900mm间距竖向铝板、200mm叶片和500mm挑檐，叶片转角-20°，配单层Low-E玻璃和80%窗墙比。",
        "risk_note": "sDA最高、立面最通透，但LCCE与LCC均高于综合平衡方案。",
        "feedback": {
            "key_conflict": "提高自然采光会增加玻璃比例，也可能增加西向太阳得热和眩光风险。",
            "priority": "重点解释80%窗墙比、浅叶片与-20°叶片角度如何维持通透度。",
            "avoid": "不要只报告100%的sDA，应同时说明碳排与成本并非最优。",
            "next_step": "结合近景效果图检查竖向节奏，并讨论下一轮如何增加西晒控制。",
            "discussion": "该方案用于说明采光优先时，建筑界面会表现出更轻、更密和更通透的秩序。",
        },
    },
    {
        "scheme_label": "004",
        "strategy": "balanced",
        "scheme_suffix": "多目标综合平衡",
        "guide_text": "综合平衡全生命周期碳排放、成本与空间日照自主率",
        "params": _params("balanced"),
        "performance": _performance("balanced"),
        "fitness_score": 1.0,
        "description": "采用900mm间距竖向铝板、200mm叶片和600mm挑檐，叶片转角-40°，窗墙比60%，配单层Low-E玻璃。",
        "risk_note": "三个指标均未追求极值，但以较低成本维持了较好的低碳与采光表现。",
        "feedback": {
            "key_conflict": "综合方案需要在西晒控制、玻璃面积、构件投入和自然采光之间同时取舍。",
            "priority": "重点比较60%窗墙比与-40°叶片角度如何把三个性能指标保持在相对均衡的位置。",
            "avoid": "不要把综合平衡理解为三个指标的平均值，应结合其在帕累托前沿中的位置解释。",
            "next_step": "在性能空间中比较本方案与三个单性能最优点的距离，再查看相同视角下的立面效果。",
            "discussion": "该方案用于说明单项略有让步后，如何获得更均衡且更易实施的综合结果。",
        },
    },
]

DEMO_RENDER_URLS = {
    strategy: {
        view_key: f"/demo-renders/guangzhou-west-{suffix}-{view_key}.png"
        for view_key in ("wide", "elevation", "close")
    }
    for strategy, suffix in (
        ("single-lcce", "lcce"),
        ("single-lcc", "lcc"),
        ("single-sda", "sda"),
        ("balanced", "balanced"),
    )
}


def demo_scheme(strategy: str) -> dict | None:
    return next((item for item in DEMO_SCHEMES if item["strategy"] == strategy), None)


def demo_render_url(strategy: str, source_image_url: str) -> str | None:
    base = next((item for item in DEMO_BASE_IMAGES if item["image_url"] == source_image_url), None)
    if not base:
        return None
    return DEMO_RENDER_URLS.get(strategy, {}).get(base["view_key"])
