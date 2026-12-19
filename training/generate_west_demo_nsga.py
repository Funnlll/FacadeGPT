from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from pymoo.algorithms.moo.nsga3 import NSGA3
from pymoo.core.problem import Problem
from pymoo.core.repair import Repair
from pymoo.optimize import minimize
from pymoo.operators.crossover.sbx import SBX
from pymoo.operators.mutation.pm import PM
from pymoo.operators.sampling.lhs import LHS
from pymoo.util.nds.non_dominated_sorting import NonDominatedSorting
from pymoo.util.ref_dirs import get_reference_directions


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from services.model_predictor import predict_performance_many  # noqa: E402


VARIABLE_NAMES = (
    "horizontal_depth",
    "shading_type",
    "material",
    "spacing",
    "h_rotation",
    "v_rotation",
    "blade_depth",
    "window_distance",
    "wwr",
    "glass_type",
)

# The notebook works in decimetres, ten-degree steps, and ten-percent WWR.
# Fixed bounds keep the classroom exercise on a vertical aluminium facade.
LOWER = np.array([1, 2, 2, 4, 0, -9, 2, 1, 5, 1], dtype=float)
UPPER = np.array([6, 2, 2, 9, 0, 9, 5, 5, 8, 4], dtype=float)


class ClassroomGridRepair(Repair):
    def _do(self, problem, x, **kwargs):
        return repair_array(x)


def repair_array(x: np.ndarray) -> np.ndarray:
    repaired = np.rint(np.asarray(x, dtype=float))
    return np.clip(repaired, LOWER, UPPER)


def rows_to_params(rows: np.ndarray) -> list[dict]:
    params_list = []
    for row in np.asarray(rows):
        values = np.rint(row).astype(int)
        params_list.append(
            {
                "horizontal_depth": int(values[0] * 100),
                "shading_type": int(values[1]),
                "material": int(values[2]),
                "spacing": int(values[3] * 100),
                "h_rotation": int(values[4] * 10),
                "v_rotation": int(values[5] * 10),
                "blade_depth": int(values[6] * 100),
                "window_distance": int(values[7] * 100),
                "wwr": int(values[8] * 10),
                "glass_type": int(values[9]),
            }
        )
    return params_list


class WestFacadeProblem(Problem):
    def __init__(self):
        super().__init__(n_var=10, n_obj=3, xl=LOWER, xu=UPPER)

    def _evaluate(self, x, out, *args, **kwargs):
        repaired = repair_array(x)
        performances = predict_performance_many(rows_to_params(repaired), "西")
        # Keep the notebook objective order: LCCE, -sDA, LCC.
        out["F"] = np.asarray(
            [[item["lcce"], -item["sda"], item["lcc"]] for item in performances],
            dtype=float,
        )


