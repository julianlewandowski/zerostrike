"""
Dry Lightning Classifier — classifies whether a storm cell produces
dry thunderstorms (lightning without significant rain).

Dry thunderstorms are the primary ignition source for wildfire complexes.
The August 2020 California Lightning Complex was caused by exactly this
phenomenon: high CAPE drove convection, but high cloud bases and low
humidity meant precipitation evaporated before reaching the ground.

The classifier uses the well-documented dry thunderstorm signature:
- CAPE > 500 J/kg (convective instability)
- Cloud base height > 2000m AGL (high LCL)
- Dewpoint depression > 10°C (dry mid-levels)
- Low-level RH < 30% (dry surface)
- Precipitation efficiency < 0.2 (most precip evaporates)

Each criterion contributes to the dry_lightning_probability based on
how strongly the threshold is exceeded.
"""
import math
from dataclasses import dataclass
from typing import Optional


@dataclass
class DryLightningResult:
    """Result of dry lightning classification for a storm cell."""
    dry_lightning_probability: float  # 0-1 score
    criteria_met: int                 # Number of criteria met (0-5)
    is_dry: bool                     # True if probability > 0.5
    cape_score: float                # Individual criterion score
    cloud_base_score: float
    dewpoint_dep_score: float
    low_rh_score: float
    precip_eff_score: float


# Threshold and scaling parameters for each criterion
_CRITERIA = {
    "cape": {
        "threshold": 500.0,
        "scale": 1500.0,   # CAPE of 2000 J/kg scores ~1.0
        "weight": 0.25,
    },
    "cloud_base_height_m": {
        "threshold": 2000.0,
        "scale": 2000.0,   # CBH of 4000m scores ~1.0
        "weight": 0.20,
    },
    "dewpoint_depression": {
        "threshold": 10.0,
        "scale": 15.0,     # DPD of 25°C scores ~1.0
        "weight": 0.20,
    },
    "low_level_rh": {
        "threshold": 30.0,
        "scale": 25.0,     # RH of 5% scores ~1.0 (inverted)
        "weight": 0.20,
        "inverted": True,
    },
    "precip_efficiency": {
        "threshold": 0.2,
        "scale": 0.18,     # PE of 0.02 scores ~1.0 (inverted)
        "weight": 0.15,
        "inverted": True,
    },
}


def _criterion_score(value: float, threshold: float, scale: float,
                     inverted: bool = False) -> float:
    """
    Score a single criterion based on how far it exceeds the threshold.

    For normal criteria (CAPE, CBH, DPD): higher values = more dry lightning risk.
    For inverted criteria (RH, precip_eff): lower values = more dry lightning risk.

    Returns a score in [0, 1] where:
    - 0 = threshold not met
    - 0.5 = threshold just met
    - 1.0 = strongly exceeds threshold
    """
    if inverted:
        if value >= threshold:
            return 0.0
        excess = threshold - value
    else:
        if value <= threshold:
            return 0.0
        excess = value - threshold

    # Sigmoid-like scaling: starts at 0.5 at threshold, approaches 1.0
    score = 0.5 + 0.5 * (1.0 - math.exp(-excess / scale))
    return min(score, 1.0)


