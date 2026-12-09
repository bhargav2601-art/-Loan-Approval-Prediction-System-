# Testing Report — SmartLoan AI

## Test Command Executed

```bash
PYTHONPATH=. python3 -W error::ResourceWarning -W error::UserWarning -m unittest discover -s tests -v
```

- **Test File:** [tests/test_underwriting_audit.py](../tests/test_underwriting_audit.py)
- **Execution Mode:** Strict warning escalation (`ResourceWarning` and `UserWarning` treated as test errors) against an isolated PostgreSQL test database (`smartloan_test`).
- **Result:** **23/23 tests passed** (`OK`).

---

## Executed Test Cases

| # | Test Name | Verification Scope | Status |
|---:|---|---|---|
| 1 | `test_model_features_order_and_preprocessing_compatible` | Verifies exact 17 `MODEL_FEATURES` ordering and `RandomForestClassifier` probability inference | Pass |
| 2 | `test_emi_and_financial_ratios_match_independent_formulas` | Compares `Home`, `Vehicle`, `Education`, and `Personal` loan EMIs, `annual_income`, `loan_to_annual_income`, `emi_ratio`, `debt_to_income`, and `disposable_income` against independent amortization math | Pass |
| 3 | `test_rental_income_consistency_unemployed_and_salaried` | Confirms unified `calculate_eligible_monthly_income` across `risk_engine`, `app.py` metrics, and `underwriting_engine` | Pass |
| 4 | `test_25_lakh_70k_salary_across_20_25_30_year_home_loans` | Verifies ₹25,00,000 @ ₹70,000/mo (`2.98×` annual) across 20, 25, and 30 years returns `Approved` with zero false consistency flags | Pass |
| 5 | `test_25_lakh_70k_personal_loan_not_forced_approved` | Verifies Personal Loan (`13.4%`, `41.4%` EMI ratio) is not forced to `Approved` | Pass |
| 6 | `test_genuinely_unaffordable_rejected` | Verifies unaffordable EMI (`> 50%` income) returns `Rejected` | Pass |
| 7 | `test_substantial_existing_emis_rejected` | Verifies `DTI > 65%` returns `Rejected` | Pass |
| 8 | `test_low_credit_score_rejected` | Verifies low credit score (`540`) returns `Rejected` | Pass |
| 9 | `test_high_disposable_income_approved` | Verifies high disposable income (`7.6%` DTI) returns `Approved` | Pass |
| 10 | `test_manual_verification_distinct_from_rejected` | Verifies consistency flag triggers `Manual Approval` distinct from `Rejected` | Pass |
| 11 | `test_unaffordable_high_ml_probability_is_not_approved` | Verifies `ml_probability = 0.99` cannot approve an unaffordable DTI (`> 65%`) | Pass |
| 12 | `test_low_ml_probability_is_not_overridden_to_approved` | Verifies `ml_probability = 0.25` is not silently overridden to `Approved` | Pass |
| 13 | `test_legacy_underwriting_rules_no_monthly_lti_hard_reject` | Verifies `underwriting_rules.py` compatibility without monthly LTI hard reject | Pass |
| 14 | `test_tenure_contract_explicit_legacy_and_reject_ambiguous` | Verifies `loan_tenure_months`, `loan_tenure_years`, explicit/legacy `loan_tenure`, and rejection of ambiguous/invalid/conflicting inputs | Pass |
| 15 | `test_production_secret_validation_and_startup_failure` | Verifies `APP_SECRET` validation and subprocess startup failure when `APP_ENV=production` without valid secret | Pass |
| 16 | `test_init_db_never_resets_admin_password_or_seeds_prod_defaults` | Verifies `init_db()` leaves `users` empty in production without bootstrap env and never overwrites existing admin hashes | Pass |
| 17 | `test_cors_allowlist_enforcement` | Verifies allowed origin gets CORS headers while unlisted origin receives none | Pass |
| 18 | `test_otp_response_omits_dev_otp_in_production_and_verifies_securely` | Verifies `dev_otp` is omitted when `IS_PRODUCTION=True` and OTP verification checks code securely | Pass |
| 19 | `test_invalid_edge_inputs_rejected_with_value_error` | Verifies `0` income, negative values, `NaN`, `Inf`, out-of-range tenure/age/credit raise `ValueError` | Pass |
| 20 | `test_missing_fields_and_http_400_handling` | Verifies `/api/predict` missing fields and `/api/simulate` `NaN` JSON return HTTP `400` | Pass |
| 21 | `test_logs_do_not_expose_sensitive_financial_values_or_secrets` | Verifies raw income, loan amount, and `app.secret_key` do not appear in application logs | Pass |

---

## Known Testing Limitations

- Tests execute against Flask's test client and a local PostgreSQL test database (`smartloan_test`) rather than a live multi-worker WSGI production cluster.
- `frontend/` has no automated Jest/Vitest unit suite; UI changes were verified via `vite build` (`1,580` modules) and live browser inspection.
