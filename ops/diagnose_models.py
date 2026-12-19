from __future__ import annotations

import sys
from pathlib import Path


root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))

import numpy as np  # noqa: E402
import xgboost  # noqa: E402
from services import model_predictor  # noqa: E402


params = {
    "horizontal_depth": 300,
    "shading_type": 2,
    "material": 2,
    "spacing": 500,
    "h_rotation": 0,
    "v_rotation": -30,
    "blade_depth": 200,
    "window_distance": 200,
    "wwr": 50,
    "glass_type": 2,
}

design = model_predictor._to_model_params(params)
features = np.asarray([model_predictor._build_feature_row(design)], dtype=float)
print(f"XGBOOST_VERSION={xgboost.__version__}")
for orientation in ("南", "西", "东", "北"):
    energy_model, sda_model = model_predictor._load_models(orientation)
    energy = float(energy_model.predict(features)[0])
    sda = float(sda_model.predict(features)[0])
    performance = model_predictor.predict_performance(params, orientation)
    print(
        f"{orientation}: energy={energy:.6f} sda={sda:.6f} "
        f"lcce={performance['lcce']:.2f} lcc={performance['lcc']:.2f}"
    )
