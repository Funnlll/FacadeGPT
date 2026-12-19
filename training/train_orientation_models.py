from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split


FEATURE_KEYS = [
    "hor_depth",
    "type",
    "mat",
    "int",
    "hori_rot",
    "ver_rot",
    "depth",
    "distance",
    "wwr",
    "win",
]

MODEL_FEATURES = [
    "hor_depth",
    "int",
    "depth",
    "distance",
    "wwr",
    "hori_rot_eff",
    "ver_rot_eff",
    "glazing_u_value",
    "thermal_load_index",
    "wwr_ver_rot",
    "wwr_int",
    "shade_balance",
    "type_1",
    "type_2",
    "type_3",
    "mat_1",
    "mat_2",
    "mat_3",
    "win_1",
    "win_2",
    "win_3",
    "win_4",
]

ENERGY_PARAMS = {
    "colsample_bytree": 0.8,
    "learning_rate": 0.06,
    "max_depth": 3,
    "n_estimators": 900,
    "reg_alpha": 1.0,
    "reg_lambda": 5.0,
    "subsample": 0.6,
    "random_state": 311,
    "min_child_weight": 3,
    "gamma": 0.2,
}

SDA_PARAMS = {
    "colsample_bytree": 0.9,
    "learning_rate": 0.03,
    "max_depth": 6,
    "n_estimators": 1100,
    "reg_alpha": 1.0,
    "reg_lambda": 5.0,
    "subsample": 0.7,
    "random_state": 311,
    "gamma": 0.2,
    "min_child_weight": 2,
}

