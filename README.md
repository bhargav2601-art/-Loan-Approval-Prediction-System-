# SmartLoan AI — Loan Approval Prediction System

An explainable FinTech loan risk assessment and underwriting platform combining a trained **Random Forest** classifier with deterministic financial ratio analysis, cross-field consistency checks, and configurable banking underwriting policies.

- **Repository:** https://github.com/bhargav2601-art/-Loan-Approval-Prediction-System-
- **Author:** Bhargav K (`bhargav2601-art`)
- **Status:** Functional & regression-tested (`23/23` automated tests passing) for controlled demonstration; see [SECURITY.md](docs/SECURITY.md) for remaining production-deployment prerequisites.

---

## Problem Statement

Conventional loan-screening demos often rely solely on a black-box ML classifier, which can approve applicants whose monthly EMI or existing debt obligations are unaffordable, reject realistic long-tenure loans on naive monthly multiples, or fail to distinguish **verification/manual-review cases** from **outright rejections**.

SmartLoan AI solves this by layering:
1. **Strict Input & Type Validation** (`NaN`/`Inf` rejection, explicit tenure contract, employment-profile validation).
2. **Feature Engineering & Random Forest Scoring** (17-feature Scikit-learn `Pipeline` with `StandardScaler` + `OneHotEncoder`).
3. **Deterministic Financial Engine** (EMI, DTI, EMI-to-income, disposable income, and annualized loan-to-income).
4. **Consistency & Underwriting Engine** separating outcomes into **Approved**, **Manual Approval**, and **Rejected** with traceable reasons and recommendations.

---

## Key Features

- **Three-Outcome Underwriting Decisions:** `Approved`, `Manual Approval` (borderline `45%–55%` probability or consistency/verification triggers), and `Rejected` (hard affordability/policy failures or low combined probability).
- **Annualized Loan-to-Income Assessment:** Evaluates `loan_amount / annual_income` as a risk-scoring factor while using monthly EMI, existing obligations, disposable income, and DTI as primary affordability guardrails.
- **Employment-Aware Underwriting:** Tailored validation and consistency rules for `salaried`, `business`, `student`, and `unemployed` (including rental-income aggregation via `calculate_eligible_monthly_income`).
- **Live What-If Simulator & Smart Suggestions:** Real-time scenario simulation (`/api/simulate`) and parameter improvement recommendations (`/api/suggestions`).
- **Explainable Credit-Memo UI:** React interface with SVG risk score gauge, financial ratio bars, score breakdown, triggered rules, positive/risk factors, and a contextual loan assistant chatbot (`/api/chat`).
- **Admin Portfolio & Model Insights Console:** Portfolio KPIs, approval distribution, high-risk & duplicate-email flagging (`/api/admin/stats`), and validation metrics/confusion matrix (`/api/model-insights`).
- **Role-Based Authentication:** Werkzeug-hashed email/password login, registration, and OTP authentication (`/api/send_otp`, `/api/verify_otp` with `dev_otp` disabled in production).

---

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.13, Flask 3.1.0, Werkzeug |
| Frontend | React 18.3, Vite 6.0, Chart.js 4.4, Lucide Icons |
| Machine Learning | Scikit-learn 1.8.0 (`RandomForestClassifier`, `Pipeline`, `ColumnTransformer`), Pandas 2.3.0, NumPy 2.4.4 |
| Database | PostgreSQL (`psycopg` + `psycopg_pool` via `psql`) |
| Testing | Python `unittest` (`tests/test_underwriting_audit.py`) |

---

## System Architecture

```mermaid
flowchart TD
    U[Applicant / Bank Officer] --> FE[React Frontend - frontend/src/main.jsx]
    FE -->|REST JSON + Session Cookie| API[Flask API - app.py]
    API --> VAL[Input & Tenure Validation]
    VAL --> FEAT[Feature Engineering - risk_engine.py]
    FEAT --> PRE[Pre-Model Affordability Guardrails]
    PRE -->|Hard Fail| REJ[Rejected Response]
    PRE -->|Pass| RF[Random Forest Pipeline - model_latest.pkl]
    RF --> BLEND[Stabilized Probability]
    FEAT --> UW[Underwriting Engine - underwriting_engine.py]
    BLEND --> UW
    UW --> DEC{Final Decision}
    DEC -->|Approved| OUT[Explainable Result + PostgreSQL Persistence]
    DEC -->|Manual Approval| OUT
    DEC -->|Rejected| OUT
```

Detailed diagrams and component breakdowns are available in [docs/SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md).

---

## Screenshots

### Role-Based Login & Admin Portal
![Role-Based Login and Admin Portal](docs/screenshots/role-based-login.jpg)

### User Dashboard & Analytics
![User Dashboard](docs/screenshots/user-dashboard.jpg)

### Loan Application & Live What-If Simulator
![Loan Application and Simulator](docs/screenshots/loan-application-simulator.jpg)

### Underwriting Decision Summary Result
![Underwriting Result](docs/screenshots/underwriting-result.jpg)

