# ZeroStrike

Dry lightning, meaning lightning with little or no rain, starts some of California's worst wildfires. ZeroStrike works out where a dry thunderstorm is about to cross ground that is ready to burn, ranks those places by urgency, and plans which drone could get there first. The idea is to act (for example by cloud seeding) before the strike, not after the fire.

It replays the August 2020 California lightning siege, using recorded weather and satellite fire detections.

![Dashboard on August 16, 2020: a storm over Northern California and the threats it raises](docs/dashboard.jpg)

Built at HackEurope 2026 by [Julian Lewandowski](https://github.com/julianlewandowski), [Emmanuel Karibiye](https://github.com/dlegend4000), [Eniola Olumeyan](https://github.com/PowerUserE) and [Aditya Joshi](https://github.com/firesmasher231). [Demo video](https://www.youtube.com/watch?v=CCgxti4Cq6c) · [Devpost](https://devpost.com/software/zerostrike)

## How it works

1. **Score the ground.** An XGBoost model estimates how likely each 0.05° cell (about 5 km) is to ignite, from weather and terrain. Nearby people and infrastructure raise the score.
2. **Track the storms.** Storm cells are moved forward six hours along their path, each with a dry-lightning probability.
3. **Find the collisions.** Dangerous ground that a storm will reach becomes a threat, ranked by severity and time left.
4. **Plan the response.** Five drones at real California airfields are matched to the most urgent threats in range.
5. **Explain it.** An agent panel summarises the situation, using Claude if you add an API key.

## What is real and what is simulated

| Part | Source |
|---|---|
| Weather, August 15-19, 2020 | Real: ERA5 reanalysis |
| Fire detections | Real: NASA FIRMS (VIIRS satellite). One fire is detected many times |
| Storm cells | Derived from ERA5 storm energy (CAPE), not from recorded lightning strikes |
| Slope, vegetation dryness, fuel type | Approximated, not survey data |
| Population and infrastructure | Approximated |
| Drones | Simulated: straight lines at 120 km/h, 200 km range |
| Any other date | Weather and storms fall back to synthetic values |

**The replay is a demonstration, not proof of prediction.** The model was trained on the same month it replays. In cross-validation it scores 0.78 AUC-PR and 0.96 AUC-ROC; [the evaluation notes](engine/model/evaluation/README.md) explain why results on a new season would probably be lower.

## Run it locally

You need Python 3.12 and Node.js 20+. Start the engine first, from the repository root:

```bash
cd engine
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --port 8000
```

Then the frontend, in a second terminal:

```bash
cd frontend
cp .env.example .env   # add a Mapbox token for the map; Firebase (analytics) is optional
npm ci
npm run dev
```

Open http://localhost:5173/dashboard and press **Replay**. If the engine is not running, the dashboard says ENGINE OFFLINE.

Optional engine settings (environment variables):

- `ANTHROPIC_API_KEY`: lets the agent panel use Claude. Without it the panel shows a plain summary of the engine's output.
- `ZEROSTRIKE_ML_MODE=0`: scores ignition with a hand-written formula instead of the trained model.

### Tests

```bash
cd engine
.venv/bin/python -m pytest
```

They check the results as well as the format: for example, that scoring uses the recorded weather, that every threat lies in a storm's path, and that the replay's fire count matches the satellite data. The frontend has no automated tests.

## Project structure

- **engine/**: Python/FastAPI engine (scoring, storms, threats, drone routes, replay, agent)
- **frontend/**: Vite/React landing page and dashboard
- **backend/functions/**: Firebase Cloud Function used by the deployed site and the drone hardware
- **[DROP_INTEGRATION.md](DROP_INTEGRATION.md)**: how the drone and payload hardware connect

## Regenerating the data

The files the engine needs are in the repository. The ERA5 downloads and the 310 MB training table are not. You only need them to retrain the model, along with a free [Copernicus CDS](https://cds.climate.copernicus.eu/) account:

```bash
cd engine
.venv/bin/pip install -r requirements-data.txt
.venv/bin/python data/era5/download_era5.py
.venv/bin/python data/era5/process_era5.py
.venv/bin/python data/era5/extract_replay.py   # the five-day slice the engine reads
.venv/bin/python model/train.py
```

## Firebase deployment

The Cloud Function in `backend/functions` runs an older copy of the engine whose responses do not match the current dashboard. Until it is updated, a deployed dashboard will not show threats; run the engine locally instead.

### Prerequisites

- Node.js 20+
- [Firebase CLI](https://firebase.google.com/docs/cli): `npm install -g firebase-tools`
- A [Firebase project](https://console.firebase.google.com/)

### One-time setup

1. Log in: `firebase login`
2. Set your project: replace `your-firebase-project-id` in `.firebaserc` with your Firebase project ID, or run:
   ```bash
   firebase use your-firebase-project-id
   ```

### Deploy

1. Install and build frontend:
   ```bash
   cd frontend && npm install && npm run build && cd ..
   ```
2. Install backend dependencies:
   ```bash
   cd backend/functions && python3.12 -m venv venv && venv/bin/pip install -r requirements.txt && cd ../..
   ```
3. Deploy Hosting + Functions:
   ```bash
   firebase deploy
   ```
   Or deploy only hosting or only functions:
   ```bash
   firebase deploy --only hosting
   firebase deploy --only functions
   ```
