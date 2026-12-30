# Plant Disease Detector

A mobile-first web app that lets users capture or upload a plant leaf photo and receive top-three disease class estimates from a PyTorch (`MobileNetV3-Small`) image classifier running on a FastAPI backend.

> **Important:** Predictions are statistical estimates limited to classes present in the model's training dataset. They are **not** a definitive plant pathology diagnosis or treatment recommendation.

---

## Key Features & Architecture

- **Frontend (`frontend/`)**: React + TypeScript + Vite responsive, mobile-first PWA (`manifest.webmanifest`, service worker caching static assets only — never `/api/*`).
  - Uses the **Firebase Web SDK** (`signInWithCustomToken` with `browserSessionPersistence`) — no `localStorage` tokens, no secret keys in frontend code.
  - Clean landing page with **Scan a plant** action and live service-readiness status.
  - 6-digit email OTP signup/sign-in with required **Terms and Conditions** & **Privacy Notice** acceptance on signup, resend cooldown, expiry countdown, and clear error states.
  - Minimal scan screen with live camera preview (`getUserMedia`), capture/retake, camera switch, drag-and-drop & file upload fallback (always available if camera is denied or unsupported), and accessible top-3 prediction display.
  - Clearly labeled **draft** Terms and Conditions (`/terms`) and Privacy Notice (`/privacy`) pages.
- **Backend (`backend/`)**: Python FastAPI with SQLAlchemy 2.0 + Alembic migrations.
  - **Custom 6-digit Email OTP via Resend**: generates a CSPRNG code, stores ONLY an HMAC-SHA256 digest (`email_otp_challenges`) with expiry, max attempt cap, and atomic single-use SQL UPDATE (`consumed_at IS NULL`). Plaintext OTPs are never logged or saved.
  - **Firebase Admin SDK**: creates/looks up verified Firebase users, mints custom tokens after OTP verification, verifies `Authorization: Bearer <id_token>` with `check_revoked=True` on every protected route (never trusts browser-supplied user IDs), and revokes refresh tokens on logout.
  - Records accepted legal document versions and server UTC timestamps in `legal_acceptances`.
  - Validates uploads strictly in memory (MIME allowlist, magic bytes, byte cap, pixel/dimension limits, full decode, no animated PNGs, EXIF stripping). **Uploaded plant photos are never saved to disk by default.**
  - Sliding-window rate limits for OTP requests, OTP verification attempts, and image inference using HMAC-SHA256-hashed keys.
- **ML Pipeline (`ml/`)**: Reproducible PyTorch `MobileNetV3-Small` transfer-learning workflow.
  - Never downloads datasets automatically and never invents metrics or simulated predictions.
  - Saves `state_dict` weights only (`weights_only=True` on load) plus separate `model_meta.json`.
- **Database**: SQLite (`data/app.db`) for local development, PostgreSQL-ready via `DATABASE_URL` and Alembic.

```
.
├── .env.example          # Placeholder environment variables only
├── docker-compose.yml    # Backend, frontend, and optional Postgres profile
├── data/
│   ├── raw/              # Place labeled <class_name>/*.jpg|jpeg|png here
│   └── processed/        # Generated CSV manifests, class_map.json, splits.json
├── models/
│   └── current/          # Generated model.pt + model_meta.json + evaluation.json
├── ml/                   # Data prep, model, train, evaluate, predict scripts
├── backend/              # FastAPI API, Alembic migrations, and pytest suite
└── frontend/             # React + TypeScript + Vite PWA and Vitest suite
```

---

## 1. Local Environment Setup

Copy the placeholder config and customize it:

```bash
cp .env.example .env
```

Generate two random secrets (one for `RATE_LIMIT_SECRET`, one for `OTP_SECRET`):

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

### Python Backend (macOS / Linux)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements-dev.txt
```

Run database migrations (optional locally since dev startup creates tables, required for PostgreSQL):

```bash
cd backend
alembic upgrade head
```

Start the API server:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### React Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` requests to `http://127.0.0.1:8000`.

