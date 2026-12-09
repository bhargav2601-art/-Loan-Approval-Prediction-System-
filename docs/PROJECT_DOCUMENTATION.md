# Project Documentation — SmartLoan AI

## 1. Executive Summary

**SmartLoan AI** is a full-stack FinTech decision-support platform that evaluates retail loan applications (`Home Loan`, `Vehicle Loan`, `Education Loan`, and `Personal Loan`) across four employment profiles (`salaried`, `business`, `student`, and `unemployed`).

Rather than trusting an ML classifier output in isolation, SmartLoan AI combines:
1. **Input Sanitization & Explicit Tenure Resolution** (`app.py`)
2. **Feature Engineering & Risk Pricing** (`risk_engine.py`)
3. **Random Forest Ensemble Scoring** (`models/model_latest.pkl` / `model.pkl`)
4. **Deterministic Financial, Consistency & Employment Underwriting** (`underwriting_engine.py`)
5. **Explainable Decision Reporting, Simulation & Portfolio Analytics** (`app.py` + React SPA)

The system issues one of three mutually distinct statuses:
- **`Approved`** — Application satisfies affordability limits, passes consistency rules, and clears probability/risk thresholds (`prob_pct > 55.0` and `risk_score < 65`).
- **`Manual Approval`** — Application falls into the borderline probability zone (`45.0 <= prob_pct <= 55.0`), exhibits a high-probability/high-risk conflict, or triggers consistency/age-income verification flags (`manual_review=True` or `consistency_points >= 30`).
- **`Rejected`** — Application triggers a critical affordability/consistency hard failure (`hard_reject=True`) or scores below acceptable probability (`prob_pct < 45.0`).

---

## 2. Core Modules & Responsibilities

| File | Role |
|---|---|
| `app.py` | Flask application factory, security/CORS middleware, PostgreSQL access (`db()` via `db.py`), auth/OTP endpoints, input validation, ML probability blending, REST APIs, and static SPA serving. |
| `risk_engine.py` | Shared eligible-income helper (`calculate_eligible_monthly_income`), loan-type pricing (`LOAN_TYPE_BASE_RATES`), reducing-balance `calculate_emi`, and 17-feature `engineer_features`. |
| `underwriting_engine.py` | Sub-engines for cross-field consistency (`_consistency_engine`), 9 financial ratios (`calculate_financial_ratios`), age-salary & business-maturity checks, composite risk scoring, and decision tree (`evaluate`). |
| `underwriting_rules.py` | Earlier standalone rule module retained in repository; aligned with annualized LTI and three-tier statuses, not imported at runtime by `app.py`. |
| `train_model.py` | Synthetic dataset generator (`4,360` rows in `loan_data.csv`), preprocessing + `RandomForestClassifier` training, threshold tuning, and model bundle serialization. |
| `db_setup.py` | Convenience CLI wrapper calling `app.init_db()`. |
| `frontend/src/main.jsx` | Complete React 18 SPA: Landing, Auth, User Dashboard, Loan Application Form + Live Simulator, Credit-Memo Result View, Profile, Chatbot, Admin Console, and Model Insights. |
| `frontend/src/styles.css` | Institutional light-mode fintech design system with tabular numerals and WCAG AA contrast tokens. |

---

## 3. End-to-End Application Lifecycle

1. **Authentication:** Customers register/sign in with email & password (`/api/register`, `/api/login`) or phone OTP (`/api/send_otp`, `/api/verify_otp`). Bank officers sign in with role `admin`. Sessions are stored in signed HTTP-only cookies.
2. **Application & What-If Simulation:** As the customer fills `frontend/src/main.jsx`'s loan form, debounced calls to `/api/simulate` run the full prediction pipeline without persisting to PostgreSQL so the user sees live EMI, DTI, status, and risk score previews.
3. **Submission & Persistence:** Submitting calls `/api/predict`, which executes validation, feature engineering, pre-model affordability checks, Random Forest inference, and `underwriting_engine.evaluate`, stores the full outcome in `loans`, and returns the JSON credit memo.
4. **Explainability & Guidance:** Responses include `reasons`, `suggestions`, `top_factors`, `fraud_flags`, `underwriting.triggered_rules`, and `underwriting.recommendations`. Calling `/api/suggestions` simulates tenure extension, loan reduction, and debt paydown variants.
5. **Portfolio & Model Monitoring:** Admins view aggregate approval rates, high-risk applications, duplicate email checks, and employment breakdowns via `/api/admin/stats`, plus model evaluation metrics and confusion matrix via `/api/model-insights`.

---

## 4. Legacy / Reference Assets

- `templates/` and `static/style.css` are legacy Jinja assets kept for reference; active traffic is served via the React SPA (`frontend/dist` or Vite dev server).
- `frontend/src/LoanDashboard.jsx` and `frontend/src/main.jsx.bak` are unreferenced files preserved in `frontend/src/`.
- `documentation.md` in root was an earlier summary document; the `docs/` directory is the authoritative multi-part documentation set.
