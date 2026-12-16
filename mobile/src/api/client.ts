/**
 * Tiny typed client for the Journaly FastAPI backend.
 *
 * Why plain `fetch` and not axios/react-query: the app makes a handful of calls, and
 * `fetch` is built in. If caching/retries become necessary, add a library then.
 */

// Expo inlines `EXPO_PUBLIC_*` variables into the JS bundle at build time, so this is
// fine for a public URL but must NEVER hold a secret (anyone can read the bundle).
const API_URL = process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000';

/** Thrown for any non-2xx response, so callers can branch on `status` (e.g. 401). */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

/**
 * Returns the current access token, or null when signed out.
 *
 * TODO(PR 11 / sign-in PR): replace with Amplify Auth's Cognito session, e.g.
 * `(await fetchAuthSession()).tokens?.accessToken?.toString()`. The backend verifies
 * Cognito *access* tokens (not ID tokens). Until then requests go out unauthenticated,
 * which is fine for `/health`.
 */
type AccessTokenProvider = () => Promise<string | null>;
let getAccessToken: AccessTokenProvider = async () => null;

/** Hook for the auth layer to plug in its token source once sign-in exists. */
export function setAccessTokenProvider(provider: AccessTokenProvider): void {
  getAccessToken = provider;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set('Accept', 'application/json');

  const token = await getAccessToken();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (!response.ok) {
    // Only surface the status: response bodies could echo user content, and we keep
    // journal data out of logs and error messages.
    throw new ApiError(response.status, `${init.method ?? 'GET'} ${path} failed (${response.status})`);
  }
  return (await response.json()) as T;
}

/** Mirrors `HealthResponse` in backend/app/api/routes/health.py. */
export type HealthResponse = {
  status: 'ok';
  environment: string;
};

/** Liveness check; handy for confirming the phone can reach the API at all. */
export function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health');
}

// TODO(upload PR, needs backend PR 7): add the upload flow:
//   1. POST /api/v1/entries                      -> create the entry, get its id
//   2. POST /api/v1/entries/{id}/upload-url      -> presigned S3 URL
//   3. PUT the local .m4a file straight to S3 (not through the API, so large audio
//      never passes through our containers)
// Requires Cognito sign-in (PR 11) because entry routes are user-scoped.
