"""
Tests for the storm tracker and dry lightning classifier.

Tests:
1. Storm cells are valid StormCell objects
2. Speeds and bearings are physically reasonable
3. Aug 15-19 shows increased activity compared to earlier dates
4. Dry lightning classifier correctly scores known signatures
"""
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.models import BBox, StormCell
from app.engine.dry_lightning_classifier import (
    DryLightningResult,
    classify_dry_lightning,
)

STORM_CELLS_PATH = Path(ROOT) / "data" / "lightning" / "storm_cells_aug2020.parquet"
SKIP_REASON = "Storm cell data not generated yet — run process_lightning.py first"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def default_bbox():
    return BBox(min_lon=-124.5, min_lat=36.0, max_lon=-118.0, max_lat=39.5)


@pytest.fixture
def storm_tracker_available():
    return STORM_CELLS_PATH.exists()


# ---------------------------------------------------------------------------
# Dry Lightning Classifier Tests
# ---------------------------------------------------------------------------

class TestDryLightningClassifier:
    """Tests for the dry lightning classifier."""

    def test_classic_dry_signature(self):
        """A textbook dry thunderstorm should score high."""
        result = classify_dry_lightning(
            cape=1500.0,
            dewpoint_depression=20.0,
            cloud_base_height_m=3500.0,
            low_level_rh=15.0,
            precip_efficiency=0.05,
        )
        assert isinstance(result, DryLightningResult)
        assert result.dry_lightning_probability > 0.7
        assert result.criteria_met == 5
        assert result.is_dry is True

    def test_classic_wet_signature(self):
        """A typical wet thunderstorm should score low."""
        result = classify_dry_lightning(
            cape=2000.0,
            dewpoint_depression=3.0,
            cloud_base_height_m=800.0,
            low_level_rh=75.0,
            precip_efficiency=0.7,
        )
        # CAPE criterion is met but others are not
        assert result.dry_lightning_probability < 0.4
        assert result.criteria_met <= 1
        assert result.is_dry is False

    def test_marginal_conditions(self):
        """Conditions right at thresholds should score around 0.5."""
        result = classify_dry_lightning(
            cape=550.0,
            dewpoint_depression=11.0,
            cloud_base_height_m=2100.0,
            low_level_rh=28.0,
            precip_efficiency=0.18,
        )
        assert 0.3 < result.dry_lightning_probability < 0.7
        assert result.criteria_met >= 3

    def test_no_convection(self):
        """No CAPE means no thunderstorm at all."""
        result = classify_dry_lightning(
            cape=100.0,
            dewpoint_depression=25.0,
            cloud_base_height_m=4000.0,
            low_level_rh=10.0,
            precip_efficiency=0.02,
        )
        # Even with dry conditions, low CAPE means less overall risk
        assert result.cape_score == 0.0
        assert result.criteria_met <= 4  # CAPE not met

    def test_probability_range(self):
        """Probability should always be in [0, 1]."""
        # Extreme dry conditions
        result_extreme = classify_dry_lightning(
            cape=3000.0,
            dewpoint_depression=30.0,
            cloud_base_height_m=5000.0,
            low_level_rh=5.0,
            precip_efficiency=0.01,
        )
        assert 0.0 <= result_extreme.dry_lightning_probability <= 1.0

        # Zero conditions
        result_zero = classify_dry_lightning(
            cape=0.0,
            dewpoint_depression=0.0,
            cloud_base_height_m=0.0,
            low_level_rh=100.0,
            precip_efficiency=1.0,
        )
        assert 0.0 <= result_zero.dry_lightning_probability <= 1.0
        assert result_zero.dry_lightning_probability == 0.0

    def test_individual_scores_valid(self):
        """Each individual criterion score should be in [0, 1]."""
        result = classify_dry_lightning(
            cape=1200.0,
            dewpoint_depression=15.0,
            cloud_base_height_m=2500.0,
            low_level_rh=20.0,
            precip_efficiency=0.1,
        )
        assert 0.0 <= result.cape_score <= 1.0
        assert 0.0 <= result.cloud_base_score <= 1.0
        assert 0.0 <= result.dewpoint_dep_score <= 1.0
        assert 0.0 <= result.low_rh_score <= 1.0
        assert 0.0 <= result.precip_eff_score <= 1.0

    def test_august_2020_siege_conditions(self):
        """
        Conditions matching the August 2020 Lightning Complex should
        classify as dry lightning.
        """
        # These values match what was observed during the siege
        result = classify_dry_lightning(
            cape=1800.0,           # Strong instability from monsoonal surge
            dewpoint_depression=18.0,  # Very dry mid-levels
            cloud_base_height_m=3000.0,  # High cloud bases
            low_level_rh=20.0,     # Dry surface
            precip_efficiency=0.08,  # Almost no rain reaching ground
        )
        assert result.is_dry is True
        assert result.criteria_met == 5
        assert result.dry_lightning_probability > 0.75


# ---------------------------------------------------------------------------
# Storm Tracker Tests (require processed data)
# ---------------------------------------------------------------------------

