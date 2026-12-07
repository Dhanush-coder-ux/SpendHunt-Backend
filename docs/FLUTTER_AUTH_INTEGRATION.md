# Flutter Integration Guide — Authentication & User Management

This document describes how the SpendHunt / FinPilot AI Flutter client integrates with the Milestone 2 Authentication and User Management REST endpoints (`/api/v1/auth/*` and `/api/v1/users/*`).

---

## 1. Base URL & Standard Headers

- **Base URL:** `https://<host>/api/v1` (Local Nginx: `http://localhost:80/api/v1` or `http://10.0.2.2:80/api/v1` on Android Emulator)
- **Headers:**
  - `Content-Type: application/json`
  - `Accept: application/json`
  - `Authorization: Bearer <access_token>` (required on all protected endpoints)
  - `X-Request-ID: <uuid>` (optional client trace ID echoed back in all responses & errors)

---

## 2. Response & Error Envelopes

### Success Envelope (`APIResponse<T>`)

```json
{
  "success": true,
  "data": { ... },
  "message": "Optional human-readable status message",
  "request_id": "5b5c341e-..."
}
```

### Error Envelope (`ErrorResponse`)

```json
{
  "success": false,
  "error": {
    "code": "invalid_credentials",
    "message": "Invalid email or password.",
    "details": null,
    "request_id": "5b5c341e-...",
    "timestamp": "2026-12-05T13:55:00Z"
  }
}
```

| HTTP Status | Common Error Codes | Recommended Flutter Action |
| :--- | :--- | :--- |
| `401` | `token_expired` | Silently call `POST /auth/refresh` once; retry original request |
| `401` | `refresh_token_reused`, `session_revoked`, `invalid_token` | Clear secure token storage and route user to `/sign-in` |
| `401` | `invalid_credentials` | Display inline error on Sign-In screen |
| `409` | `email_already_registered` | Prompt user to sign in or reset password |
| `422` | `request_validation_error` | Render field validation errors from `error.details` |
| `423` | `account_locked` | Show 15-minute lockout warning or password-reset option |
| `429` | `rate_limit_exceeded` | Show cooldown feedback before retrying |

---

## 3. Authentication & Token Refresh Flow

1. **Register (`POST /auth/register`):**
   - Triggered from `RegisterScreen`.
   - Request body:
     ```json
     {
       "email": "dhanush.kumar@example.com",
       "password": "StrongPassword123",
       "full_name": "Dhanush Kumar",
       "preferred_currency": "INR",
       "timezone": "Asia/Kolkata",
       "language": "en-IN"
     }
     ```
   - Returns `201 Created` with `{ "user": {...}, "tokens": { "access_token", "refresh_token", "token_type": "bearer", "expires_in": 900, "session_id" } }`.
2. **Sign In (`POST /auth/login`):**
   - Triggered from `SignInScreen`.
   - Request body: `{ "email": "...", "password": "...", "device_name": "Android / Pixel" }`.
   - Persist `access_token` and `refresh_token` in encrypted platform storage (`flutter_secure_storage`), **not** plain `SharedPreferences`.
3. **Token Refresh (`POST /auth/refresh`):**
   - Access tokens expire in `15 minutes` (`expires_in: 900`).
   - Intercept `401` (`token_expired`) with a **single-flight mutex** in your HTTP client (e.g., Dio `QueuedInterceptor`) so concurrent API calls do **not** send the same `refresh_token` simultaneously!
   - **Important:** Refresh tokens are single-use and rotated on every `/auth/refresh` call. Always overwrite both stored `access_token` and `refresh_token` with the new pair returned. Submitting an already-rotated `refresh_token` triggers reuse detection (`401 refresh_token_reused`) and revokes the entire session family.
4. **Session Revocation & Logout:**
   - Single-device logout: `POST /auth/logout` (with Bearer header). Immediately invalidates the active `session_id` so the access token cannot be reused.
   - All-device logout: `POST /auth/logout-all`.
   - View devices: `GET /users/sessions` (uses `is_current: true` to highlight current device).
   - Revoke another device: `DELETE /users/sessions/{session_id}`.

---

## 4. Mapping Backend Payloads to Flutter `UserProfile`

In Flutter (`lib/core/models/user_profile.dart`), `UserProfile` combines profile and preference fields. Map them from `GET /api/v1/users/profile` and `GET /api/v1/users/preferences`:

| Flutter `UserProfile` Field | Backend Source Endpoint | Backend JSON Key |
| :--- | :--- | :--- |
| `name` | `/users/profile` | `full_name` |
| `email` | `/users/profile` | `email` |
| `avatarUrl` | `/users/profile` | `profile_image_url` |
| `monthlyIncome` | `/users/profile` | `monthly_income` (parse decimal string safely via `double.tryParse` or decimal package) |
| `primaryGoal` | `/users/profile` | `primary_goal` |
| `budgetingStyle` | `/users/profile` | `budgeting_style` |
| `currency` | `/users/preferences` | `preferred_currency` (`"INR"` default) |
| `biometricEnabled` | `/users/preferences` | `biometric_enabled` |
| `notificationsEnabled` | `/users/preferences` | `notifications_enabled` |
| `hideBalance` | `/users/preferences` | `hide_balance` |
| `isDarkMode` | `/users/preferences` | `is_dark_mode` |

- Profile updates (`PATCH /api/v1/users/profile`) and preference updates (`PATCH /api/v1/users/preferences`) support partial JSON bodies—send only changed fields.
