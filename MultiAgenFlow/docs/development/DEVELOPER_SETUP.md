# Developer Setup Guide

## Prerequisites

- **Python**: 3.12+ (tested on 3.13.5)
- **Node.js**: 20+ / 22+ (tested on v25.5.0, npm 11.20.0)
- **Docker Desktop / Docker Engine**: Compose v2+

---

## 1. Environment Configuration

```bash
cp .env.example .env
```

Replace placeholder secrets (`JWT_SECRET_KEY`, `CREDENTIALS_ENCRYPTION_KEY`, database passwords) before any shared or staging deployment.

---

## 2. Option A: Full Stack via Docker Compose

```bash
docker compose up --build -d
docker compose exec backend alembic upgrade head
```

Endpoints via Nginx gateway (`http://localhost`):
- **Frontend UI**: `http://localhost/`
- **Backend OpenAPI Docs**: `http://localhost/docs`
- **Prometheus**: `http://localhost:9090`
- **Grafana**: `http://localhost:3001`
- **MinIO Console**: `http://localhost:9001`

---

## 3. Option B: Local Development (Without Docker Daemon)

### Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

---

## 4. Running Automated Tests

```bash
# Backend unit, auth, RBAC, observability, and migration tests
cd backend && .venv\Scripts\python.exe -m pytest -v

# Frontend component & shell tests + production build check
cd frontend && npm test && npm run build
```