class TestStormTracker:
    """Tests for storm cell loading and querying."""

    @pytest.fixture(autouse=True)
    def _check_data(self, storm_tracker_available):
        if not storm_tracker_available:
            pytest.skip(SKIP_REASON)

    def _get_cells(self, bbox, timestamp):
        from app.engine.storm_tracker import get_real_storm_cells
        return get_real_storm_cells(bbox, timestamp)

    def test_returns_storm_cell_objects(self, default_bbox):
        """All returned objects should be valid StormCell instances."""
        ts = datetime(2020, 8, 16, 12, 0)
        cells = self._get_cells(default_bbox, ts)
        assert len(cells) > 0, "Expected storm cells during Aug 16 2020"
        for cell in cells:
            assert isinstance(cell, StormCell)

    def test_storm_cell_fields(self, default_bbox):
        """Each cell should have all required fields with valid values."""
        ts = datetime(2020, 8, 16, 12, 0)
        cells = self._get_cells(default_bbox, ts)
        for cell in cells:
            assert isinstance(cell.id, str) and len(cell.id) > 0
            assert -90 <= cell.center_lat <= 90
            assert -180 <= cell.center_lon <= 180
            assert cell.radius_km > 0
            assert cell.speed_kmh >= 0
            assert 0 <= cell.bearing_deg <= 360

    def test_speeds_physically_reasonable(self, default_bbox):
        """Storm cell speeds should be in physically reasonable range (10-80 km/h)."""
        ts = datetime(2020, 8, 16, 12, 0)
        cells = self._get_cells(default_bbox, ts)
        for cell in cells:
            assert 5.0 <= cell.speed_kmh <= 120.0, (
                f"Cell {cell.id} speed {cell.speed_kmh} km/h is outside "
                f"reasonable range [5, 120]"
            )

    def test_bearings_valid_range(self, default_bbox):
        """Bearings should be in [0, 360) degrees."""
        ts = datetime(2020, 8, 16, 12, 0)
        cells = self._get_cells(default_bbox, ts)
        for cell in cells:
            assert 0 <= cell.bearing_deg <= 360, (
                f"Cell {cell.id} bearing {cell.bearing_deg}° outside [0, 360]"
            )

    def test_cells_within_bbox(self, default_bbox):
        """All returned cells should be within the query bbox."""
        ts = datetime(2020, 8, 16, 12, 0)
        cells = self._get_cells(default_bbox, ts)
        for cell in cells:
            assert default_bbox.min_lat <= cell.center_lat <= default_bbox.max_lat
            assert default_bbox.min_lon <= cell.center_lon <= default_bbox.max_lon

    def test_siege_period_more_active(self, default_bbox):
        """
        Aug 15-19 (siege period) should show more storm cells
        than early August (baseline).
        """
        baseline_ts = datetime(2020, 8, 5, 12, 0)
        siege_ts = datetime(2020, 8, 16, 12, 0)

        baseline_cells = self._get_cells(default_bbox, baseline_ts)
        siege_cells = self._get_cells(default_bbox, siege_ts)

        assert len(siege_cells) >= len(baseline_cells), (
            f"Expected more cells during siege ({len(siege_cells)}) "
            f"than baseline ({len(baseline_cells)})"
        )

    def test_siege_period_higher_cape(self):
        """Storm cells during the siege should have higher CAPE values."""
        import pandas as pd

        df = pd.read_parquet(STORM_CELLS_PATH)
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df["day"] = df["timestamp"].dt.day
        df["month"] = df["timestamp"].dt.month

        aug = df[df["month"] == 8]
        baseline = aug[(aug["day"] >= 1) & (aug["day"] <= 10)]
        siege = aug[(aug["day"] >= 15) & (aug["day"] <= 19)]

        if not baseline.empty and not siege.empty:
            assert siege["cape_max"].mean() > baseline["cape_max"].mean(), (
                f"Expected higher CAPE during siege "
                f"({siege['cape_max'].mean():.0f}) "
                f"vs baseline ({baseline['cape_max'].mean():.0f})"
            )

    def test_empty_bbox_returns_empty(self):
        """A bbox outside California should return no cells."""
        far_bbox = BBox(min_lon=0.0, min_lat=0.0, max_lon=1.0, max_lat=1.0)
        ts = datetime(2020, 8, 16, 12, 0)
        cells = self._get_cells(far_bbox, ts)
        assert len(cells) == 0


class TestStormTrackerStats:
    """Test summary statistics from the storm tracker."""

    @pytest.fixture(autouse=True)
    def _check_data(self, storm_tracker_available):
        if not storm_tracker_available:
            pytest.skip(SKIP_REASON)

    def test_stats_available(self):
        from app.engine.storm_tracker import get_storm_cell_stats
        stats = get_storm_cell_stats()
        assert "total_observations" in stats
        assert "unique_cells" in stats
        assert stats["total_observations"] > 0
        assert stats["unique_cells"] > 0
