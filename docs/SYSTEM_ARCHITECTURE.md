# System Architecture — SmartLoan AI

## 1. High-Level Architecture

SmartLoan AI uses a two-tier web architecture with an embedded Scikit-learn inference pipeline and PostgreSQL (`psql`) storage.

```mermaid
flowchart LR
    subgraph Client["Client Tier (Browser)"]
        SPA["React 18 SPA (frontend/src/main.jsx)"]
        Charts["Chart.js Analytics & SVG Risk Gauge"]
        SPA --> Charts
    end

    subgraph Server["Application Tier (Flask - app.py)"]
        Auth["Auth & Role Guard (Session Cookies, Werkzeug, OTP)"]
        CORS["Explicit Origin Allowlist Middleware"]
        Val["Input & Tenure Validator"]
        RE["Feature Engine (risk_engine.py)"]
        ML["Random Forest Pipeline (model_latest.pkl)"]
        UW["Underwriting Engine (underwriting_engine.py)"]
        Chat["Rule-Based Loan Chatbot"]
    end

    subgraph Data["Persistence & Artifacts"]
        DB[(PostgreSQL - smartloan_db)]
        Bundle[("Model Bundle v4 (.pkl)")]
        Static["Confusion Matrix Image (static/)"]
    end

    SPA -->|HTTPS/HTTP JSON| CORS --> Auth
    Auth --> Val --> RE
    RE --> ML
    RE --> UW
    ML -->|ML Probability| UW
    ML -.->|Loads at startup| Bundle
    Auth <--> DB
    UW -->|Persist Decision| DB
    Chat <--> DB
    Server --> Static
```

---

## 2. Prediction & Underwriting Request Sequence

```mermaid
sequenceDiagram
    actor User
    participant UI as React SPA
    participant API as Flask (/api/predict)
    participant Val as validate_prediction_input
    participant RE as risk_engine.engineer_features
    participant Pre as pre_model_policy_validation
    participant RF as Random Forest Pipeline
    participant UW as underwriting_engine.evaluate
    participant DB as PostgreSQL (smartloan_db)

    User->>UI: Submit loan application
    UI->>API: POST /api/predict (JSON)
    API->>API: require_role("user")
    API->>Val: Validate types, finite numbers, tenure, age, employment profile
    alt Validation fails
        Val-->>API: ValueError
        API-->>UI: HTTP 400 {error}
    else Valid input
        Val->>RE: Compute eligible income, interest rate, EMI, 17 features
        RE->>Pre: Check EMI > 50% or existing EMIs > eligible income or ultra-short tenure
        alt Pre-model policy fail
            Pre-->>API: Rejected (risk_score=99, prob=0%)
        else Pre-model pass
            Pre->>RF: predict_proba(row[MODEL_FEATURES])
            RF-->>API: model_probability
            API->>API: stabilized_probability(features, model_probability)
            API->>UW: evaluate(features, stabilized_prob, employment_profile)
            UW-->>API: final_status, risk_score, risk_category, rules, ratios
        end
        API->>DB: INSERT INTO loans (...)
        API-->>UI: HTTP 200 Credit-Memo JSON
    end
```

---

## 3. Underwriting Decision Tree Flow

```mermaid
flowchart TD
    Start([Evaluated Application]) --> HR{hard_reject == True?}
    HR -->|Yes| Rej1([Status: Rejected / High Risk])
    HR -->|No| MR{manual_review or consistency_points >= 30?}
    MR -->|Yes| Man1([Status: Manual Approval])
    MR -->|No| Band{45.0 <= prob_pct <= 55.0?}
    Band -->|Yes| Man2([Status: Manual Approval])
    Band -->|No| HighProb{prob_pct > 55.0?}
    HighProb -->|No| Rej2([Status: Rejected])
    HighProb -->|Yes| RiskCap{risk_score < 65?}
    RiskCap -->|Yes| App([Status: Approved])
    RiskCap -->|No| Man3([Status: Manual Approval])
```

---

## 4. Deployment & Serving Modes

- **Development Mode:**
  - Flask listens on `127.0.0.1:5001`.
  - Vite dev server runs on `localhost:5173` and proxies `/api`, `/register`, `/login`, `/predict`, `/chat`, `/history`, `/user-loans`, and `/admin-data` to `http://127.0.0.1:5001` (configured in `frontend/vite.config.js`).
- **Single-Origin / Built Mode:**
  - Running `npm run build` in `frontend/` writes static assets into `frontend/dist/`.
  - Flask's catch-all route `/` serves `frontend/dist/index.html` and static bundles directly on port `5001`.
- **Production Mode:**
  - `APP_ENV=production` enforces strong `APP_SECRET` (`>= 32` chars), disables Flask `debug`, enables `SESSION_COOKIE_SECURE`, suppresses `dev_otp`, disables demo-user seeding, and restricts CORS to `CORS_ALLOWED_ORIGINS`.
