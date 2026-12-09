from __future__ import annotations

import secrets
import unittest
from datetime import datetime, timedelta, timezone

import app
import db


class UnifiedAuthRBACProfilesTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.test_db_url = db.get_database_url(for_tests=True)
        app.reconfigure_database(cls.test_db_url)
        app.init_db()

    @classmethod
    def tearDownClass(cls) -> None:
        db.close_pool()
        app.reconfigure_database(None)

    def setUp(self) -> None:
        app.reset_rate_limits()
        with app.db() as conn:
            conn.execute(
                "TRUNCATE TABLE auth_sessions, email_change_requests, password_reset_tokens, user_recovery_questions, loans, otp_logs, users RESTART IDENTITY CASCADE"
            )
            conn.execute(
                "INSERT INTO users(email, password_hash, name, full_name, role) VALUES(%s,%s,%s,%s,%s)",
                ("admin@loanai.com", app.hash_password("AdminPass!2026"), "Bank Officer", "Bank Officer", "admin"),
            )

    def _register_and_login(self, email: str, password: str, full_name: str = "Test Member"):
        client = app.app.test_client()
        reg = client.post(
            "/api/register",
            json={
                "full_name": full_name,
                "email": email,
                "password": password,
                "confirm_password": password,
            },
        )
        self.assertEqual(reg.status_code, 201, reg.get_json())
        login = client.post("/api/login", json={"email": email, "password": password})
        self.assertEqual(login.status_code, 200, login.get_json())
        data = login.get_json()
        return client, data["user"], data["csrf_token"]

    # ── A. Registration Tests ──────────────────────────────────────────────────
    def test_registration_validation_hashing_and_role_enforcement(self) -> None:
        client = app.app.test_client()

        # Success
        ok = client.post(
            "/api/register",
            json={
                "full_name": "Bhargav Member",
                "email": "bhargav12@gmail.com",
                "password": "MemberPass!2026",
                "confirm_password": "MemberPass!2026",
            },
        )
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.get_json()["user"]["role"], "user")
        # Registration must NOT auto-authenticate (redirects to unified login page)
        self.assertIsNone(client.get("/api/me").get_json()["user"])

        with app.db() as conn:
            row = conn.execute("SELECT password_hash, role, full_name FROM users WHERE email='bhargav12@gmail.com'").fetchone()
        self.assertEqual(row["role"], "user")
        self.assertEqual(row["full_name"], "Bhargav Member")
        self.assertTrue(row["password_hash"].startswith(("$2b$", "$2a$", "$2y$")))
        self.assertNotEqual(row["password_hash"], "MemberPass!2026")

        # Duplicate email
        dup = client.post(
            "/api/register",
            json={
                "full_name": "Bhargav Two",
                "email": "bhargav12@gmail.com",
                "password": "MemberPass!2026",
                "confirm_password": "MemberPass!2026",
            },
        )
        self.assertEqual(dup.status_code, 409)

        # Invalid email
        bad_email = client.post(
            "/api/register",
            json={
                "full_name": "Bad Email",
                "email": "not-an-email",
                "password": "MemberPass!2026",
                "confirm_password": "MemberPass!2026",
            },
        )
        self.assertEqual(bad_email.status_code, 400)

        # Weak passwords
        for weak in ("short", "alllowercase1!", "ALLUPPERCASE1!", "NoDigitsHere!", "NoSymbol1234"):
            res = client.post(
                "/api/register",
                json={
                    "full_name": "Weak Pass",
                    "email": "weak@example.com",
                    "password": weak,
                    "confirm_password": weak,
                },
            )
            self.assertEqual(res.status_code, 400, f"Weak password unexpectedly accepted: {weak}")

        # Mismatched passwords
        mismatch = client.post(
            "/api/register",
            json={
                "full_name": "Mismatch",
                "email": "mismatch@example.com",
                "password": "MemberPass!2026",
                "confirm_password": "DifferentPass!2026",
            },
        )
        self.assertEqual(mismatch.status_code, 400)

        # Public registration cannot create admin accounts
        admin_attempt = client.post(
            "/api/register",
            json={
                "full_name": "Evil Admin",
                "email": "eviladmin@example.com",
                "password": "MemberPass!2026",
                "confirm_password": "MemberPass!2026",
                "role": "admin",
            },
        )
        self.assertEqual(admin_attempt.status_code, 403)

    # ── B. Unified Login Tests ─────────────────────────────────────────────────
    def test_unified_login_automatic_role_detection_and_no_frontend_role_toggle(self) -> None:
        client = app.app.test_client()
        reg = client.post(
            "/api/register",
            json={
                "full_name": "Member One",
                "email": "member1@example.com",
                "password": "MemberPass!2026",
                "confirm_password": "MemberPass!2026",
            },
        )
        self.assertEqual(reg.status_code, 201)

        # Empty credentials -> 400
        self.assertEqual(client.post("/api/login", json={"email": "", "password": ""}).status_code, 400)

        # Unknown email & invalid password -> identical generic 401 message
        unknown = client.post("/api/login", json={"email": "missing@example.com", "password": "MemberPass!2026"})
        wrong_pw = client.post("/api/login", json={"email": "member1@example.com", "password": "WrongPassword!9"})
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(wrong_pw.status_code, 401)
        self.assertEqual(unknown.get_json()["error"], wrong_pw.get_json()["error"])

        # Valid member login (even if frontend tries to pass role="admin", backend enforces DB role)
        member_login = client.post(
            "/api/login",
            json={"email": "member1@example.com", "password": "MemberPass!2026", "role": "admin"},
        )
        self.assertEqual(member_login.status_code, 200)
        self.assertEqual(member_login.get_json()["user"]["role"], "user")
        self.assertEqual(member_login.get_json()["redirect_to"], "/dashboard")

        # Valid admin login via exact same endpoint
        admin_client = app.app.test_client()
        admin_login = admin_client.post(
            "/api/login",
            json={"email": "admin@loanai.com", "password": "AdminPass!2026"},
        )
        self.assertEqual(admin_login.status_code, 200)
        self.assertEqual(admin_login.get_json()["user"]["role"], "admin")
        self.assertEqual(admin_login.get_json()["redirect_to"], "/admin")

        # Verify unified login UI source has no separate User Login / Admin Login / guest bypass
        main_jsx = (app.BASE_DIR / "frontend" / "src" / "main.jsx").read_text(encoding="utf-8")
        self.assertNotIn("User Login", main_jsx)
        self.assertNotIn("Admin Login", main_jsx)
        self.assertNotIn("Continue as Guest", main_jsx)
        self.assertNotIn("admin-login", main_jsx)

    # ── C. Authorization, Ownership, Session Invalidation & CSRF Tests ─────────
    def test_authorization_csrf_and_session_invalidation(self) -> None:
        anon = app.app.test_client()
        for method, path in (
            ("GET", "/api/profile"),
            ("GET", "/api/history"),
            ("GET", "/api/admin/stats"),
            ("GET", "/api/admin/users"),
            ("POST", "/api/predict"),
        ):
            res = getattr(anon, method.lower())(path, json={})
            self.assertEqual(res.status_code, 401, f"Expected 401 for {method} {path}")

        member_a, _, csrf_a = self._register_and_login("member.a@example.com", "MemberPass!2026", "Member A")
        member_b, _, csrf_b = self._register_and_login("member.b@example.com", "MemberPass!2026", "Member B")

        # Member blocked from admin endpoints
        self.assertEqual(member_a.get("/api/admin/stats").status_code, 403)
        self.assertEqual(member_a.get("/api/admin/users").status_code, 403)
        self.assertEqual(member_a.get("/api/model-insights").status_code, 403)
        self.assertEqual(member_a.delete("/api/admin/users/1", headers={"X-CSRF-Token": csrf_a}).status_code, 403)

        # Missing or invalid CSRF on authenticated mutation blocked with 403
        self.assertEqual(member_a.put("/api/profile", json={"full_name": "No Csrf"}).status_code, 403)
        self.assertEqual(
            member_a.put("/api/profile", json={"full_name": "Bad Csrf"}, headers={"X-CSRF-Token": "wrong"}).status_code,
            403,
        )

        # Member cannot modify their role
        self.assertEqual(
            member_a.put("/api/profile", json={"role": "admin"}, headers={"X-CSRF-Token": csrf_a}).status_code,
            403,
        )

        # Cross-member loan isolation
        pred = member_a.post(
            "/api/predict",
            json={
                "age": 30,
                "income": 75000,
                "credit_score": 760,
                "employment_status": "salaried",
                "company_name": "Acme Corp",
                "work_experience": 5,
                "loan_amount": 1500000,
                "existing_loans": 0,
                "loan_type": "Home Loan",
                "previous_loan": "No",
                "loan_tenure_months": 180,
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        self.assertEqual(pred.status_code, 200)
        loan_id = pred.get_json()["id"]
        self.assertEqual(member_b.get(f"/api/loans/{loan_id}").status_code, 403)
        self.assertEqual(
            member_b.patch(f"/api/loans/{loan_id}", json={"review_notes": "x"}, headers={"X-CSRF-Token": csrf_b}).status_code,
            403,
        )

        # Logout invalidates DB-backed session
        logout_resp = member_a.post("/api/logout", json={}, headers={"X-CSRF-Token": csrf_a})
        self.assertEqual(logout_resp.status_code, 200)
        self.assertEqual(member_a.get("/api/profile").status_code, 401)

    # ── D. Profile Tests ───────────────────────────────────────────────────────
    def test_profile_updates_validation_and_email_change_verification(self) -> None:
        client, _, csrf = self._register_and_login("profile.user@example.com", "MemberPass!2026", "Profile User")

        get_res = client.get("/api/profile")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.get_json()["profile"]["email"], "profile.user@example.com")

        # Update valid personal + banking info
        upd = client.put(
            "/api/profile",
            json={
                "full_name": "Bhargav K Updated",
                "age": 29,
                "date_of_birth": "1997-04-12",
                "bank_name": "HDFC Bank",
                "account_holder_name": "Bhargav K",
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(upd.status_code, 200, upd.get_json())
        prof = upd.get_json()["profile"]
        self.assertEqual(prof["full_name"], "Bhargav K Updated")
        self.assertEqual(prof["age"], 29)
        self.assertEqual(prof["date_of_birth"], "1997-04-12")
        self.assertEqual(prof["bank_name"], "HDFC Bank")
        self.assertEqual(prof["account_holder_name"], "Bhargav K")

        # Persists in PostgreSQL
        re_read = client.get("/api/profile").get_json()["profile"]
        self.assertEqual(re_read["bank_name"], "HDFC Bank")
        self.assertEqual(re_read["age"], 29)

        # Reject invalid profile inputs, role modification, and sensitive banking secrets
        self.assertEqual(
            client.put("/api/profile", json={"age": 14}, headers={"X-CSRF-Token": csrf}).status_code,
            400,
        )
        self.assertEqual(
            client.put("/api/profile", json={"date_of_birth": "bad-date"}, headers={"X-CSRF-Token": csrf}).status_code,
            400,
        )
        self.assertEqual(
            client.put("/api/profile", json={"pin": "1234", "bank_name": "SBI"}, headers={"X-CSRF-Token": csrf}).status_code,
            400,
        )
        self.assertEqual(
            client.put("/api/profile", json={"role": "admin"}, headers={"X-CSRF-Token": csrf}).status_code,
            403,
        )
        self.assertEqual(
            client.put("/api/profile", json={"email": "hacked@example.com"}, headers={"X-CSRF-Token": csrf}).status_code,
            400,
        )

        # Verified email change flow
        req_email = client.post(
            "/api/profile/request-email-change",
            json={"current_password": "MemberPass!2026", "new_email": "profile.new@example.com"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(req_email.status_code, 200)
        raw_token = secrets.token_urlsafe(24)
        with app.db() as conn:
            conn.execute(
                "UPDATE email_change_requests SET token_hash = %s WHERE new_email = 'profile.new@example.com' AND verified_at IS NULL",
                (app.hash_token(raw_token),),
            )
        verify_email = client.post(
            "/api/profile/verify-email-change",
            json={"token": raw_token},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(verify_email.status_code, 200)
        self.assertEqual(verify_email.get_json()["profile"]["email"], "profile.new@example.com")

    # ── E. Password Reset & Rate Limiting Tests ────────────────────────────────
    def test_password_reset_token_lifecycle_session_invalidation_and_rate_limiting(self) -> None:
        client, user, csrf = self._register_and_login("reset.user@example.com", "OldPass!2026", "Reset User")

        # Request reset for both existing and unknown email -> generic response, no token leaked
        for email in ("reset.user@example.com", "nonexistent@example.com"):
            req = client.post("/api/forgot-password", json={"email": email})
            self.assertEqual(req.status_code, 200)
            self.assertNotIn("token", "".join(str(k) for k in req.get_json().keys()))

        # Invalid token rejected
        self.assertEqual(
            client.post(
                "/api/reset-password",
                json={"token": "invalid-token", "new_password": "NewPass!2026", "confirm_password": "NewPass!2026"},
            ).status_code,
            400,
        )

        # Expired token rejected
        expired_raw = secrets.token_urlsafe(32)
        with app.db() as conn:
            conn.execute(
                "INSERT INTO password_reset_tokens(user_id, token_hash, expires_at) VALUES(%s, %s, %s)",
                (user["id"], app.hash_token(expired_raw), datetime.now(timezone.utc) - timedelta(minutes=5)),
            )
        self.assertEqual(
            client.post(
                "/api/reset-password",
                json={"token": expired_raw, "new_password": "NewPass!2026", "confirm_password": "NewPass!2026"},
            ).status_code,
            400,
        )

        # Valid single-use token succeeds, invalidates existing session, and cannot be reused
        valid_raw = secrets.token_urlsafe(32)
        with app.db() as conn:
            conn.execute(
                "INSERT INTO password_reset_tokens(user_id, token_hash, expires_at) VALUES(%s, %s, %s)",
                (user["id"], app.hash_token(valid_raw), datetime.now(timezone.utc) + timedelta(minutes=20)),
            )
        reset_ok = client.post(
            "/api/reset-password",
            json={"token": valid_raw, "new_password": "NewPass!2026", "confirm_password": "NewPass!2026"},
        )
        self.assertEqual(reset_ok.status_code, 200)

        # Old session invalidated
        self.assertEqual(client.get("/api/profile").status_code, 401)
        # Reuse fails
        self.assertEqual(
            client.post(
                "/api/reset-password",
                json={"token": valid_raw, "new_password": "AnotherPass!2026", "confirm_password": "AnotherPass!2026"},
            ).status_code,
            400,
        )
        # Old password stops working, new password works
        self.assertEqual(
            client.post("/api/login", json={"email": "reset.user@example.com", "password": "OldPass!2026"}).status_code,
            401,
        )
        new_login = client.post("/api/login", json={"email": "reset.user@example.com", "password": "NewPass!2026"})
        self.assertEqual(new_login.status_code, 200)

        # Rate limiting on forgot-password
        app.reset_rate_limits()
        for _ in range(5):
            r = client.post("/api/forgot-password", json={"email": "reset.user@example.com"})
            self.assertEqual(r.status_code, 200)
        limited = client.post("/api/forgot-password", json={"email": "reset.user@example.com"})
        self.assertEqual(limited.status_code, 429)

    # ── F. Recovery Question Tests ─────────────────────────────────────────────
    def test_recovery_questions_hashing_normalization_and_lockout(self) -> None:
        client, user, csrf = self._register_and_login("rec.user@example.com", "MemberPass!2026", "Rec User")

        # Require >= 3 questions and valid current password
        too_few = client.put(
            "/api/profile/recovery-questions",
            json={
                "current_password": "MemberPass!2026",
                "questions": [{"question_key": "favourite_colour", "answer": "Blue"}],
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(too_few.status_code, 400)

        wrong_pw = client.put(
            "/api/profile/recovery-questions",
            json={
                "current_password": "WrongPassword!9",
                "questions": [
                    {"question_key": "favourite_colour", "answer": "Navy Blue"},
                    {"question_key": "favourite_celebrity", "answer": "A. R. Rahman"},
                    {"question_key": "favourite_movie", "answer": "Interstellar"},
                ],
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(wrong_pw.status_code, 401)

        # Save 3 recovery questions
        saved = client.put(
            "/api/profile/recovery-questions",
            json={
                "current_password": "MemberPass!2026",
                "questions": [
                    {"question_key": "favourite_colour", "answer": "Navy Blue"},
                    {"question_key": "favourite_celebrity", "answer": "A. R. Rahman"},
                    {"question_key": "favourite_movie", "answer": "Interstellar"},
                ],
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(saved.status_code, 200)

        # Answers are hashed in DB and never returned by API
        with app.db() as conn:
            rows = conn.execute("SELECT answer_hash FROM user_recovery_questions WHERE user_id=%s", (user["id"],)).fetchall()
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertTrue(row["answer_hash"].startswith(("$2b$", "$2a$", "$2y$")))
        listed = client.get("/api/profile/recovery-questions").get_json()
        self.assertEqual(listed["count"], 3)
        self.assertNotIn("answer_hash", str(listed))
        self.assertNotIn("Interstellar", str(listed))

        # Verify normalized answers (extra whitespace & different casing)
        ok_verify = client.post(
            "/api/recovery-questions/verify",
            json={
                "answers": {
                    "favourite_colour": "  navy   blue ",
                    "favourite_celebrity": "a. r. rahman",
                    "favourite_movie": "INTERSTELLAR",
                }
            },
        )
        self.assertEqual(ok_verify.status_code, 200)
        self.assertTrue(ok_verify.get_json()["verified"])

        # Incorrect answers fail generically and trigger lockout after 5 attempts
        for attempt in range(4):
            bad = client.post(
                "/api/recovery-questions/verify",
                json={
                    "answers": {
                        "favourite_colour": "Navy Blue",
                        "favourite_celebrity": "A. R. Rahman",
                        "favourite_movie": "Wrong Movie",
                    }
                },
            )
            self.assertEqual(bad.status_code, 401, f"Expected 401 on attempt {attempt + 1}")
            self.assertNotIn("favourite_movie", bad.get_json()["error"])

        locked = client.post(
            "/api/recovery-questions/verify",
            json={
                "answers": {
                    "favourite_colour": "Navy Blue",
                    "favourite_celebrity": "A. R. Rahman",
                    "favourite_movie": "Wrong Movie",
                }
            },
        )
        self.assertEqual(locked.status_code, 429)

    # ── G. Full End-to-End Integration Workflow ────────────────────────────────
    def test_full_end_to_end_member_and_admin_workflow(self) -> None:
        # 1. Register -> Login -> Dashboard -> Profile Update -> Loan Prediction -> Result -> Logout
        m_client, _, m_csrf = self._register_and_login("e2e.member@example.com", "MemberPass!2026", "E2E Member")
        self.assertEqual(m_client.get("/api/history").get_json()["stats"]["total"], 0)

        upd_prof = m_client.put(
            "/api/profile",
            json={"full_name": "E2E Verified Member", "age": 32, "bank_name": "ICICI Bank"},
            headers={"X-CSRF-Token": m_csrf},
        )
        self.assertEqual(upd_prof.status_code, 200)

        pred = m_client.post(
            "/api/predict",
            json={
                "age": 32,
                "income": 90000,
                "credit_score": 780,
                "employment_status": "salaried",
                "company_name": "Tech Corp",
                "work_experience": 6,
                "loan_amount": 1800000,
                "existing_loans": 0,
                "loan_type": "Home Loan",
                "previous_loan": "No",
                "loan_tenure_months": 240,
            },
            headers={"X-CSRF-Token": m_csrf},
        )
        self.assertEqual(pred.status_code, 200)
        loan_id = pred.get_json()["id"]
        self.assertEqual(m_client.get(f"/api/loans/{loan_id}").status_code, 200)
        self.assertEqual(m_client.get("/api/admin/stats").status_code, 403)
        self.assertEqual(m_client.post("/api/logout", json={}, headers={"X-CSRF-Token": m_csrf}).status_code, 200)

        # 2. Admin login -> Admin Dashboard & Users -> View & Review Member Loan
        a_client = app.app.test_client()
        a_login = a_client.post("/api/login", json={"email": "admin@loanai.com", "password": "AdminPass!2026"})
        self.assertEqual(a_login.status_code, 200)
        a_csrf = a_login.get_json()["csrf_token"]

        stats = a_client.get("/api/admin/stats").get_json()
        self.assertTrue(any(item["id"] == loan_id for item in stats["applications"]))
        users = a_client.get("/api/admin/users").get_json()["users"]
        member_row = next(u for u in users if u["email"] == "e2e.member@example.com")
        self.assertEqual(member_row["bank_name"], "ICICI Bank")
        self.assertEqual(member_row["age"], 32)
        # Admin cannot submit member loan predictions
        self.assertEqual(a_client.post("/api/predict", json={}, headers={"X-CSRF-Token": a_csrf}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
