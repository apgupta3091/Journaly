# Journaly mobile

Minimal Expo app for recording voice journal entries. The backend (`../backend`) does the
heavy lifting (transcription, insights, recaps). This app stays deliberately small.

- **Expo SDK 58**, TypeScript (strict), **Expo Router** (file-based routes in `src/app/`)
- **`expo-audio`** for recording and playback (`expo-av` is deprecated)

## Layout

```
src/app/_layout.tsx               bottom tabs: Record + Entries
src/app/index.tsx                 Record screen (mic permission, record/stop, timer, playback)
src/app/entries.tsx               Entries list (GET /api/v1/entries, pull-to-refresh, load more)
src/hooks/use-journal-recorder.ts recording logic, speech preset, 10-minute cap
src/hooks/use-mic-permission.ts   microphone permission state
src/hooks/use-entry-upload.ts     create entry -> presigned URL -> S3 PUT -> upload-complete
src/api/client.ts                 typed fetch client + entry types mirroring backend schemas
src/api/upload.ts                 streams the .m4a to S3 with expo-file-system's File.upload
src/auth/dev-auth.ts              DEV ONLY fake token (EXPO_PUBLIC_DEV_USER) until Cognito
```

## Run it

```bash
cd mobile
npm install
cp .env.example .env     # then set EXPO_PUBLIC_API_URL (see below)
npx expo start
```

Scan the QR code with the **Expo Go** app (iOS: Camera app; Android: Expo Go). Recording
works in Expo Go because `expo-audio` ships inside it, so you don't need a custom build yet.
A **development build** (`npx expo run:ios` / `eas build --profile development`) only
becomes necessary once we add a native module that Expo Go doesn't include. The
`app.json` plugin settings, such as the custom microphone prompt text, also only apply
to dev/production builds. Expo Go shows its own generic prompt.

To reach the local API from your phone, run the backend (`make up` from the repo root)
and point the app at your computer's LAN IP:

```bash
EXPO_PUBLIC_API_URL=http://192.168.1.23:8000   # `ipconfig getifaddr en0` on macOS
```

The phone and computer must be on the same Wi-Fi. If the API is unreachable, the Entries
tab says so. Restart `npx expo start` after changing `.env`, because values are inlined
at bundle time.

## Environment variables

| Name | Purpose |
| --- | --- |
| `EXPO_PUBLIC_API_URL` | Base URL of the FastAPI backend. Defaults to `http://localhost:8000`. |
| `EXPO_PUBLIC_DEV_USER` | **Dev builds only.** Sent as the bearer token, e.g. `alice`. Works only against a backend in fake auth mode. |

`EXPO_PUBLIC_*` values are compiled into the JS bundle and are readable by anyone, so
never put secrets in them.

## Checks

```bash
npm run typecheck   # tsc --noEmit
npm run lint        # expo lint (ESLint, eslint-config-expo)
npx expo-doctor     # SDK/dependency sanity checks
```

## Recording details

- AAC in `.m4a`, mono, 64 kbps: a format AWS Transcribe accepts, and about 5 MB for 10 minutes.
- Stored in the app's document directory, not the cache, so the OS won't purge a
  recording before it is uploaded.
- Hard cap of 10 minutes, enforced natively via `record({ forDuration })`.

## Dev auth (until Cognito)

Entry routes are per-user, so every request needs a token. Real sign-in (Cognito) arrives
after infra PR 11. Until then, dev builds send `EXPO_PUBLIC_DEV_USER` as the token. A
backend running `JOURNALY_AUTH_MODE=fake` (the `make up` default) treats the token as the
user id, so `alice` behaves like `curl -H "Authorization: Bearer alice"`. Release builds
skip this entirely (`__DEV__` is false), and a real backend rejects the token with 401.

## Upload flow

After a recording, **Save entry** runs four steps (`src/hooks/use-entry-upload.ts`):

1. `POST /api/v1/entries` with `{"source": "audio"}`: the entry starts as `pending_upload`.
2. `POST /api/v1/entries/{id}/upload-url`: a short-lived presigned S3 URL plus the headers to send.
3. `PUT` the `.m4a` straight to S3 with exactly those headers. Content-Type is part of the
   signature, so it must match. The audio never passes through our API.
4. `POST /api/v1/entries/{id}/upload-complete`: the API checks S3 and moves the entry to `uploaded`.

If a step fails, **Retry upload** reuses the same entry and asks for a fresh URL, because
the old one may have expired. Locally, uploads need the API configured with an S3 bucket
(`JOURNALY_AUDIO_BUCKET`). Without one, step 2 returns 503. With LocalStack, the
presigned URL points at `JOURNALY_S3_ENDPOINT_URL`, so a physical phone can only reach it
if that is your LAN IP rather than `localhost`.

## What's next

1. **Sign-in:** Cognito via Amplify Auth (after infra PR 11). Plug the access token into
   `setAccessTokenProvider` in `src/api/client.ts` and delete `src/auth/dev-auth.ts`.
2. **Entry detail:** tap a row to see the transcript and insights.
3. **Housekeeping:** delete the local `.m4a` after a confirmed upload, and resume uploads
   that were interrupted when the app closed.
