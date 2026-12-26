# Ignition model evaluation

XGBoost model trained on real NASA FIRMS fire detections and real ERA5 weather for August 2020. The terrain inputs (slope, dryness, fuel type) are approximations: their files are marked `synthetic_grounded`. Population and infrastructure are left out of the model and applied afterwards, when threats are ranked.

## Cross-validated results

From `cv_results.json` (5-fold, stratified):

- **AUC-PR:** 0.782 (±0.017)
- **AUC-ROC:** 0.965 (±0.001)
- **Samples:** 31,922 (2,902 fire / 29,020 no fire)

## How to read them

- AUC-PR is not precision. "0.78 AUC-PR" does not mean 78% of alerts are right.
- `classification_report.json` and `confusion_matrix.json` are computed on the data the final model was trained on, so they overstate accuracy. Do not quote them as held-out results.
- The folds are random. Neighbouring cells and hours of the same fire can land in both training and test sets, so results on a new fire season would probably be lower.
- The model has seen all of August 2020, so the August 15-19 replay is not a test of its predictions.

## Feature importance

| Rank | Feature | Importance |
|------|---------|-----------|
| 1 | slope | 0.244 |
| 2 | low_level_rh | 0.145 |
| 3 | ndvi_dryness | 0.144 |
| 4 | fuel_type | 0.132 |
| 5 | dewpoint_depression | 0.120 |
| 6 | precip_efficiency | 0.082 |
| 7 | cape | 0.068 |
| 8 | wind_speed_kmh | 0.064 |
| 9 | cloud_base_height_m | 0.000 |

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