def unique_rows(x: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    mapping: dict[tuple[int, ...], tuple[np.ndarray, np.ndarray]] = {}
    for row, objective in zip(x, f):
        key = tuple(np.rint(row).astype(int).tolist())
        mapping[key] = (np.asarray(key, dtype=float), objective)
    x_unique = np.vstack([item[0] for item in mapping.values()])
    f_unique = np.vstack([item[1] for item in mapping.values()])
    return x_unique, f_unique


def find_tied_best(f: np.ndarray, primary: int, tie_breakers: tuple[int, ...]) -> int:
    order = np.lexsort(tuple(f[:, index] for index in reversed((primary, *tie_breakers))))
    return int(order[0])


def choose_solutions(x: np.ndarray, f: np.ndarray) -> list[dict]:
    normalized = (f - f.min(axis=0)) / np.maximum(f.max(axis=0) - f.min(axis=0), 1e-9)
    balance_order = np.argsort(np.linalg.norm(normalized, axis=1))
    chosen = {
        "single-lcce": find_tied_best(f, 0, (2, 1)),
        "single-lcc": find_tied_best(f, 2, (0, 1)),
        "single-sda": find_tied_best(f, 1, (0, 2)),
    }
    used = set(chosen.values())
    chosen["balanced"] = next(int(index) for index in balance_order if int(index) not in used)

    results = []
    for strategy in ("single-lcce", "single-lcc", "single-sda", "balanced"):
        index = chosen[strategy]
        params = rows_to_params(x[index : index + 1])[0]
        performance = predict_performance_many([params], "西")[0]
        results.append({"strategy": strategy, "params": params, "performance": performance})
    return results


def downsample_points(f: np.ndarray, pareto_f: np.ndarray, maximum: int, seed: int) -> np.ndarray:
    points = np.column_stack((f[:, 0], f[:, 2], -f[:, 1]))
    pareto_points = np.column_stack((pareto_f[:, 0], pareto_f[:, 2], -pareto_f[:, 1]))
    if len(points) <= maximum:
        return points
    rng = np.random.default_rng(seed)
    target = max(0, maximum - len(pareto_points))
    sample = points[rng.choice(len(points), size=min(target, len(points)), replace=False)]
    combined = np.vstack((sample, pareto_points))
    return np.unique(np.round(combined, 2), axis=0)


def model_digest() -> str:
    digest = hashlib.sha256()
    for name in ("energy_west.json", "sda_west.json"):
        digest.update((BACKEND / "models" / name).read_bytes())
    return digest.hexdigest()


@dataclass(frozen=True)
class Settings:
    population: int = 200
    generations: int = 100
    partitions: int = 15
    seed: int = 1
    browser_points: int = 2200


def run(settings: Settings) -> dict:
    repair = ClassroomGridRepair()
    algorithm = NSGA3(
        ref_dirs=get_reference_directions("das-dennis", 3, n_partitions=settings.partitions),
        pop_size=settings.population,
        sampling=LHS(),
        crossover=SBX(prob=0.8),
        mutation=PM(prob=0.1),
        repair=repair,
        eliminate_duplicates=True,
    )
    result = minimize(
        WestFacadeProblem(),
        algorithm,
        termination=("n_gen", settings.generations),
        seed=settings.seed,
        save_history=True,
        verbose=True,
    )

    history_x = np.vstack([entry.pop.get("X") for entry in result.history])
    history_x = repair_array(history_x)
    history_f = np.asarray(
        [
            [item["lcce"], -item["sda"], item["lcc"]]
            for item in predict_performance_many(rows_to_params(history_x), "西")
        ],
        dtype=float,
    )
    unique_x, unique_f = unique_rows(history_x, history_f)
    pareto_indices = NonDominatedSorting().do(unique_f, only_non_dominated_front=True)
    pareto_x = unique_x[pareto_indices]
    pareto_f = unique_f[pareto_indices]

    all_points = downsample_points(unique_f, pareto_f, settings.browser_points, settings.seed)
    pareto_points = np.column_stack((pareto_f[:, 0], pareto_f[:, 2], -pareto_f[:, 1]))
    pareto_order = np.lexsort((pareto_points[:, 2], pareto_points[:, 1], pareto_points[:, 0]))
    pareto_points = pareto_points[pareto_order]

    return {
        "kind": "nsga3-west-classroom",
        "description": "广州办公建筑西向竖向铝遮阳的 NSGA-III 性能空间",
        "orientation": "西",
        "axes": ["LCCE", "LCC", "sDA"],
        "source": {
            "algorithm": "NSGA-III",
            "notebook": "s-moo-xgb-lcc更正.ipynb",
            "population": settings.population,
            "generations": settings.generations,
            "reference_partitions": settings.partitions,
            "seed": settings.seed,
            "objective_order": ["LCCE", "-sDA", "LCC"],
            "evaluations": int(sum(len(entry.pop) for entry in result.history)),
            "unique_designs": int(len(unique_x)),
            "pareto_solutions": int(len(pareto_x)),
            "model_sha256": model_digest(),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "design_scope": "广州西向、竖向遮阳、铝材、网站离散参数档位",
        },
        "all": np.round(all_points, 2).tolist(),
        "pareto": np.round(pareto_points, 2).tolist(),
        "solutions": choose_solutions(pareto_x, pareto_f),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the west-facing classroom NSGA-III dataset.")
    parser.add_argument("--population", type=int, default=200)
    parser.add_argument("--generations", type=int, default=100)
    parser.add_argument("--partitions", type=int, default=15)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--browser-points", type=int, default=2200)
    args = parser.parse_args()
    data = run(Settings(args.population, args.generations, args.partitions, args.seed, args.browser_points))
    targets = (
        BACKEND / "data" / "classroom_demo_west.json",
        ROOT / "frontend" / "public" / "data" / "pareto-space-west.json",
    )
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload + "\n", encoding="utf-8")
        print(f"wrote {target}")
    print(json.dumps(data["source"], ensure_ascii=False, indent=2))
    print(json.dumps(data["solutions"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
