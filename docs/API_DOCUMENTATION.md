# API Documentation — SmartLoan AI

All endpoints are served by Flask ([app.py](../app.py)) on port `5001` (or proxied via Vite in development). Session authentication uses HTTP-only cookies (`session["user_id"]`).

---

## Authentication & Session Rules

- **Public endpoints:** `/api/register`, `/api/login`, `/api/send_otp`, `/api/verify_otp`, `/api/logout`, `/api/me`, `/static/<filename>`, `/`.
- **User-protected (`require_role("user")`):** `/api/predict`, `/api/simulate`, `/api/suggestions`, `/api/history`, `/api/user-loans`, `/api/chat` (and direct alias routes without `/api`).
- **Admin-protected (`require_role("admin")`):** `/api/admin/stats`, `/api/admin-data`, `/api/model-insights`.
- **Standard Auth Errors:**
  - `401 Unauthorized`: `{"error": "Authentication required"}`
  - `403 Forbidden`: `{"error": "Access Denied – Unauthorized Role"}`

---

## 1. Authentication Endpoints

### `POST /api/register` (alias: `POST /register`)
Creates a customer (`role='user'`) account and initializes a fresh session.

**Request Body:**
```json
{
  "name": "Aarav Mehta",
  "email": "aarav@example.com",
  "password": "StrongPassword!123"
}
```
- **Validation:** `name` required, valid email format, `len(password) >= 6`.
- **Responses:**
  - `200`: `{"user": {"id": 1, "name": "Aarav Mehta", "email": "aarav@example.com", "phone": "", "role": "user"}}`
  - `400`: Invalid name, email, or password length.
  - `409`: `{"error": "An account already exists for this email."}`

### `POST /api/login` (alias: `POST /login`)
Authenticates an email/password account for the requested `role` (`"user"` or `"admin"`).

**Request Body:**
```json
{
  "email": "user@example.com",
  "password": "StrongPassword!123",
  "role": "user"
}
```
- **Responses:** `200` `{"user": ...}`, `400` invalid role, `401` invalid credentials, `403` role mismatch.

### `POST /api/send_otp` (alias: `POST /send_otp`)
Generates a 6-digit OTP (`expires_in_seconds: 300`), invalidates prior unverified OTPs for the same phone, and stores the new OTP in `otp_logs`.

**Request Body:**
```json
{
  "phone": "9876543210"
}
```
- **Response (`200` in production or when `ALLOW_DEV_OTP=false`):**
  ```json
  {
    "message": "OTP sent successfully.",
    "expires_in_seconds": 300
  }
  ```
- **Development-only field:** `dev_otp` is included **only** when `APP_ENV` is not production and `ALLOW_DEV_OTP=true`.
- **Errors:** `400` if phone has fewer than 10 digits.

### `POST /api/verify_otp` (alias: `POST /verify_otp`)
Verifies a 6-digit OTP with constant-time comparison (`hmac.compare_digest`), marks it used (`verified=1`), creates a user record if absent, and establishes a session.

**Request Body:**
```json
{
  "phone": "9876543210",
  "otp": "123456"
}
```
- **Responses:** `200` `{"user": ...}`, `400` invalid phone/OTP format, `401` invalid or expired OTP.

### `POST /api/logout` & `GET /api/me`
- `POST /api/logout`: Clears session cookie and returns `{"message": "Logged out"}`.
- `GET /api/me`: Returns `{"user": <user_dict>}` or `{"user": null}`.

---

## 2. Prediction & Simulation Endpoints (Role: `user`)

### Loan Tenure Contract
All prediction/simulation/suggestion endpoints resolve tenure via `resolve_loan_tenure_months(data)`:
- **Preferred:** `loan_tenure_months` — integer `12` to `360`.
- **Optional explicit years:** `loan_tenure_years` — integer `1` to `30` (converted to `years * 12`).
- **Backward-compatible `loan_tenure`:** `"20 years"`, `"240 months"`, or integer/numeric string `12..360` (interpreted strictly as months). Ambiguous bare values `< 12` (e.g., `5`), floats (`12.5`), booleans, out-of-range values, and conflicting fields raise `400`.

