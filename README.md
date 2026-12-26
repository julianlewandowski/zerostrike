# zerostrike

## Project structure

- **engine/** — Python/FastAPI prediction engine: land risk, storm cells, collisions, threat ranking, drone routing, and the August 2020 replay.
- **frontend/** — Vite/React app with the landing page and dashboard; build output is deployed to Firebase Hosting.
- **backend/functions/** — Firebase Cloud Function (Python 3.12) used by the deployed site and the drone hardware. It runs an older copy of the engine on synthetic data.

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

Open http://localhost:5173/dashboard. The dev server forwards `/api` to the engine on port 8000. If the engine is not running, the dashboard says ENGINE OFFLINE.

Optional engine settings (environment variables):

- `ANTHROPIC_API_KEY`: lets the agent panel use Claude. Without it the panel plays scripted replies and labels them as scripted.
- `ZEROSTRIKE_ML_MODE=1`: scores ignition with the trained XGBoost model instead of the hand-written formula.

Run the engine tests with `.venv/bin/python -m pytest` from `engine/`.

### Regenerating the weather data

The ERA5 downloads and the 310 MB training table are not in the repository. They are only needed to retrain the model, and need a free [Copernicus CDS](https://cds.climate.copernicus.eu/) account:

```bash
cd engine
.venv/bin/pip install -r requirements-data.txt
.venv/bin/python data/era5/download_era5.py
.venv/bin/python data/era5/process_era5.py
.venv/bin/python model/train.py
```

## Firebase deployment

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

### Local development

- Frontend: `cd frontend && npm run dev`
- Functions emulator: from project root, `firebase emulators:start --only functions`
