# DocuMind — AI-Powered Enterprise Knowledge Management Platform

DocuMind is a multi-tenant enterprise knowledge management platform built as a modular monolith with Next.js 15, FastAPI, PostgreSQL 16 (`pgvector >= 0.8.0`), Redis/Celery, and MinIO/S3.

## Core Product Principle

**Every AI-generated answer must be traceable to an authorized source document and its exact version.**

## Repository Layout

```text
documind/
├── apps/
│   ├── api/        # FastAPI modular monolith + Alembic migrations + Celery workers
│   └── web/        # Next.js 15 App Router + TypeScript + Tailwind CSS + shadcn/ui
├── docs/
│   ├── adr/        # Architecture Decision Records (ADR-001 to ADR-014)
│   └── architecture/
├── infra/          # Docker init scripts, observability, deployment manifests
├── scripts/        # Development & operational utilities
└── .github/        # CI workflows and PR/issue templates
```

## Quick Start (Local Docker Infrastructure)

1. Copy environment variables:
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL (`pgvector >= 0.8.0`), Redis, and MinIO:
   ```bash
   docker compose up -d postgres redis minio minio-init
   ```
3. Run database migrations:
   ```bash
   make db-upgrade
   ```
4. Start backend API and frontend dev server:
   ```bash
   make api-dev
   make web-dev
   ```

## Engineering & Testing Commands

- `make lint` — Run backend (`ruff`, `mypy`) and frontend (`eslint`, `tsc`) checks.
- `make test-unit` — Run fast deterministic unit tests (API + Web).
- `make test-integration` — Run PostgreSQL/Redis/MinIO-backed integration tests.

## API Documentation & Health Probes

- Interactive OpenAPI docs: `http://localhost:8000/api/v1/docs`
- Liveness probe: `GET /health/live`
- Readiness probe: `GET /health/ready`

## Security & Multi-Tenant Worker Notes

- All API tenant queries run inside explicit transactions with `set_tenant_context(session, org_id)` and `FORCE ROW LEVEL SECURITY`.
- Background outbox relay workers (`documind.outbox.relay_sweep`) claim batches across tenants and bind `set_tenant_context` per dispatched event.
