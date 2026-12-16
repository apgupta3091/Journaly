import {
  getRecordingPermissionsAsync,
  requestRecordingPermissionsAsync,
  type PermissionResponse,
} from 'expo-audio';
import { useCallback, useEffect, useState } from 'react';
import { AppState } from 'react-native';

/**
 * Microphone permission state for the Record screen.
 *
 * `null` means "still checking". We read the status on mount *without* prompting, so the
 * OS dialog only appears after the user taps a button and understands why we ask.
 */
export function useMicPermission() {
  const [permission, setPermission] = useState<PermissionResponse | null>(null);

  const request = useCallback(async () => {
    setPermission(await requestRecordingPermissionsAsync());
  }, []);

  useEffect(() => {
    const refresh = () => {
      getRecordingPermissionsAsync().then(setPermission, () => {});
    };
    refresh();
    // Re-check when the app returns to the foreground: the user may have just enabled
    // the microphone in the Settings app.
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') refresh();
    });
    return () => sub.remove();
  }, []);

  return { permission, request };
}
