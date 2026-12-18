import { useCallback, useRef, useState } from 'react';

import {
  ApiError,
  completeUpload,
  createAudioEntry,
  createUploadUrl,
  type AudioContentType,
} from '@/api/client';
import { putToPresignedUrl, StorageUploadError } from '@/api/upload';

/**
 * expo-audio records AAC in an MPEG-4 container (.m4a); "audio/mp4" is its standard MIME
 * type and one the backend accepts (it stores the file as .m4a).
 */
const RECORDING_CONTENT_TYPE: AudioContentType = 'audio/mp4';

export type UploadPhase = 'idle' | 'creating' | 'uploading' | 'confirming' | 'done' | 'error';

/**
 * Uploads one finished recording as a journal entry:
 *   1. POST /entries                    -> entry in `pending_upload`
 *   2. POST /entries/{id}/upload-url    -> presigned S3 URL
 *   3. PUT the file to S3               -> audio never passes through our API
 *   4. POST /entries/{id}/upload-complete -> backend verifies S3, status `uploaded`
 *
 * Mount it once per recording (the screen keys it by file URI), so a new take starts
 * fresh. Retrying reuses the entry from step 1 instead of creating a duplicate, and asks
 * for a new URL each time because the old one may have expired.
 */
export function useEntryUpload(fileUri: string) {
  const [phase, setPhase] = useState<UploadPhase>('idle');
  const [error, setError] = useState<string | null>(null);
  // A ref, not state: it only matters to the next retry, never to what is rendered.
  const entryId = useRef<string | null>(null);

  const upload = useCallback(async () => {
    setError(null);
    try {
      if (!entryId.current) {
        setPhase('creating');
        entryId.current = (await createAudioEntry()).id;
      }
      setPhase('uploading');
      const target = await createUploadUrl(entryId.current, RECORDING_CONTENT_TYPE);
      await putToPresignedUrl(fileUri, target);

      setPhase('confirming');
      await completeUpload(entryId.current);
      setPhase('done');
    } catch (e) {
      setError(describeUploadError(e));
      setPhase('error');
    }
  }, [fileUri]);

  const busy = phase === 'creating' || phase === 'uploading' || phase === 'confirming';
  return { phase, busy, error, upload };
}

/** Short, user-facing messages. Never includes response bodies (they may echo content). */
function describeUploadError(e: unknown): string {
  if (e instanceof ApiError) {
    switch (e.status) {
      case 401:
        return __DEV__
          ? 'Not signed in. Set EXPO_PUBLIC_DEV_USER and run the API in fake auth mode.'
          : 'Please sign in again.';
      case 422:
        return 'This recording is too large to upload.';
      case 503:
        return 'Storage is temporarily unavailable. Try again in a moment.';
      default:
        return `Server error (${e.status}). Try again.`;
    }
  }
  if (e instanceof StorageUploadError) {
    return `Upload failed (${e.status}). Try again.`;
  }
  // fetch rejects with a TypeError when the network is unreachable.
  return 'Network error. Check your connection and try again.';
}
