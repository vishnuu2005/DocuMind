# Security Policy

## Reporting a Vulnerability

Please do not open public GitHub issues for security vulnerabilities. Report suspected vulnerabilities privately to the repository maintainers with reproduction steps, affected endpoints or components, and impact assessment.

## Security Architecture

DocuMind implements defense-in-depth across authentication, tenancy, and browser transport:

- **Password Hashing**: User passwords are hashed with Argon2id via `argon2-cffi`.
- **Token & Session Lifecycle**: Short-lived JWT access tokens carry `auth_epoch` and `perm_epoch` claims; rotating refresh tokens are stored hashed and bound to `auth_epoch` so password changes or revocations immediately invalidate active sessions.
- **CSRF Protection**: State-changing cookie-authenticated endpoints enforce double-submit CSRF validation (`X-CSRF-Token` matching the CSRF cookie).
- **Multi-Tenant Isolation**: Organization-scoped PostgreSQL tables enforce `FORCE ROW LEVEL SECURITY` using transaction-local session context (`app.current_organization_id`), preventing cross-tenant reads or writes even if an application query omits a filter.
