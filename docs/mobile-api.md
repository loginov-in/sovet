# SOVET Mobile API v1

The Android API stays off unless `MOBILE_AUTH_REDIRECT_URI` is set. Do not enable it on the production deployment before an end-to-end test of the signed Android client using a separate staging workspace and synthetic data.

## Server and Android setup

- Use HTTPS and the same trusted-proxy settings as SOVET web. Apply the Alembic migration before enabling the API.
- Configure exactly one first-party callback, e.g. `MOBILE_AUTH_REDIRECT_URI=https://sovet-test.example.org/mobile/callback`. Use the real approved test host, not this placeholder.
- Verify that callback with Android App Links: the host must serve `/.well-known/assetlinks.json` for the real Android package and signing certificate. A debug signing certificate must not be approved on the production domain. Without verification the web callback only displays fallback instructions.
- Use [AppAuth for Android](https://github.com/openid/AppAuth-Android) with Authorization Code + S256 PKCE in the external browser per [RFC 8252](https://www.rfc-editor.org/rfc/rfc8252.html). Confirm the configured host, App Link, and state. No client secret goes into an APK.
- Keep request bodies, authorization headers and callback queries out of proxy/access logs. Do not pass an access token in a URL. Use no-store UI handling and protect any persisted access token with Android Keystore; never store the SOVET password.
- API exposes information already available to an authenticated member, not the public guest intake, attendance export, another person's tasks, or administrator access.

## Authentication

1. Browser GET `/mobile/authorize`: `client_id=sovet-android`, `response_type=code`, exact configured `redirect_uri`, `state` (random URL-safe string, 16–128 chars), `scope=mobile`, `code_challenge` (43 URL-safe base64 characters), `code_challenge_method=S256`.
2. Existing SOVET ID web login and MFA if enabled. A CSRF-protected confirmation page completes the request.
3. POST form `/mobile/token`: `grant_type=authorization_code`, `client_id=sovet-android`, `code`, exact `redirect_uri`, `code_verifier`. The two-minute code is consumed once. The result is a bearer access token with a one-hour lifetime; no refresh token in this version. The device starts authorization again on 401.
4. Requests to all API paths require `Authorization: Bearer <access_token>`. SOVET browser cookies alone do not authorize any API request. Logout from the app uses the session deletion below. A SOVET ID session-version reset invalidates existing mobile sessions.

## JSON contract

Prefix: `/api/v1/mobile`. Write requests use JSON and return the updated resource.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/me` | Own ID/display name and accessible organizations |
| DELETE | `/session` | Revoke this bearer token; returns 204 |
| GET | `/organizations/{org}/events?filter=upcoming` | Future events; `filter=mine` gives own registrations |
| GET | `/organizations/{org}/events/{event}` | Event details and own registration status |
| PUT | `/organizations/{org}/events/{event}/registration` | `{"registered":true}` to join, `false` to leave |
| GET | `/organizations/{org}/tasks?filter=open` | Assigned open tasks; `filter=done` for completed |
| GET | `/organizations/{org}/tasks/{task}` | Assigned task details |
| PUT | `/organizations/{org}/tasks/{task}/status` | `{"status":"todo"}`, `doing`, or `done` |

Collections accept `page` (one-based) and `limit` (1–50, default 20). Responses include `next_page` or null. Timestamps have a UTC offset; due dates have `YYYY-MM-DD`. The client shows Moscow time or labels a chosen local time zone explicitly. The current model has no separate event-location field: use `description`, not a guessed location.

Unauthorized request: 401. Missing or inaccessible organization/resource: 404. Attempt to change registration after its cutoff: 409 when the requested transition is unavailable under the existing web rules. Repeating an already-completed registration transition is harmless.

## Before production

Test the OAuth browser → verified app handoff, MFA, code expiry and reuse, expired/revoked access, a separate organization, concurrent registration, and behavior after restart and loss of network. Keep the online integration separate from the offline demo APK.

Configure `MOBILE_ANDROID_PACKAGE` and `MOBILE_ANDROID_CERT_SHA256` together with the callback. The backend serves the Android verification file at `/.well-known/assetlinks.json` only for that exact public callback host over HTTPS. Use the certificate of the APK installed by the tester, not a Play certificate unless distributing through Play. Use different packages and signing identities for staging and production.
