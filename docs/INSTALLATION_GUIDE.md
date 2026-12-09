# Installation & Deployment Guide — SmartLoan AI

## 1. Prerequisites

- Python `3.10+` (verified on Python `3.13.1`)
- `pip`
- Node.js `18+` and `npm` (verified on Node `v22.14.0`)
- Git

---

## 2. Local Development Setup

### Step 1: Clone the Repository

```bash
git clone https://github.com/bhargav2601-art/-Loan-Approval-Prediction-System-.git
cd -Loan-Approval-Prediction-System-
```

### Step 2: Configure Environment Variables

```bash
cp .env.example .env
```

For local development, defaults in `.env.example` work with your local PostgreSQL (`psql`) setup (`APP_ENV=development`). If you want demo users or an initial admin account created on a fresh PostgreSQL database (`smartloan_db`), set `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `SEED_DEMO_USERS=true`, `DEMO_CUSTOMER_EMAIL`, and `DEMO_CUSTOMER_PASSWORD` in `.env` before running `db_setup.py`.

### Step 3: Install Python Dependencies & Initialize Database

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python3 db_setup.py
```

### Step 4: Start the Backend Server

```bash
python3 app.py
```

Flask listens on `http://127.0.0.1:5001` (or `PORT` from environment).

### Step 5: Install & Run the Frontend

```bash
cd frontend
npm install
npm run dev
```

- Development URL: `http://localhost:5173` (Vite proxies API requests to `http://127.0.0.1:5001`).
- Production build served by Flask on `http://127.0.0.1:5001`:
  ```bash
  npm run build
  ```

---

## 3. Running Automated Tests

```bash
PYTHONPATH=. python3 -W error::ResourceWarning -W error::UserWarning -m unittest discover -s tests -v
```

---

## 4. Production Configuration Checklist

Set the following environment variables (never commit real values to Git):

```env
APP_ENV=production
FLASK_DEBUG=false
APP_SECRET=<32+ character cryptographically random string>
CORS_ALLOWED_ORIGINS=https://your-frontend-domain.example
SESSION_COOKIE_SECURE=true
SESSION_COOKIE_SAMESITE=Lax
ALLOW_DEV_OTP=false
SEED_DEMO_USERS=false
```

- Run behind a production WSGI server (e.g., `gunicorn -w 4 -b 0.0.0.0:5001 app:app`) with TLS termination at your reverse proxy.
- For initial empty-database admin creation, provide `ADMIN_EMAIL` and a `>= 12`-character `ADMIN_PASSWORD` for the first run, then unset `ADMIN_PASSWORD` if desired (existing admin hashes are never overwritten).
