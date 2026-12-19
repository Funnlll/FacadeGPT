from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the static FacadeGPT reference performance space.")
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(r"K:\FileK\AAAAASCD\zn-facade-ml\Python\nsga3_history.npz"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "frontend" / "public" / "data" / "pareto-space.json",
    )
    parser.add_argument("--sample-size", type=int, default=1500)
    return parser.parse_args()


def display_points(values: np.ndarray) -> list[list[float]]:
    # Research objective order is LCCE, negative sDA, LCC. The UI uses
    # LCCE, LCC, positive sDA so every tooltip is immediately readable.
    return [
        [round(float(row[0]), 2), round(float(row[2]), 2), round(float(-row[1]), 2)]
        for row in values
    ]


def main() -> None:
    args = parse_args()
    source = np.load(args.source)
    all_points = source["all_F"]
    pareto_points = source["pareto_F"]
    if len(all_points) > args.sample_size:
        rng = np.random.default_rng(311)
        indices = np.sort(rng.choice(len(all_points), size=args.sample_size, replace=False))
        all_points = all_points[indices]

    payload = {
        "kind": "generic_reference",
        "description": "通用遮阳设计性能空间示意，不代表当前项目的严格优化结果。",
        "axes": [
            {"key": "lcce", "label": "LCCE", "unit": "kgCO2/m2", "better": "lower"},
            {"key": "lcc", "label": "LCC", "unit": "yuan/m2", "better": "lower"},
            {"key": "sda", "label": "sDA", "unit": "%", "better": "higher"},
        ],
        "all": display_points(all_points),
        "pareto": display_points(pareto_points),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Saved {len(payload['all'])} reference points and {len(payload['pareto'])} Pareto points to {args.output}")


if __name__ == "__main__":
    main()
