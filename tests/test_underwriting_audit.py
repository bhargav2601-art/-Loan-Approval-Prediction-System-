from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import risk_engine
import underwriting_engine
import underwriting_rules


def standard_emi(principal: float, annual_rate: float, tenure_months: int) -> float:
    monthly_rate = annual_rate / 12.0 / 100.0
    if monthly_rate == 0:
        return round(principal / tenure_months, 2)
    factor = (1.0 + monthly_rate) ** tenure_months
    return round((principal * monthly_rate * factor) / (factor - 1.0), 2)


class UnderwritingAuditTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls._orig_db_path = app.DB_PATH
        tmp_db = Path(cls._tmpdir.name) / "test_loan.db"
        shutil.copy(app.BASE_DIR / "loan.db", tmp_db)
        app.DB_PATH = tmp_db
        app.init_db()
        cls.client = app.app.test_client()
        cls.test_user_email = "audit.user@example.com"
        cls.test_user_password = "AuditUser!2026"
        reg = cls.client.post(
            "/api/register",
            json={"name": "Audit User", "email": cls.test_user_email, "password": cls.test_user_password},
        )
        assert reg.status_code == 200, reg.get_json()

    @classmethod
    def tearDownClass(cls) -> None:
        app.DB_PATH = cls._orig_db_path
        cls._tmpdir.cleanup()

    def _base_salaried(self, **overrides) -> dict:
        payload = {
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
            "loan_tenure_months": 240,
        }
        payload.update(overrides)
        return payload

    # ── 1. Model Compatibility ────────────────────────────────────────────────
    def test_model_features_order_and_preprocessing_compatible(self) -> None:
        app.ensure_model_ready()
        expected_order = [
            "income",
            "credit_score",
            "employment_status",
            "loan_amount",
            "existing_loans",
            "loan_type",
            "previous_loan",
            "previous_loan_amount",
            "monthly_emi",
            "interest_rate",
            "dti_ratio",
            "emi_to_income_ratio",
            "credit_utilization",
            "income_stability_factor",
            "loan_type_risk_weight",
            "previous_loan_impact",
            "loan_to_income_ratio",
        ]
        self.assertEqual(app.MODEL_FEATURES, expected_order)
        features = risk_engine.engineer_features(
            {
                "age": 30,
                "income": 70000,
                "credit_score": 750,
                "employment_status": "salaried",
                "loan_amount": 2500000,
                "existing_loans": 0,
                "loan_type": "Home Loan",
                "previous_loan": "No",
                "previous_loan_amount": 0,
                "loan_tenure": 240,
            }
        )
        ordered, row = app.build_prediction_row(features)
        self.assertEqual(list(row.columns), app.MODEL_FEATURES)
        self.assertEqual(len(ordered), len(expected_order))
        prob = float(app.MODEL.predict_proba(row)[0][app.APPROVED_CLASS_INDEX])
        self.assertGreaterEqual(prob, 0.0)
        self.assertLessEqual(prob, 1.0)

    # ── 2. Financial Calculations & Rental Consistency ────────────────────────
    def test_emi_and_financial_ratios_match_independent_formulas(self) -> None:
        for loan_type in ("Home Loan", "Vehicle Loan", "Education Loan", "Personal Loan"):
            raw = {
                "age": 30,
                "income": 70000,
                "credit_score": 750,
                "employment_status": "salaried",
                "loan_amount": 1000000,
                "existing_loans": 5000,
                "loan_type": loan_type,
                "previous_loan": "No",
                "previous_loan_amount": 0,
                "loan_tenure": 120,
            }
            features = risk_engine.engineer_features(raw)
            expected_emi = standard_emi(1000000, features["interest_rate"], 120)
            self.assertEqual(features["monthly_emi"], expected_emi)

            ratios = underwriting_engine.calculate_financial_ratios(features, {})
            self.assertEqual(ratios["annual_income"], 70000 * 12)
            self.assertAlmostEqual(ratios["loan_to_annual_income"], round(1000000 / 840000, 4), places=4)
            self.assertAlmostEqual(ratios["emi_ratio"], round(expected_emi / 70000, 4), places=4)
            self.assertAlmostEqual(ratios["debt_to_income"], round((5000 + expected_emi) / 70000, 4), places=4)
            self.assertAlmostEqual(ratios["disposable_income"], round(70000 - 5000 - expected_emi, 2), places=2)

        home_rate = risk_engine.engineer_features({**self._base_salaried(), "loan_type": "Home Loan", "loan_tenure": 240})["interest_rate"]
        personal_rate = risk_engine.engineer_features({**self._base_salaried(), "loan_type": "Personal Loan", "loan_tenure": 240})["interest_rate"]
        self.assertLess(home_rate, personal_rate)

    def test_rental_income_consistency_unemployed_and_salaried(self) -> None:
        unemployed_payload = {
            "age": 35,
            "income": 0,
            "credit_score": 740,
            "employment_status": "unemployed",
            "source_of_income": "Rental property",
            "savings_amount": 500000,
            "investments_amount": 200000,
            "rental_income": 70000,
            "emergency_fund": 200000,
            "sponsor_available": "Yes",
            "co_applicant_available": "No",
            "loan_amount": 1500000,
            "existing_loans": 0,
            "loan_type": "Home Loan",
            "previous_loan": "No",
            "previous_loan_amount": 0,
            "loan_tenure_months": 180,
        }
        res = app.prediction_payload(unemployed_payload)
        ratios = res["underwriting"]["financial_ratios"]
        self.assertEqual(res["inputs"]["income"], 70000.0)
        self.assertEqual(ratios["annual_income"], 840000.0)
        self.assertEqual(res["metrics"]["annual_income"], 840000.0)
        self.assertAlmostEqual(res["metrics"]["emi_to_income_ratio"], round(ratios["emi_ratio"] * 100, 1), places=1)
        self.assertAlmostEqual(res["metrics"]["dti_ratio"], round(ratios["debt_to_income"] * 100, 1), places=1)

        salaried_payload = self._base_salaried(income=50000, rental_income=20000, loan_amount=1500000, loan_tenure_months=180)
        # Salaried validator ignores unemployed-only rental_income unless passed via engineer_features;
        # confirm calculate_eligible_monthly_income is consistent when rental_income is supplied.
        self.assertEqual(risk_engine.calculate_eligible_monthly_income(50000, 20000), 70000.0)
        salaried_features = risk_engine.engineer_features({**salaried_payload, "loan_tenure": 180})
        salaried_ratios = underwriting_engine.calculate_financial_ratios(salaried_features, {"rental_income": 20000})
        self.assertEqual(salaried_ratios["annual_income"], 840000.0)
        self.assertAlmostEqual(salaried_features["emi_to_income_ratio"], salaried_ratios["emi_ratio"], places=4)

    # ── 3. Mandatory Underwriting Regression Scenarios ────────────────────────
    def test_25_lakh_70k_salary_across_20_25_30_year_home_loans(self) -> None:
        for years in (20, 25, 30):
            res = app.prediction_payload(self._base_salaried(loan_tenure_months=years * 12))
            self.assertEqual(res["status"], "Approved")
            self.assertEqual(res["metrics"]["annual_income"], 840000.0)
            self.assertAlmostEqual(res["metrics"]["loan_to_annual_income"], 2.98, places=2)
            self.assertEqual(res["underwriting"]["inconsistencies"], [])
            self.assertTrue(len(res["reasons"]) > 0)

    def test_25_lakh_70k_personal_loan_not_forced_approved(self) -> None:
        res = app.prediction_payload(self._base_salaried(loan_type="Personal Loan", loan_tenure_months=300))
        self.assertNotEqual(res["status"], "Approved")

    def test_genuinely_unaffordable_rejected(self) -> None:
        res = app.prediction_payload(
            self._base_salaried(income=40000, credit_score=700, loan_amount=2500000, existing_loans=15000, loan_type="Personal Loan", loan_tenure_months=60)
        )
        self.assertEqual(res["status"], "Rejected")

    def test_substantial_existing_emis_rejected(self) -> None:
        res = app.prediction_payload(
            self._base_salaried(income=70000, credit_score=740, loan_amount=1200000, existing_loans=35000, loan_type="Home Loan", loan_tenure_months=180)
        )
        self.assertEqual(res["status"], "Rejected")
        self.assertGreater(res["metrics"]["dti_ratio"], 65.0)

    def test_low_credit_score_rejected(self) -> None:
        res = app.prediction_payload(
            self._base_salaried(income=85000, credit_score=540, loan_amount=600000, existing_loans=5000, loan_type="Personal Loan", loan_tenure_months=48)
        )
        self.assertEqual(res["status"], "Rejected")

    def test_high_disposable_income_approved(self) -> None:
        res = app.prediction_payload(
            self._base_salaried(age=35, work_experience=8, income=150000, credit_score=790, loan_amount=1200000, existing_loans=0, loan_tenure_months=180)
        )
        self.assertEqual(res["status"], "Approved")
        self.assertLess(res["metrics"]["dti_ratio"], 15.0)

    def test_manual_verification_distinct_from_rejected(self) -> None:
        res = app.prediction_payload(
            self._base_salaried(age=28, work_experience=0.5, income=90000, credit_score=750, loan_amount=1200000, loan_tenure_months=180)
        )
        self.assertEqual(res["status"], "Manual Approval")
        self.assertTrue(res["underwriting"]["manual_review"])
        self.assertTrue(len(res["underwriting"]["inconsistencies"]) > 0)

    def test_unaffordable_high_ml_probability_is_not_approved(self) -> None:
        features = risk_engine.engineer_features(
            {**self._base_salaried(income=70000, loan_amount=1200000, existing_loans=40000), "loan_tenure": 180}
        )
        rules = underwriting_engine.evaluate({
            **self._base_salaried(income=70000, loan_amount=1200000, existing_loans=40000, loan_tenure=180),
            "employment_profile": {"company_name": "Acme Corp", "work_experience": 5},
            "features": features,
            "ml_probability": 0.99,
        })
        self.assertEqual(rules["final_status"], "Rejected")

    def test_low_ml_probability_is_not_overridden_to_approved(self) -> None:
        features = risk_engine.engineer_features(
            {**self._base_salaried(income=120000, credit_score=760, loan_amount=600000), "loan_tenure": 120}
        )
        rules = underwriting_engine.evaluate({
            **self._base_salaried(income=120000, credit_score=760, loan_amount=600000, loan_tenure=120),
            "employment_profile": {"company_name": "Acme Corp", "work_experience": 5},
            "features": features,
            "ml_probability": 0.25,
        })
        self.assertEqual(rules["final_status"], "Rejected")

    def test_legacy_underwriting_rules_no_monthly_lti_hard_reject(self) -> None:
        features = risk_engine.engineer_features({**self._base_salaried(), "loan_tenure": 300})
        res = underwriting_rules.evaluate_underwriting_rules(
            {"employment_status": "salaried", "employment_profile": {"company_name": "Acme Corp", "work_experience": 5}},
            features,
            ml_probability=0.75,
        )
        self.assertFalse(res["hard_reject"])
        self.assertEqual(res["final_status"], "Approved")

    # ── 4. Tenure Contract Tests ──────────────────────────────────────────────
    def test_tenure_contract_explicit_legacy_and_reject_ambiguous(self) -> None:
        self.assertEqual(app.resolve_loan_tenure_months({"loan_tenure_months": 240}), 240)
        self.assertEqual(app.resolve_loan_tenure_months({"loan_tenure_years": 25}), 300)
        self.assertEqual(app.resolve_loan_tenure_months({"loan_tenure": "20 years"}), 240)
        self.assertEqual(app.resolve_loan_tenure_months({"loan_tenure": "180 months"}), 180)
        self.assertEqual(app.resolve_loan_tenure_months({"loan_tenure": 24}), 24)
        self.assertEqual(app.resolve_loan_tenure_months({"loan_tenure": "24"}), 24)

        for bad in (
            {"loan_tenure": 5},
            {"loan_tenure": "5"},
            {"loan_tenure": 12.5},
            {"loan_tenure": -12},
            {"loan_tenure": 361},
            {"loan_tenure_months": 24.5},
            {"loan_tenure_months": True},
            {"loan_tenure_years": 35},
            {"loan_tenure_months": 240, "loan_tenure_years": 15},
            {},
        ):
            with self.assertRaises(ValueError):
                app.resolve_loan_tenure_months(bad)

    # ── 5. Security, CORS, OTP, DB & Logging Tests ────────────────────────────
    def test_production_secret_validation_and_startup_failure(self) -> None:
        for bad_secret in ("", "short", "smartloan-dev-secret", "replace-with-strong-32-plus-char-random-secret"):
            with self.assertRaises(RuntimeError):
                app.resolve_app_secret({"APP_SECRET": bad_secret}, is_production=True)

        strong = "a" * 32
        self.assertEqual(app.resolve_app_secret({"APP_SECRET": strong}, is_production=True), strong)
        self.assertNotEqual(app.resolve_app_secret({}, is_production=False), "smartloan-dev-secret")

        env = {k: v for k, v in os.environ.items() if k != "APP_SECRET"}
        env["APP_ENV"] = "production"
        proc = subprocess.run(
            [sys.executable, "-c", "import app"],
            cwd=str(app.BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("APP_SECRET", proc.stderr)

    def test_init_db_never_resets_admin_password_or_seeds_prod_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "isolated.db"
            orig_db = app.DB_PATH
            try:
                app.DB_PATH = tmp_db
                with patch.object(app, "IS_PRODUCTION", True):
                    app.init_db()
                    with app.db() as conn:
                        count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                    self.assertEqual(count, 0)

                with patch.dict(os.environ, {"ADMIN_EMAIL": "secadmin@bank.test", "ADMIN_PASSWORD": "InitialStrongPassword!123"}):
                    app.init_db()
                    with app.db() as conn:
                        first_hash = conn.execute("SELECT password_hash FROM users WHERE email='secadmin@bank.test'").fetchone()["password_hash"]

                with patch.dict(os.environ, {"ADMIN_EMAIL": "secadmin@bank.test", "ADMIN_PASSWORD": "DifferentPassword!999"}):
                    app.init_db()
                    with app.db() as conn:
                        second_hash = conn.execute("SELECT password_hash FROM users WHERE email='secadmin@bank.test'").fetchone()["password_hash"]
                self.assertEqual(first_hash, second_hash)
            finally:
                app.DB_PATH = orig_db

    def test_cors_allowlist_enforcement(self) -> None:
        with patch.dict(os.environ, {"CORS_ALLOWED_ORIGINS": "https://app.smartloan.example"}):
            allowed_resp = self.client.get("/api/me", headers={"Origin": "https://app.smartloan.example"})
            self.assertEqual(allowed_resp.headers.get("Access-Control-Allow-Origin"), "https://app.smartloan.example")
            self.assertEqual(allowed_resp.headers.get("Access-Control-Allow-Credentials"), "true")

            blocked_resp = self.client.get("/api/me", headers={"Origin": "https://evil.example"})
            self.assertIsNone(blocked_resp.headers.get("Access-Control-Allow-Origin"))
            self.assertIsNone(blocked_resp.headers.get("Access-Control-Allow-Credentials"))

        self.assertEqual(app.get_allowed_cors_origins({}, is_production=True), ())

    def test_otp_response_omits_dev_otp_in_production_and_verifies_securely(self) -> None:
        with patch.object(app, "IS_PRODUCTION", True):
            prod_resp = self.client.post("/api/send_otp", json={"phone": "9998887776"})
            self.assertEqual(prod_resp.status_code, 200)
            prod_data = prod_resp.get_json()
            self.assertNotIn("dev_otp", prod_data)
            self.assertEqual(prod_data["expires_in_seconds"], 300)

        with patch.object(app, "IS_PRODUCTION", False), patch.dict(os.environ, {"ALLOW_DEV_OTP": "true"}):
            dev_resp = self.client.post("/api/send_otp", json={"phone": "9998887775"})
            self.assertEqual(dev_resp.status_code, 200)
            otp_code = dev_resp.get_json()["dev_otp"]
            bad_verify = self.client.post("/api/verify_otp", json={"phone": "9998887775", "otp": "000000"})
            self.assertEqual(bad_verify.status_code, 401)
            ok_verify = self.client.post("/api/verify_otp", json={"phone": "9998887775", "otp": otp_code})
            self.assertEqual(ok_verify.status_code, 200)

    def test_invalid_edge_inputs_rejected_with_value_error(self) -> None:
        invalid_cases = [
            self._base_salaried(income=0),
            self._base_salaried(income=-50000),
            self._base_salaried(loan_amount=0),
            self._base_salaried(loan_amount=-100000),
            self._base_salaried(existing_loans=-100),
            self._base_salaried(income=float("nan")),
            self._base_salaried(income=float("inf")),
            self._base_salaried(loan_amount=float("nan")),
            self._base_salaried(loan_tenure_months=-12),
            self._base_salaried(loan_tenure_months=600),
            self._base_salaried(age=17),
            self._base_salaried(age=70),
            self._base_salaried(credit_score=250),
            self._base_salaried(credit_score=950),
        ]
        for bad in invalid_cases:
            with self.assertRaises(ValueError):
                app.validate_prediction_input(bad)

    def test_missing_fields_and_http_400_handling(self) -> None:
        login_resp = self.client.post(
            "/api/login",
            json={"email": self.test_user_email, "password": self.test_user_password, "role": "user"},
        )
        self.assertEqual(login_resp.status_code, 200)
        resp = self.client.post("/api/predict", json={"age": 30})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Missing fields", resp.get_json()["error"])

        resp_nan = self.client.post(
            "/api/simulate",
            data='{"age":30,"income":NaN,"credit_score":750,"employment_status":"salaried","company_name":"Acme","work_experience":5,"loan_amount":500000,"loan_type":"Home Loan","previous_loan":"No","loan_tenure_months":60}',
            content_type="application/json",
        )
        self.assertEqual(resp_nan.status_code, 400)

    def test_logs_do_not_expose_sensitive_financial_values_or_secrets(self) -> None:
        with self.assertLogs(app.app.logger, level=logging.INFO) as captured:
            app.prediction_payload(self._base_salaried(income=73451, credit_score=743))
        joined = "\n".join(captured.output)
        self.assertNotIn("73451", joined)
        self.assertNotIn("2500000", joined)
        self.assertNotIn(str(app.app.secret_key), joined)


if __name__ == "__main__":
    unittest.main()
