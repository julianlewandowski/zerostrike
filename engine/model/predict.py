"""
Load trained XGBoost model and predict fire ignition probabilities.

Usage:
    from model.predict import predict_risk
    probs = predict_risk(features_df)
"""
import numpy as np
import pandas as pd
from pathlib import Path
from xgboost import XGBClassifier

MODEL_PATH = str(Path(__file__).resolve().parent / "zerostrike_xgb.json")

# Physical ignition features ONLY.
# Population/infrastructure are consequence-layer signals applied
# after ignition prediction, during priority ranking in collision.py.
FEATURE_COLUMNS = [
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

_model_cache = {}


def _load_model(model_path: str) -> XGBClassifier:
    """Load and cache the model."""
    if model_path not in _model_cache:
        model = XGBClassifier()
        model.load_model(model_path)
        _model_cache[model_path] = model
    return _model_cache[model_path]


def predict_risk(
    features_df: pd.DataFrame,
    model_path: str = MODEL_PATH,
) -> np.ndarray:
    """
    Predict fire ignition probability for each row.

    Args:
        features_df: DataFrame with columns matching FEATURE_COLUMNS
        model_path: Path to saved XGBoost model

    Returns:
        1D array of probabilities [0, 1] for each row
    """
    if not Path(model_path).exists():
        raise FileNotFoundError(
            f"Model not found at {model_path}.\n"
            f"  Run: python model/train.py"
        )

    model = _load_model(model_path)

    # Ensure correct column order
    X = features_df[FEATURE_COLUMNS].to_numpy()
    probs = model.predict_proba(X)[:, 1]
    return probs
