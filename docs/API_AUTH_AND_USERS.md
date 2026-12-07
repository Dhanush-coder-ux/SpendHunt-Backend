# FinPilot AI API Reference — Authentication & User Management (v1)

Base prefix: `/api/v1`

## Authentication Endpoints (`/api/v1/auth`)

| Method | Path | Auth Required | Rate Limit | Description |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/auth/register` | No | 10/min | Create user account, default profile & `INR` preferences, send verification email, return session tokens |
| `POST` | `/auth/login` | No | 10/min | Verify Argon2id password, track lockouts, create `UserSession` + token pair |
| `POST` | `/auth/refresh` | No (Refresh Token) | 30/min | Atomically rotate refresh token; detect reuse and revoke entire token family |
| `POST` | `/auth/logout` | Bearer JWT | — | Revoke current session (or specified owned refresh token session) |
| `POST` | `/auth/logout-all` | Bearer JWT | — | Revoke all active sessions and refresh tokens for the authenticated user |
| `POST` | `/auth/verify-email` | No | 15/min | Consume single-use verification token and mark user verified |
| `POST` | `/auth/resend-verification` | No | 5/min | Generic response; sends fresh token if account exists and is unverified |
| `POST` | `/auth/forgot-password` | No | 5/min | Generic non-enumerating response; sends 30m reset token if account exists |
| `POST` | `/auth/reset-password` | No | 10/min | Consume reset token, update Argon2id password hash, revoke all sessions |
| `POST` | `/auth/change-password` | Bearer JWT | 10/min | Verify current password, set new Argon2id hash, revoke sessions |
| `GET` | `/auth/me` | Bearer JWT | — | Return current authenticated user summary derived from verified JWT |

## User Management Endpoints (`/api/v1/users`)

| Method | Path | Auth Required | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/users/profile` | Bearer JWT | Get authenticated user's personal & onboarding profile |
| `PATCH` | `/users/profile` | Bearer JWT | Partially update full name, profile image URL, phone, financial goal, style, monthly income |
| `GET` | `/users/preferences` | Bearer JWT | Get currency (`INR` default), timezone (`Asia/Kolkata` default), language, appearance, notification flags |
| `PATCH` | `/users/preferences` | Bearer JWT | Partially update localization, theme, and notification preferences |
| `GET` | `/users/sessions` | Bearer JWT | List active and revoked sessions owned by the authenticated user |
| `DELETE` | `/users/sessions/{session_id}` | Bearer JWT | Revoke a user-owned session (`404` for nonexistent or cross-user session IDs) |