### Required Core Fields
- `age` (`20..55`), `credit_score` (`300..900`), `employment_status` (`salaried | business | student | unemployed`), `loan_amount` (`> 0` and `<= 100,000,000`), `loan_type` (`Home Loan | Vehicle Loan | Education Loan | Personal Loan`), `previous_loan` (`Yes | No`), and tenure.
- `income` (`> 0` and eligible income `<= 1,000,000`, except non-earning students using `parent_guardian_income` or unemployed applicants using `rental_income > 0`).
- **Conditional employment fields:**
  - `salaried`: `company_name` (non-empty), `work_experience` (`>= 0`).
  - `business`: `business_type`, `business_age_years` (or `years_in_business`, `>= 0`), `ownership_type` (`Startup | Partnership | LLP | Private Limited | Proprietorship | Inherited`).
  - `student`: `student_earning` (`Yes | No`); if `Yes`, `income_source` (`Internship | Freelancing | Part-time`); if `No`, `parent_guardian_income > 0` and `sponsor_available`.
  - `unemployed`: `source_of_income`, `savings_amount`, `investments_amount`, `sponsor_available`, `co_applicant_available` (optional `rental_income`, `emergency_fund`).

### `POST /api/predict` (alias: `POST /predict`)
Runs full validation, feature engineering, Random Forest inference, and underwriting evaluation, and persists the application to `loans`.

**Example Request:**
```json
{
  "age": 30,
  "income": 70000,
  "credit_score": 750,
  "employment_status": "salaried",
  "company_name": "Acme Corp",
  "work_experience": 5,
  "loan_amount": 2500000,
  "existing_loans": 0,
  "loan_type": "Home Loan",
  "previous_loan": "No",
  "previous_loan_amount": 0,
  "loan_tenure_months": 240
}
```

**Example Response (`200`):**
```json
{
  "status": "Approved",
  "approval_probability": 62.3,
  "risk_score": 21,
  "confidence_score": 66.8,
  "risk_category": "Low Risk",
  "calculated_emi": 21301.64,
  "interest_rate": 8.25,
  "reasons": [
    "Healthy debt-to-income ratio (30%)",
    "Good disposable income after loan obligations",
    "Loan amount (2.98× annual income) is within income capacity",
    "No existing loan obligations"
  ],
  "suggestions": ["..."],
  "top_factors": ["..."],
  "fraud_flags": [],
  "fraud_flag": false,
  "warning_message": "",
  "metrics": {
    "dti_ratio": 30.4,
    "emi_to_income_ratio": 30.4,
    "credit_utilization": 0.0,
    "income_stability_factor": 92.0,
    "loan_to_income_ratio": 35.71,
    "annual_income": 840000.0,
    "loan_to_annual_income": 2.98
  },
  "underwriting": {
    "penalty_points": 0,
    "financial_points": 8,
    "consistency_points": 0,
    "stability_points": 0,
    "manual_review": false,
    "financial_ratios": {
      "annual_income": 840000.0,
      "debt_to_income": 0.3043,
      "loan_to_annual_income": 2.9762,
      "loan_to_income": 35.7143,
      "disposable_income": 48698.36,
      "emi_ratio": 0.3043,
      "savings_ratio": 0.0,
      "existing_loan_ratio": 0.0,
      "affordability_score": 82.0
    },
    "triggered_rules": ["..."],
    "recommendations": ["..."]
  }
}
```
- **Errors:** `400` on validation failure (`Missing fields`, `Invalid numeric value`, out-of-range values, `NaN`/`Inf`, ambiguous tenure); `500` `{"error": "Internal server error"}` on unexpected server failures.

### `POST /api/simulate`
Identical scoring payload and validation as `/api/predict`, without inserting a record into `loans`.

### `POST /api/suggestions`
Runs `prediction_payload` across tenure extension (`+60` months up to `360`), loan reduction (`-15%`), and existing debt reduction (`-20%`), returning up to 3 ranked improvement scenarios.

---

## 3. Customer History & Chatbot (Role: `user`)

- **`GET /api/history`** (aliases: `/history`, `/api/user-loans`, `/user-loans`):
  Returns `{"loans": [...], "stats": {"total", "approved", "risky", "rejected", "avg_confidence", "avg_risk"}}` ordered newest-first for the logged-in customer.
- **`POST /api/chat`** (alias: `/chat`):
  Accepts `{"message": "..."}` and returns `{"reply": "...", "response": "..."}` combining banking knowledge (EMI, DTI, credit score, loan types) with the customer's latest stored loan application.

---

## 4. Admin Endpoints (Role: `admin`)

- **`GET /api/admin/stats`** (aliases: `/api/admin-data`, `/admin-data`):
  Returns portfolio counts (`total_users`, `total_applications`, `approved`, `risky`, `rejected`, `manual_reviews`, `approval_rate`, `avg_dti`), `applications`, `high_risk`, `duplicate_users`, `income_groups`, `factor_impact`, and `employment_distribution`.
- **`GET /api/model-insights`**:
  Returns stored evaluation metadata from `MODEL_BUNDLE`: `accuracy`, `precision`, `recall`, `f1_score`, `roc_auc`, `decision_threshold`, `validation_metrics`, `threshold_metrics`, `confusion_matrix`, `image_url`, and `available`. Returns `404` if model insights metadata is absent.
