"""
ML-based ignition scoring — replaces heuristic fuel + atmospheric layers.

Pipeline separation:
    1. ML model predicts ignition probability per grid cell (this module)
       Features: cape, dewpoint_depression, cloud_base_height_m, low_level_rh,
                 wind_speed_kmh, precip_efficiency, ndvi_dryness, slope, fuel_type
    2. Consequence layer weights priority (population proximity, infrastructure)
       Applied in collision.py AFTER ignition scoring
    3. Routing dispatches based on final priority scores

Population/infrastructure are NOT ignition predictors — they determine
response urgency, not fire likelihood.
"""
from typing import List

import numpy as np
import pandas as pd

from model.predict import predict_risk, MODEL_PATH

# Physical ignition features only — must match model/train.py
IGNITION_FEATURES = [
    "cape",
    "dewpoint_depression",
    "cloud_base_height_m",
    "low_level_rh",
    "wind_speed_kmh",
    "precip_efficiency",
    "ndvi_dryness",
    "slope",
    "fuel_type",
]


def score_grid_ml(
    rows: int,
    cols: int,
    cape: List[List[float]],
    dewpoint_depression: List[List[float]],
    cloud_base_height_km: List[List[float]],
    low_level_rh: List[List[float]],
    wind_speed_kmh: List[List[float]],
    precip_efficiency: List[List[float]],
    ndvi_dryness: List[List[float]],
    slope: List[List[float]],
    fuel_type: List[List[float]],
    model_path: str = MODEL_PATH,
) -> List[List[float]]:
    """
    Score ignition probability for each grid cell using the trained XGBoost model.

    Accepts raw provider data grids and assembles the 9 physical features per cell.
    Returns a 2D grid of probabilities [0, 1].
    Consequence weighting is applied downstream in collision.py.

    Note: cloud_base_height is received in km from providers but the model
    expects meters — conversion is handled here.
    """
    records = []
    for r in range(rows):
        for c in range(cols):
            records.append({
                "cape": cape[r][c],
                "dewpoint_depression": dewpoint_depression[r][c],
                "cloud_base_height_m": cloud_base_height_km[r][c] * 1000.0,
                "low_level_rh": low_level_rh[r][c],
                "wind_speed_kmh": wind_speed_kmh[r][c],
                "precip_efficiency": precip_efficiency[r][c],
                "ndvi_dryness": ndvi_dryness[r][c],
                "slope": slope[r][c],
                "fuel_type": fuel_type[r][c],
            })

    df = pd.DataFrame(records)
    probs = predict_risk(df, model_path)

    # Reshape 1D probabilities back to 2D grid
    result = []
    idx = 0
    for r in range(rows):
        row = []
        for c in range(cols):
            row.append(float(probs[idx]))
            idx += 1
        result.append(row)
    return result