---

## 2. Configure Firebase Auth + Resend (Email OTP)

Authentication does **not** include any production bypass or fixed OTP. Until Firebase and Resend are configured, the backend returns HTTP `503 auth_not_configured`.

1. **Firebase Console** (https://console.firebase.google.com):
   - Create a project and enable **Build → Authentication → Get started**.
   - Register a **Web app** (`</>`) under **Project settings → General → Your apps** and copy `apiKey`, `authDomain`, `projectId`, `appId` into `FIREBASE_WEB_*` in `.env`.
   - Under **Project settings → Service accounts → Firebase Admin SDK (Python)**, generate a private key JSON, store it **outside Git** (e.g. `~/.config/plant-disease-detector/firebase-service-account.json`), and set `FIREBASE_SERVICE_ACCOUNT_PATH` in `.env`.
2. **Resend** (https://resend.com):
   - Create an API key with **Sending access** only and set `RESEND_API_KEY` in `.env`.
   - For testing, keep `RESEND_FROM_EMAIL=Plant Disease Detector <onboarding@resend.dev>` (delivers only to your Resend account email). For real users, verify your custom domain and update `RESEND_FROM_EMAIL`.
3. Restart the backend after updating `.env`.

---

## 3. Dataset Layout & ML Workflow

No dataset is downloaded automatically. Place labeled JPEG or PNG images under `data/raw/<class_name>/`:

```text
data/raw/
  Tomato___Healthy/
    img_001.jpg
    img_002.png
  Tomato___Early_blight/
    img_003.jpg
    img_004.jpeg
```

```bash
source .venv/bin/activate
python ml/prepare_data.py --raw-dir data/raw --output-dir data/processed --seed 42
python ml/train.py --data-dir data/processed --model-dir models/current --epochs 12 --batch-size 32 --seed 42
python ml/evaluate.py --data-dir data/processed --model-dir models/current --split test
python ml/predict.py path/to/leaf.jpg --model-dir models/current --top-k 3
```

Restart the backend after training completes so it loads `models/current/model.pt` and `models/current/model_meta.json`.

---

## 4. Moving from SQLite to PostgreSQL

1. Install the PostgreSQL driver:
   ```bash
   pip install "psycopg[binary]>=3.2.0,<4.0.0"
   ```
2. Set `DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/plant_detector` in `.env`.
3. Run `cd backend && alembic upgrade head`.
4. Restart the backend.

---

## 5. Docker Compose (Optional)

```bash
cp .env.example .env
docker compose up --build
```

- Frontend (with nginx security headers + `/api` proxy): `http://127.0.0.1:8080`
- Backend API: `http://127.0.0.1:8000`
- With PostgreSQL: `docker compose --profile postgres up --build`

---

## 6. Running Tests & Security Checks

```bash
source .venv/bin/activate
pytest backend/tests -v
ruff check backend/app backend/tests ml
bandit -r backend/app ml -c backend/pyproject.toml
pip-audit -r backend/requirements.txt

cd frontend
npm test
npm run lint
npm run typecheck
npm run build
npm audit
```

---

## 7. Known Limitations

- **No dataset or trained model is bundled.** Prediction stays disabled until you supply labeled images and train a model.
- **No Firebase or Resend credentials are bundled.** Auth stays disabled until `.env` is filled in locally.
- **Resend sandbox sender limit.** `onboarding@resend.dev` can only send to your own Resend account email until you verify a custom sending domain.
- **In-memory rate limiting.** Suitable for single-instance deployment; use Redis for multiple API replicas.
- **Draft legal documents.** Terms and Privacy pages contain placeholders and require legal review before public launch.
- **Camera requirement on mobile.** Live `getUserMedia` requires `https://` (or `localhost`); photo upload works everywhere.