ORIENTATION_LABELS = {
    "south": "南",
    "east": "东",
    "north": "北",
    "west": "西",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train FacadeGPT energy and sDA models for four orientations.")
    parser.add_argument(
        "--source-root",
        type=Path,
        default=Path(r"K:\FileK\AAAAASCD\zn-facade-ml"),
        help="Root of the research dataset repository.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "backend" / "models",
        help="Directory for model artifacts and model_manifest.json.",
    )
    return parser.parse_args()


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(path)
    return pd.read_csv(path)


def _normalized_target(frame: pd.DataFrame, candidates: tuple[str, ...], name: str) -> pd.Series:
    for candidate in candidates:
        if candidate in frame.columns:
            target = pd.to_numeric(frame[candidate], errors="coerce")
            if target.notna().any():
                return target.rename(name)
    raise ValueError(f"Could not find a usable {name} target in columns: {list(frame.columns)}")


def _joined_orientation_data(source_root: Path, orientation: str) -> pd.DataFrame:
    python_dir = source_root / "Python"
    if orientation == "south":
        frame = _read_csv(python_dir / "parameter.csv").copy()
        frame["sda"] = _normalized_target(frame, ("sDGP", "sDA", "UDI"), "sda")
        frame["energy"] = _normalized_target(frame, ("Energy",), "energy")
        return frame[FEATURE_KEYS + ["energy", "sda"]].dropna().reset_index(drop=True)

    energy_paths = {
        "east": source_root / "Python-udi" / "east.csv",
        "north": source_root / "Python-udi" / "north.csv",
        "west": source_root / "Python-udi" / "west.csv",
    }
    sda_paths = {
        "east": python_dir / "east-sda.csv",
        "north": python_dir / "north-sda.csv",
        "west": python_dir / "west-sda.csv",
    }
    energy_frame = _read_csv(energy_paths[orientation]).copy()
    sda_frame = _read_csv(sda_paths[orientation]).copy()
    energy_frame["energy"] = _normalized_target(energy_frame, ("Energy",), "energy")
    sda_frame["sda"] = _normalized_target(sda_frame, ("sDGP", "sDA", "UDI"), "sda")

    if energy_frame.duplicated(FEATURE_KEYS).any() or sda_frame.duplicated(FEATURE_KEYS).any():
        raise ValueError(f"{orientation} contains duplicate design parameter rows")

    merged = energy_frame[FEATURE_KEYS + ["energy"]].merge(
        sda_frame[FEATURE_KEYS + ["sda"]],
        on=FEATURE_KEYS,
        how="inner",
        validate="one_to_one",
    )
    if len(merged) < 1000:
        raise ValueError(f"{orientation} retained only {len(merged)} matched rows")
    return merged.dropna().reset_index(drop=True)


def build_features(frame: pd.DataFrame) -> pd.DataFrame:
    data = frame.copy()
    data["hori_rot_eff"] = data["hori_rot"] * data["type"].isin([1, 3]).astype(int)
    data["ver_rot_eff"] = data["ver_rot"] * data["type"].isin([2, 3]).astype(int)
    data = data.drop(columns=["hori_rot", "ver_rot"])

    data["glazing_u_value"] = data["win"].map({1: 3.54, 2: 1.84, 3: 2.59, 4: 1.71})
    data["thermal_load_index"] = (data["wwr"] / 100) * data["glazing_u_value"]
    data["wwr_ver_rot"] = data["wwr"] * data["ver_rot_eff"]
    data["wwr_int"] = data["wwr"] * data["int"]
    data["shade_balance"] = data["hor_depth"] / data["wwr"]

    model_data = data.drop(columns=["energy", "sda"], errors="ignore")
    encoded = pd.get_dummies(model_data, columns=["type", "mat", "win"])
    for feature in MODEL_FEATURES:
        if feature not in encoded.columns:
            encoded[feature] = 0.0
    return encoded.reindex(columns=MODEL_FEATURES).astype(float)


def _metrics(actual: pd.Series, predicted: np.ndarray) -> dict[str, float]:
    return {
        "r2": round(float(r2_score(actual, predicted)), 6),
        "rmse": round(float(np.sqrt(mean_squared_error(actual, predicted))), 6),
        "mae": round(float(mean_absolute_error(actual, predicted)), 6),
    }


def _train_one(frame: pd.DataFrame, target: str, params: dict) -> tuple[xgb.XGBRegressor, dict[str, float]]:
    features = build_features(frame)
    values = frame[target]
    x_train, x_test, y_train, y_test = train_test_split(
        features,
        values,
        test_size=0.2,
        random_state=42,
    )
    validation_model = xgb.XGBRegressor(**params)
    validation_model.fit(x_train, y_train)
    metrics = _metrics(y_test, validation_model.predict(x_test))

    final_model = xgb.XGBRegressor(**params)
    final_model.fit(features, values)
    return final_model, metrics


def main() -> None:
    args = parse_args()
    source_root = args.source_root.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "xgboost_version": xgb.__version__,
        "feature_names": MODEL_FEATURES,
        "orientations": {},
    }

    for orientation, label in ORIENTATION_LABELS.items():
        frame = _joined_orientation_data(source_root, orientation)
        energy_model, energy_metrics = _train_one(frame, "energy", ENERGY_PARAMS)
        sda_model, sda_metrics = _train_one(frame, "sda", SDA_PARAMS)

        energy_name = f"energy_{orientation}.json"
        sda_name = f"sda_{orientation}.json"
        energy_model.save_model(output_dir / energy_name)
        sda_model.save_model(output_dir / sda_name)

        manifest["orientations"][label] = {
            "slug": orientation,
            "rows": len(frame),
            "energy_model": energy_name,
            "sda_model": sda_name,
            "energy": energy_metrics,
            "sda": sda_metrics,
            "energy_range": [round(float(frame["energy"].min()), 6), round(float(frame["energy"].max()), 6)],
            "sda_range": [round(float(frame["sda"].min()), 6), round(float(frame["sda"].max()), 6)],
        }
        print(f"{label}: rows={len(frame)}, energy={energy_metrics}, sDA={sda_metrics}")

    (output_dir / "model_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Saved model artifacts to {output_dir}")


if __name__ == "__main__":
    main()
