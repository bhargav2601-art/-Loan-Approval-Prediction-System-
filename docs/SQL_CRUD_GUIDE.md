# PostgreSQL & Psycopg CRUD Guide — SmartLoan AI

This guide maps raw PostgreSQL SQL commands to their exact `psycopg` implementations in [app.py](../app.py) and [db.py](../db.py).

---

## 1. CREATE (`INSERT INTO ... RETURNING`)

### Raw PostgreSQL SQL
```sql
INSERT INTO loans (
    user_id, income, credit_score, employment_status, loan_amount, existing_loans,
    loan_type, previous_loan, previous_loan_amount, age, monthly_emi, loan_tenure,
    interest_rate, dti_ratio, emi_to_income_ratio, credit_utilization,
    result, approval_probability, confidence_score, risk_score, risk_category,
    reasons, suggestions, fraud_flags, top_factors
) VALUES (
    3, 70000, 750, 'salaried', 2500000, 0,
    'Home Loan', 'No', 0, 30, 21210.50, 240,
    8.5, 0.303, 0.303, 0.12,
    'Approved', 72.4, 84.1, 27.6, 'Low',
    '["Strong credit profile"]', '["Maintain low DTI"]', '[]', '[]'
)
RETURNING id, created_at;
```

**What it does:** Inserts a loan application row and immediately returns the server-generated `id` and `created_at` without a second `SELECT` round-trip.

### Python (`psycopg`) Equivalent (`POST /api/predict`)
```python
with db() as conn:
    inserted = conn.execute(
        """
        INSERT INTO loans(
            user_id, income, credit_score, employment_status, loan_amount, existing_loans,
            loan_type, previous_loan, previous_loan_amount, age, monthly_emi, loan_tenure,
            interest_rate, dti_ratio, emi_to_income_ratio, credit_utilization,
            result, approval_probability, confidence_score, risk_score, risk_category,
            reasons, suggestions, fraud_flags, top_factors
        ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING id, created_at
        """,
        (user["id"], income, credit_score, ...),
    ).fetchone()
```

### Verify & Common Mistakes
- **Verify:** `SELECT id, user_id, loan_amount, result, created_at FROM loans ORDER BY id DESC LIMIT 5;`
- **Common errors:**
  - `UniqueViolation` (`23505`): Inserting a duplicate `users.email` (handled as HTTP `409` in `/api/register`).
  - `ForeignKeyViolation` (`23503`): Inserting a `loans.user_id` that does not exist in `users(id)`.
  - **SQL injection mistake:** Never use f-strings for user values; always pass parameterized `%s` tuples.

---

## 2. READ (`SELECT`, `WHERE`, `ORDER BY`, `LIMIT`, `JOIN`, `GROUP BY`)

### Raw PostgreSQL SQL
```sql
-- Filtered, sorted, paginated customer history
SELECT id, loan_amount, result, risk_score, created_at
FROM loans
WHERE user_id = 3 AND deleted_at IS NULL AND result = 'Approved'
ORDER BY created_at DESC, id DESC
LIMIT 10 OFFSET 0;

-- Admin portfolio JOIN
SELECT l.id, l.loan_amount, l.result, u.email, u.name
FROM loans l
LEFT JOIN users u ON u.id = l.user_id
WHERE l.deleted_at IS NULL
ORDER BY l.created_at DESC;

-- Aggregate summary with GROUP BY
SELECT result AS status,
       COUNT(*) AS count,
       ROUND(AVG(risk_score)::numeric, 1) AS avg_risk,
       ROUND(AVG(loan_amount)::numeric, 2) AS avg_loan_amount
FROM loans
WHERE deleted_at IS NULL
GROUP BY result
ORDER BY count DESC;
```

### Python (`psycopg`) Equivalent (`GET /api/history`, `GET /api/loans/<id>`, `GET /api/admin/stats`)
```python
with db() as conn:
    rows = conn.execute(
        "SELECT * FROM loans WHERE user_id=%s AND deleted_at IS NULL ORDER BY created_at DESC LIMIT %s OFFSET %s",
        (user["id"], limit, offset),
    ).fetchall()
```

### Common Mistakes
- Forgetting `deleted_at IS NULL` in queries, which leaks soft-deleted records.
- Forgetting `LEFT JOIN` when `user_id` may be `NULL`, which would drop rows with `INNER JOIN`.
- Using `SELECT *` without `LIMIT` on very large tables.

---

## 3. UPDATE (`UPDATE ... SET ... WHERE` & Transactions)

### Raw PostgreSQL SQL
```sql
BEGIN;

UPDATE loans
SET result = 'Manual Approval',
    review_notes = 'Verified salary slips',
    reviewed_by = 1,
    updated_at = CURRENT_TIMESTAMP
WHERE id = 12 AND deleted_at IS NULL
RETURNING id, result, review_notes, updated_at;

COMMIT;
```

**What it does:** Atomically updates the loan status and audit fields inside a transaction (`BEGIN ... COMMIT`). If an error occurs before `COMMIT`, `ROLLBACK` reverts all changes.

### Python (`psycopg`) Equivalent (`PATCH /api/loans/<id>`)
`with db() as conn:` in [db.py](../db.py) automatically commits when the block exits cleanly and rolls back if any exception is raised:

```python
with db() as conn:
    updated = conn.execute(
        """
        UPDATE loans
        SET result = COALESCE(%s, result),
            review_notes = COALESCE(%s, review_notes),
            reviewed_by = %s,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = %s AND deleted_at IS NULL
        RETURNING *
        """,
        (next_status, next_notes, user["id"], loan_id),
    ).fetchone()
```

### Common Mistakes
- **Missing `WHERE` clause:** Running `UPDATE loans SET result = 'Approved'` without `WHERE id = %s` overwrites every row in the table!
- Updating `loan_amount` directly in SQL without recalculating `monthly_emi`, `dti_ratio`, and `risk_score` (the `PATCH /api/loans/<id>` endpoint re-runs `prediction_payload()` atomically to keep stored metrics consistent).

---

## 4. DELETE (Soft Delete, Hard Delete & Foreign Key Restrictions)

### Soft Delete vs Hard Delete

```sql
-- Soft Delete (default on DELETE /api/loans/<id>): preserves audit trail
UPDATE loans
SET deleted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
WHERE id = 12 AND deleted_at IS NULL
RETURNING id, deleted_at;

-- Restore soft-deleted record (PATCH /api/loans/<id>/restore)
UPDATE loans
SET deleted_at = NULL, updated_at = CURRENT_TIMESTAMP
WHERE id = 12;

-- Hard Delete (admin-only DELETE /api/loans/<id>?hard=true)
DELETE FROM loans WHERE id = 12 RETURNING id;
```

### Foreign Key Restriction (`ON DELETE RESTRICT`) vs Transactional Cascade

`loans.user_id` references `users(id)` with `ON DELETE RESTRICT`. Attempting to delete a user who still has loans fails safely:

```sql
-- Fails with SQLSTATE 23503 (foreign_key_violation) if user 3 has loans:
DELETE FROM users WHERE id = 3;

-- Atomic cascading delete (DELETE /api/admin/users/<id>?cascade=true):
BEGIN;
DELETE FROM loans WHERE user_id = 3;
DELETE FROM users WHERE id = 3;
COMMIT;
```

### Verify & Common Mistakes
- **Verify soft delete:** `SELECT id, deleted_at FROM loans WHERE id = 12;`
- **Common error:** `ForeignKeyViolation` (`sqlstate=23503`) when deleting a parent row in `users` while child rows exist in `loans`.