### Admin Portfolio & Review Console
![Admin Portfolio Console](docs/screenshots/admin-portfolio-console.jpg)

---

## Quick Start

### 1. Clone & Configure Environment

```bash
git clone https://github.com/bhargav2601-art/-Loan-Approval-Prediction-System-.git
cd -Loan-Approval-Prediction-System-
cp .env.example .env
```

### 2. Backend Setup & Run

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python3 db_setup.py
python3 app.py
```

The Flask backend starts on `http://127.0.0.1:5001` (and serves `frontend/dist` automatically when built).

### 3. Frontend Setup & Run

```bash
cd frontend
npm install
npm run dev      # Dev server on http://localhost:5173 (proxies API to 127.0.0.1:5001)
# Or build production static assets served by Flask:
npm run build
```

See [docs/INSTALLATION_GUIDE.md](docs/INSTALLATION_GUIDE.md) for full environment variable details.

---

## Running Tests

Run the automated underwriting, security, financial math, and edge-case test suite with strict warning checks:

```bash
PYTHONPATH=. python3 -W error::ResourceWarning -W error::UserWarning -m unittest discover -s tests -v
```

Latest verified result: **23/23 tests passed**. See [docs/TESTING_REPORT.md](docs/TESTING_REPORT.md).

---

## Project Structure

```text
.
├── app.py                         # Flask API, auth, validation, ML orchestration, DB persistence
├── risk_engine.py                 # Eligible income, EMI, interest pricing, 17-feature engineering
├── underwriting_engine.py         # Consistency, financial ratios, risk scoring, decision tree
├── underwriting_rules.py          # Legacy rules module (retained & aligned; not active in app.py)
├── train_model.py                 # Synthetic dataset generator + Random Forest training pipeline
├── db.py                          # PostgreSQL connection pool, schema, and query proxy
├── db_setup.py                    # PostgreSQL schema initializer entry point
├── loan_data.csv                  # Synthetic training dataset (4,360 rows, no PII)
├── model.pkl                      # Fallback trained model bundle (artifact v4)
├── models/
│   └── model_latest.pkl           # Primary trained model bundle loaded by app.py
├── frontend/
│   ├── index.html                 # Typography & root HTML
│   ├── package.json               # React / Vite / Chart.js dependencies
│   ├── vite.config.js             # Dev proxy to Flask :5001
│   └── src/
│       ├── main.jsx               # React SPA (Landing, Auth, Dashboard, Apply, Result, Admin)
│       ├── styles.css             # High-contrast institutional UI stylesheet
│       └── LoanDashboard.jsx      # Standalone alternate dashboard component (unused by main.jsx)
├── static/
│   ├── confusion_matrix.png       # Generated evaluation plot
│   └── style.css                  # Legacy static CSS
├── templates/                     # Legacy Jinja templates (kept for reference)
├── tests/
│   └── test_underwriting_audit.py # 21 automated underwriting, ML, and security tests
├── docs/                          # Full technical documentation suite
├── .env.example                   # Environment variable template (no real secrets)
├── .gitignore
├── CONTRIBUTING.md
└── README.md
```

---

## Documentation Index

| Document | Coverage |
|---|---|
| [PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) | Complete end-to-end project specification and module guide |
| [SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md) | Component, sequence, and decision-flow architecture diagrams |
| [API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) | Exact Flask endpoints, request/response payloads, auth & errors |
| [ML_MODEL_DOCUMENTATION.md](docs/ML_MODEL_DOCUMENTATION.md) | Random Forest artifact v4, 17 features, validation metrics |
| [UNDERWRITING_LOGIC.md](docs/UNDERWRITING_LOGIC.md) | EMI, DTI, annualized LTI, consistency rules, risk scoring |
| [DATABASE_DOCUMENTATION.md](docs/DATABASE_DOCUMENTATION.md) | PostgreSQL schema (`users`, `otp_logs`, `loans`) and migrations |
| [TESTING_REPORT.md](docs/TESTING_REPORT.md) | Executed test commands, test cases, results & warnings check |
| [SECURITY.md](docs/SECURITY.md) | Implemented security controls & remaining production requirements |
| [INSTALLATION_GUIDE.md](docs/INSTALLATION_GUIDE.md) | Step-by-step setup, build, and deployment configuration |

---

## Limitations & Future Improvements

- **Synthetic Training Data:** `model_latest.pkl` is trained on 4,360 synthetic rows from `train_model.py`, not real bureau/repayment data.
- **Decision Support Only:** Policy thresholds and ML probabilities are configurable baselines, not regulated lender underwriting approvals.
- **Pending Production Controls:** Live SMS gateway integration in `/api/send_otp`, login/OTP rate limiting, and WSGI process manager (e.g., Gunicorn) (see [docs/SECURITY.md](docs/SECURITY.md)).
- **Future Enhancements:** Credit bureau API integration, OCR income document verification, SHAP explanations, model drift monitoring, and OpenAPI/Swagger specs.
