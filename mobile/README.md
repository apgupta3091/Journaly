# Journaly mobile

Minimal Expo app for recording voice journal entries. The backend (`../backend`) does the
heavy lifting (transcription, insights, recaps). This app stays deliberately small.

- **Expo SDK 58**, TypeScript (strict), **Expo Router** (file-based routes in `src/app/`)
- **`expo-audio`** for recording and playback (`expo-av` is deprecated)

## Layout

```
src/app/_layout.tsx               bottom tabs: Record + Entries
src/app/index.tsx                 Record screen (mic permission, record/stop, timer, playback)
src/app/entries.tsx               Entries placeholder + API health check
src/hooks/use-journal-recorder.ts recording logic, speech preset, 10-minute cap
src/hooks/use-mic-permission.ts   microphone permission state
src/api/client.ts                 typed fetch client (EXPO_PUBLIC_API_URL, auth-header hook)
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

The phone and computer must be on the same Wi-Fi. The Entries tab shows whether the API
is reachable. Restart `npx expo start` after changing `.env`, because values are inlined
at bundle time.

## Environment variables

| Name | Purpose |
| --- | --- |
| `EXPO_PUBLIC_API_URL` | Base URL of the FastAPI backend. Defaults to `http://localhost:8000`. |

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

## What's next

1. **Sign-in:** Cognito via Amplify Auth (after infra PR 11). Plug the access token into
   `setAccessTokenProvider` in `src/api/client.ts`.
2. **Upload:** create entry, then `POST /api/v1/entries/{id}/upload-url` (backend PR 7), then
   `PUT` the `.m4a` directly to S3.
3. **Entries list:** replace the placeholder with `GET /api/v1/entries`.
