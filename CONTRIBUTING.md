# Contributing to DocuMind

Thank you for contributing to DocuMind. Please follow the guidelines below so changes stay consistent, secure, and easy to review.

## Branch & Commit Conventions

- Branch off `main` using a descriptive prefix: `feat/`, `fix/`, `sec/`, `perf/`, `refactor/`, `a11y/`, `test/`, `docs/`, or `chore/`.
- Use Conventional Commits (for example, `feat(api): add ...`, `fix(web): resolve ...`).
- Keep pull requests focused on a single logical change and fill out `.github/PULL_REQUEST_TEMPLATE.md`.

## Local Verification

Run lint, type checks, and unit tests before opening a pull request:

```bash
# Backend (apps/api)
make lint
make test-unit

# Frontend (apps/web)
cd apps/web
npm run lint
npm run typecheck
npm test -- --run
```

## Tenant Isolation & RLS Checklist

When adding or modifying API endpoints, database models, or background tasks:

1. Scope queries by `organization_id` and execute within `tenant_transaction` / `get_db_session` with tenant context set.
2. Ensure new tenant-scoped PostgreSQL tables enable `FORCE ROW LEVEL SECURITY` in Alembic migrations.
3. Verify `X-Organization-ID` validation, RBAC permission checks, and audit event emission for state-changing actions.
4. Never bypass `auth_epoch` / `perm_epoch` token revocation checks.
