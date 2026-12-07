# Contributing to SmartLoan AI

Thank you for contributing to the **Loan Approval Prediction System (SmartLoan AI)**.

## Development Workflow

1. Fork or branch from `main`:
   ```bash
   git checkout -b feat/your-change
   ```
2. Set up your local Python virtual environment and Node environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cd frontend && npm install && cd ..
   ```
3. Copy `.env.example` to `.env` for local configuration. Never commit `.env`, real secrets, or local SQLite databases (`loan.db`).

## Coding & Underwriting Standards

- **Do not bypass validation or force approvals:** Keep underwriting thresholds configurable in `underwriting_engine.py` and `risk_engine.py`.
- **Preserve ML feature schema:** `model_latest.pkl` expects the exact 17 ordered `MODEL_FEATURES`. Never alter feature order or scaling without retraining via `train_model.py`.
- **Input & security hygiene:** Validate finite numbers (`math.isfinite`), avoid logging PII or applicant financial values, and never introduce hardcoded fallback secrets.
- **Frontend builds:** When updating `frontend/src/`, verify `npm run build` completes cleanly inside `frontend/`.

## Verification Before Opening a Pull Request

Run the full automated regression and security test suite with warnings treated as errors:

```bash
PYTHONPATH=. python3 -W error::ResourceWarning -W error::UserWarning -m unittest discover -s tests -v
```

All tests must pass before submitting changes.
