import { setAccessTokenProvider } from '@/api/client';

/**
 * DEV-ONLY stand-in for Cognito sign-in (which arrives after infra PR 11).
 *
 * When the backend runs with JOURNALY_AUTH_MODE=fake, its FakeTokenVerifier treats the
 * bearer token itself as the user id: `Authorization: Bearer alice` is user "alice". So
 * in dev we simply send EXPO_PUBLIC_DEV_USER as the token. Against a real backend
 * (Cognito mode) this token is rejected with 401, which is exactly what we want.
 *
 * Why the `__DEV__` check: it is false in release builds, and the bundler strips the
 * dead branch, so neither this behavior nor the env value ships to production. Delete
 * this file when real sign-in lands.
 */
export function installDevAuth(): void {
  if (!__DEV__) return;

  const devUser = process.env.EXPO_PUBLIC_DEV_USER;
  if (!devUser) return; // Unset: requests go out unauthenticated and protected routes 401.

  setAccessTokenProvider(async () => devUser);
}
