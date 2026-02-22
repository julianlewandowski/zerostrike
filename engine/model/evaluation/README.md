Model trained on real FIRMS fire locations with synthetic ERA5 atmospheric features. Metrics reflect synthetic training conditions and will change when retrained on real ERA5 data. Population/infrastructure features excluded from ignition model — applied in post-prediction consequence weighting only.

## Current Metrics (synthetic ERA5)

- **AUC-PR:** 0.756 (±0.013)
- **AUC-ROC:** 0.960 (±0.003)
- **Samples:** 31,922 (2,902 positive / 29,020 negative)

## Feature Importance

| Rank | Feature | Importance |
|------|---------|-----------|
| 1 | slope | 0.298 |
| 2 | fuel_type | 0.206 |
| 3 | ndvi_dryness | 0.200 |
| 4 | cape | 0.067 |
| 5 | cloud_base_height_m | 0.054 |
| 6 | low_level_rh | 0.050 |
| 7 | precip_efficiency | 0.043 |
| 8 | dewpoint_depression | 0.043 |
| 9 | wind_speed_kmh | 0.040 |

## Interpretation

Terrain features (slope, fuel_type, ndvi_dryness) dominate because FIRMS fire locations
correlate spatially with fire-prone terrain, and these are the features with real geographic
signal. Atmospheric features (cape, dewpoint_depression, etc.) show lower importance because
they are currently synthetic — they model realistic value ranges but lack the precise
spatiotemporal correlation with actual ignition events that real ERA5 data would provide.

When retrained on real ERA5 data, atmospheric features should rise in importance as the model
learns the actual dry lightning signature (high CAPE, low RH, wide dewpoint depression) that
preceded the 2020 ignitions.

## Pipeline Separation

```
ML model (ignition probability)  ←  physical features only
        ↓
Consequence weighting            ←  population proximity, infrastructure density
        ↓
Priority ranking                 ←  severity / sqrt(time_to_collision)
        ↓
Drone routing                    ←  optimal depot-to-threat assignment
```
