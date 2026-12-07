# Underwriting Logic & Financial Engine — SmartLoan AI

The underwriting pipeline enforces quantitative repayment affordability alongside Random Forest scoring and consistency rules. All thresholds below are defined in [risk_engine.py](../risk_engine.py) and [underwriting_engine.py](../underwriting_engine.py).

---

## 1. Eligible Monthly Income

```python
eligible_income = round(max(declared_income, 0.0) + max(rental_income, 0.0), 2)
```

Implemented in one shared helper (`risk_engine.calculate_eligible_monthly_income`) and used consistently across `risk_engine.py`, `app.py`, and `underwriting_engine.py`.

---

## 2. Interest Rate Pricing & Loan Products

Base annual interest rates (`LOAN_TYPE_BASE_RATES` in `risk_engine.py`):

| Loan Type | Base Rate | Risk Weight |
|---|---:|---:|
| `Home Loan` | `8.60%` | `0.88` |
| `Education Loan` | `8.90%` | `0.95` |
| `Vehicle Loan` | `9.40%` | `1.00` |
| `Personal Loan` | `13.75%` | `1.18` |

`interest_rate_for_profile` adjusts the base rate using credit score (`-0.70%` for `>= 780`, `-0.35%` for `>= 720`, `+0.65%` for `< 680`, `+1.35%` for `< 620`), DTI (`+0.45%` if `> 0.45`, `+1.10%` if `> 0.60`), previous loan presence (`+0.15%`), and income stability (`+0.85%` if `< 0.50`, `+0.35%` if `< 0.70`), floored at `7.50%`.

---

## 3. Financial Calculations

### A. Equated Monthly Instalment (EMI)
$$
\text{EMI} = \frac{P \cdot r \cdot (1 + r)^n}{(1 + r)^n - 1}
$$
where $P$ is principal (`loan_amount`), $r = \frac{\text{annual\_rate}}{12 \times 100}$, and $n$ is `loan_tenure` in months (`12..360`).

### B. Primary Affordability Ratios
- **EMI-to-Income Ratio:** $\text{emi\_ratio} = \frac{\text{monthly\_emi}}{\text{effective\_income}}$
- **Debt-to-Income Ratio (DTI):** $\text{debt\_to\_income} = \frac{\text{existing\_loans} + \text{monthly\_emi}}{\text{effective\_income}}$
- **Disposable Income:** $\text{disposable\_income} = \text{effective\_income} - \text{existing\_loans} - \text{monthly\_emi}$
- **Annual Income:** $\text{annual\_income} = \text{effective\_income} \times 12$
- **Annualized Loan-to-Income (LTI):** $\text{loan\_to\_annual\_income} = \frac{\text{loan\_amount}}{\text{annual\_income}}$

---

## 4. Configured Policy Thresholds (`underwriting_engine.py`)

### Primary Affordability Guardrails (Hard Rejections)
- **Pre-model guard (`app.py`):**
  - `existing_loans > effective_income` → `Rejected`
  - `monthly_emi > effective_income * 0.50` → `Rejected`
  - `loan_amount >= 1,500,000` with `loan_tenure <= 24` → `Rejected`
  - `loan_amount >= 800,000` with `loan_tenure <= 12` → `Rejected`
- **Financial Engine (`underwriting_engine.py`):**
  - `MAX_EMI_TO_INCOME_RATIO = 0.50` (`emi_ratio > 0.50` → `hard_reject = True`, `+35` pts)
  - `MAX_DTI_HARD_LIMIT = 0.65` (`dti > 0.65` → `hard_reject = True`, `+32` pts)
  - `disposable_income < 0` → `hard_reject = True`, `+30` pts

### Annualized Loan-to-Income Policy (Risk Factor Only — Not Standalone Hard Reject)
- `LTI_ANNUAL_COMFORTABLE = 3.0`: `<= 3.0×` annual income → positive indicator (`0` penalty pts)
- `3.0× < lti_annual <= 4.5×` (`LTI_ANNUAL_MODERATE`): `+4` pts
- `4.5× < lti_annual <= 6.0×` (`LTI_ANNUAL_ELEVATED`): `+10` pts + risk factor
- `lti_annual > 6.0×`: `+18` pts + risk factor

### Consistency Engine Thresholds (`_consistency_engine`)
- `existing_loans >= effective_income` → `"impossible"` (`hard_reject = True`, `+35` pts)
- `monthly_emi >= effective_income` → `"impossible"` (`hard_reject = True`, `+40` pts); `> 0.60 * effective_income` → `"review"` (`+22` pts)
- `loan_amount > annual_income * 10` (`LTI_ANNUAL_EXTREME_THRESHOLD = 10.0`) → `"impossible"` (`hard_reject = True`, `+40` pts)
- `loan_amount > annual_income * 6` (`LTI_ANNUAL_REVIEW_THRESHOLD = 6.0`) → `"review"` (`manual_review = True`, `+18` pts)
- Employment-specific checks:
  - **Salaried:** `work_experience > (age - 18)` (`impossible`, `+35`), employment start age `< 16` (`review`, `+18`), `work_experience < 1` with `income > 80,000` (`review`, `+12`), and age-band salary validation (`SALARY_BANDS` for ages `20–55`).
  - **Business:** business start age `< 16` (`impossible`, `+35`), `< 6m` with `income > 200,000` (`review`, `+20`), `< 1y` with `income > 100,000` (`review`, `+14`), and maturity bands.
  - **Student:** unusual internship/freelance/part-time income thresholds, `income > 200,000` (`review`, `+28`), unsponsored non-earning student (`manual_review`).
  - **Unemployed:** missing/vague income source with high income (`review`), `income >= 100,000` without liquid assets or rental coverage (`review`), zero base + `income < monthly_emi` (`impossible`, `+40`).

---

## 5. Composite Risk Score & Final Decision Rules

$$
\text{risk\_score} = \text{clamp}\left(\text{round}\left((1 - p_{\text{ml}}) \times 40 + \text{rule\_pts} + \text{financial\_pts} + \text{consistency\_pts} + \max(0, \text{stability\_pts})\right),\ 0,\ 100\right)
$$
$$
p_{\text{adj}} = \text{clamp}\left(p_{\text{ml}} - \frac{\text{total\_penalty}}{130},\ 0.01,\ 0.99\right), \quad \text{prob\_pct} = \text{round}(p_{\text{adj}} \times 100, 1)
$$

Decision precedence in `underwriting_engine.evaluate`:

1. **`hard_reject == True`** → **`Rejected`** (`risk_category = "High Risk"`)
2. **`manual_review == True` or `consistency_points >= 30`** → **`Manual Approval`** (`risk_category = "Manual Review"`)
3. **`45.0 <= prob_pct <= 55.0`** (borderline `49–51` / `50–50` band) → **`Manual Approval`**
4. **`prob_pct > 55.0` and `risk_score < 65`** → **`Approved`**
5. **`prob_pct > 55.0` and `risk_score >= 65`** → **`Manual Approval`**
6. **Otherwise (`prob_pct < 45.0`)** → **`Rejected`**

`risk_category` is assigned separately (`< 35`: `Low Risk`, `< 68`: `Medium Risk`, `>= 68`: `High Risk`, or `Manual Review` when flagged).