def classify_dry_lightning(
    cape: float,
    dewpoint_depression: float,
    cloud_base_height_m: float,
    low_level_rh: float,
    precip_efficiency: float,
) -> DryLightningResult:
    """
    Classify whether atmospheric conditions indicate dry lightning.

    Args:
        cape: Convective Available Potential Energy (J/kg)
        dewpoint_depression: Temperature minus dewpoint (°C)
        cloud_base_height_m: Cloud base height above ground level (meters)
        low_level_rh: Low-level relative humidity (%)
        precip_efficiency: Precipitation efficiency (0-1)

    Returns:
        DryLightningResult with probability score and individual criterion scores.
    """
    cape_score = _criterion_score(cape, 500.0, 1500.0)
    cbh_score = _criterion_score(cloud_base_height_m, 2000.0, 2000.0)
    dpd_score = _criterion_score(dewpoint_depression, 10.0, 15.0)
    rh_score = _criterion_score(low_level_rh, 30.0, 25.0, inverted=True)
    pe_score = _criterion_score(precip_efficiency, 0.2, 0.18, inverted=True)

    # Count criteria met (binary threshold check)
    criteria_met = sum([
        cape > 500.0,
        cloud_base_height_m > 2000.0,
        dewpoint_depression > 10.0,
        low_level_rh < 30.0,
        precip_efficiency < 0.2,
    ])

    # Weighted combination of criterion scores
    scores = [
        (cape_score, _CRITERIA["cape"]["weight"]),
        (cbh_score, _CRITERIA["cloud_base_height_m"]["weight"]),
        (dpd_score, _CRITERIA["dewpoint_depression"]["weight"]),
        (rh_score, _CRITERIA["low_level_rh"]["weight"]),
        (pe_score, _CRITERIA["precip_efficiency"]["weight"]),
    ]

    probability = sum(s * w for s, w in scores) / sum(w for _, w in scores)

    # Boost probability if many criteria are met simultaneously
    # (compound effect: all 5 criteria met is more dangerous than
    #  any single criterion being extreme)
    if criteria_met >= 4:
        probability = min(1.0, probability * 1.15)
    elif criteria_met >= 3:
        probability = min(1.0, probability * 1.05)

    return DryLightningResult(
        dry_lightning_probability=round(probability, 4),
        criteria_met=criteria_met,
        is_dry=probability > 0.5,
        cape_score=round(cape_score, 4),
        cloud_base_score=round(cbh_score, 4),
        dewpoint_dep_score=round(dpd_score, 4),
        low_rh_score=round(rh_score, 4),
        precip_eff_score=round(pe_score, 4),
    )


def classify_storm_cell_with_era5(
    cell_lat: float,
    cell_lon: float,
    timestamp,
    era5_df=None,
) -> Optional[DryLightningResult]:
    """
    Classify a storm cell using the nearest ERA5 grid point data.

    Args:
        cell_lat: Storm cell center latitude
        cell_lon: Storm cell center longitude
        timestamp: Timestamp to query
        era5_df: Pre-loaded ERA5 dataframe (optional, will load if None)

    Returns:
        DryLightningResult or None if no ERA5 data available.
    """
    import pandas as pd

    if era5_df is None:
        from pathlib import Path
        era5_path = Path(__file__).resolve().parent.parent.parent / "data" / "era5" / "processed" / "era5_features_aug2020.parquet"
        if not era5_path.exists():
            return None
        era5_df = pd.read_parquet(era5_path)
        era5_df["timestamp"] = pd.to_datetime(era5_df["timestamp"])

    ts = pd.Timestamp(timestamp)

    # Find nearest time
    time_mask = era5_df["timestamp"] == ts
    if time_mask.sum() == 0:
        # Find closest available timestamp
        unique_times = era5_df["timestamp"].unique()
        diffs = abs(unique_times - ts)
        closest_time = unique_times[diffs.argmin()]
        time_mask = era5_df["timestamp"] == closest_time

    subset = era5_df[time_mask]
    if subset.empty:
        return None

    # Find nearest grid point
    dist_sq = (subset["lat"] - cell_lat) ** 2 + (subset["lon"] - cell_lon) ** 2
    nearest = subset.loc[dist_sq.idxmin()]

    return classify_dry_lightning(
        cape=float(nearest["cape"]),
        dewpoint_depression=float(nearest["dewpoint_depression"]),
        cloud_base_height_m=float(nearest["cloud_base_height_m"]),
        low_level_rh=float(nearest["low_level_rh"]),
        precip_efficiency=float(nearest["precip_efficiency"]),
    )
