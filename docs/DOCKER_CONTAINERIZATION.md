# SmartLoan Docker containerization lab

## What runs locally

- Frontend: React built with Node and served by Nginx on http://127.0.0.1:8088
- Backend: Flask served by Gunicorn on internal port 5001
- Database: PostgreSQL 16 on internal port 5432
- Nginx forwards /api/ requests to the backend.
- PostgreSQL data persists in the smartloan_pgdata Docker volume.
- This lab runs on the Mac and does not change the EC2 deployment.

## Files

- Dockerfile.backend: installs Python dependencies and starts Flask through Gunicorn.
- frontend/Dockerfile: builds React, then serves the build with Nginx.
- frontend/nginx.conf: serves the page and forwards API requests.
- db/Dockerfile: uses the PostgreSQL 16 image.
- compose.yaml: connects the three services and sets health checks.
- .dockerignore and frontend/.dockerignore: exclude unnecessary files and local secrets.

## Start and verify

Create a local .env.docker containing POSTGRES_PASSWORD and APP_SECRET.
Never commit this file.

Run:

    docker compose --env-file .env.docker up --build -d
    docker compose --env-file .env.docker ps
    curl -i http://127.0.0.1:8088/
    curl -i http://127.0.0.1:8088/api/health

Check database tables:

    docker compose --env-file .env.docker exec -T db psql -U smartloan_user -d smartloan_db -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';"

Observed result: frontend HTTP 200, API health HTTP 200, and 7 public database tables.

## Failure investigated and fixed

First attempt: the backend container exited because appuser could not create
/app/logs. Docker Compose did not start the frontend because it depended on
a healthy backend. The backend logs showed PermissionError for /app/logs.

Fix: Dockerfile.backend creates /app/logs and gives appuser ownership.
After rebuilding, the backend became healthy.

Second check: HTTP health returned 200, but PostgreSQL had 0 application
tables. Gunicorn imports app.py without running its __main__ block, where
init_db() was originally called.

Fix: the backend container runs init_db() before starting Gunicorn.
After rebuilding, PostgreSQL had 7 tables.

## Stop

    docker compose --env-file .env.docker down

Do not add -v to the stop command if you want to keep the local database data.
