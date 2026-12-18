import { File, UploadType } from 'expo-file-system';

import type { UploadUrlResponse } from '@/api/client';

/** Thrown when S3 answers the PUT with a non-2xx status (e.g. 403 for an expired URL). */
export class StorageUploadError extends Error {
  constructor(public readonly status: number) {
    super(`Upload to storage failed (${status})`);
    this.name = 'StorageUploadError';
  }
}

/**
 * Step 3 of an audio entry: PUT the local file straight to S3 using the presigned URL.
 *
 * Why `File.upload` from expo-file-system (the SDK 58 file API) rather than `fetch`: the
 * native side streams the file from disk, so a 5 MB recording is never loaded into JS
 * memory. BINARY_CONTENT sends the raw bytes as the body, which is what a presigned
 * `put_object` expects (multipart is for presigned POST forms).
 *
 * We send exactly the headers the API returned: Content-Type is part of the signature,
 * so any other value makes S3 reject the request with 403 SignatureDoesNotMatch.
 */
export async function putToPresignedUrl(fileUri: string, target: UploadUrlResponse): Promise<void> {
  const result = await new File(fileUri).upload(target.url, {
    httpMethod: target.method,
    uploadType: UploadType.BINARY_CONTENT,
    headers: target.headers,
  });
  // `upload` resolves for any HTTP response, so check the status ourselves. The body is
  // S3's XML error; we never log or show it.
  if (result.status < 200 || result.status >= 300) {
    throw new StorageUploadError(result.status);
  }
}
