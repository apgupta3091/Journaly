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
 * Cognito *access* tokens (not ID tokens). Until then, dev builds plug in a fake token
 * (see src/auth/dev-auth.ts) and release builds send no token at all.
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
  if (init.body !== undefined) {
    headers.set('Content-Type', 'application/json');
  }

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

// ---------------------------------------------------------------------------------------
// Entries. These types mirror backend/app/schemas/entry.py and app/models/entry.py by
// hand; keep them in sync. (Generating them from /openapi.json is an option once the API
// grows.) JSON has no date type, so `date`/`datetime` fields arrive as ISO strings.
// ---------------------------------------------------------------------------------------

/** Mirrors `EntryStatus`. The audio path is pending_upload -> uploaded -> transcribing -> ... */
export type EntryStatus =
  | 'pending_upload'
  | 'uploaded'
  | 'transcribing'
  | 'transcribed'
  | 'analyzed'
  | 'failed';

/** Mirrors `EntrySource`. */
export type EntrySource = 'audio' | 'text';

/** Mirrors `EntryResponse`. */
export type EntryResponse = {
  id: string;
  entry_date: string; // "YYYY-MM-DD", the user's local day as decided by the server
  source: EntrySource;
  status: EntryStatus;
  transcript: string | null;
  duration_seconds: number | null;
  created_at: string;
  updated_at: string;
};

/** Mirrors `EntryListItem`: a short preview instead of the full transcript. */
export type EntryListItem = {
  id: string;
  entry_date: string;
  source: EntrySource;
  status: EntryStatus;
  preview: string | null;
  duration_seconds: number | null;
  created_at: string;
};

/** Mirrors `EntryPage`. `next_cursor` is opaque: pass it back as-is, null = last page. */
export type EntryPage = {
  items: EntryListItem[];
  next_cursor: string | null;
};

/** Mirrors `AudioContentType`: the formats the backend will presign. */
export type AudioContentType = 'audio/mp4' | 'audio/x-m4a' | 'audio/mpeg' | 'audio/wav' | 'audio/webm';

/** Mirrors `UploadUrlResponse`. */
export type UploadUrlResponse = {
  url: string;
  method: 'PUT';
  // Must be sent exactly: Content-Type is part of the S3 signature.
  headers: Record<string, string>;
  expires_at: string;
};

/**
 * Step 1 of an audio entry. No entry_date: the server picks "today" in the user's
 * timezone rather than trusting the phone's clock.
 */
export function createAudioEntry(): Promise<EntryResponse> {
  return request<EntryResponse>('/api/v1/entries', {
    method: 'POST',
    body: JSON.stringify({ source: 'audio' }),
  });
}

/** Step 2: a short-lived presigned S3 URL. Safe to call again while still pending_upload. */
export function createUploadUrl(
  entryId: string,
  contentType: AudioContentType,
): Promise<UploadUrlResponse> {
  return request<UploadUrlResponse>(`/api/v1/entries/${entryId}/upload-url`, {
    method: 'POST',
    body: JSON.stringify({ content_type: contentType }),
  });
}

/**
 * Step 4 (step 3 is the S3 PUT itself, see upload.ts): the backend checks the object
 * really is in S3, then moves the entry to `uploaded`. Idempotent, so retrying is safe.
 */
export function completeUpload(entryId: string): Promise<EntryResponse> {
  return request<EntryResponse>(`/api/v1/entries/${entryId}/upload-complete`, {
    method: 'POST',
  });
}

/** Newest first, one page at a time (cursor pagination, see backend services/entries.py). */
export function listEntries(cursor: string | null, limit = 20): Promise<EntryPage> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (cursor) params.set('cursor', cursor);
  return request<EntryPage>(`/api/v1/entries?${params.toString()}`);
}
