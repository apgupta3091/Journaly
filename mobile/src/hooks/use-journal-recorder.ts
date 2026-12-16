import {
  RecordingPresets,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
  type RecordingOptions,
} from 'expo-audio';
import { useCallback, useState } from 'react';

/** Journal entries are meant to be 5-10 minutes; 10 is a hard cap. */
export const MAX_RECORDING_SECONDS = 10 * 60;

/**
 * Speech-oriented preset: AAC in an .m4a container (AWS Transcribe accepts "mp4"/m4a),
 * mono, 64 kbps. Voice gains nothing from stereo or 128 kbps, and this keeps a full
 * 10-minute entry around 5 MB, which matters for uploading over mobile data.
 *
 * `directory: 'document'`: the default is the cache dir, which the OS may purge before
 * the recording has been uploaded.
 */
const SPEECH_PRESET: RecordingOptions = {
  ...RecordingPresets.HIGH_QUALITY,
  numberOfChannels: 1,
  bitRate: 64_000,
  directory: 'document',
};

export function useJournalRecorder() {
  // Local file URI of the most recent finished recording; the upload PR will send it.
  const [lastRecordingUri, setLastRecordingUri] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The status listener fires when recording finishes, whether the user tapped stop or
  // the native `forDuration` limit kicked in, so both paths land the URI here.
  const recorder = useAudioRecorder(SPEECH_PRESET, (status) => {
    if (status.hasError) {
      setError('Recording failed. Please try again.');
    }
    if (status.isFinished) {
      if (status.url) setLastRecordingUri(status.url);
      void restorePlaybackMode();
    }
  });
  // Polls every 250 ms so the on-screen timer ticks smoothly.
  const state = useAudioRecorderState(recorder, 250);

  const start = useCallback(async () => {
    setError(null);
    try {
      // iOS needs the session switched into record mode before recording starts.
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await recorder.prepareToRecordAsync();
      // Native auto-stop at the cap: it keeps working even if JS is busy or the timer lags.
      recorder.record({ forDuration: MAX_RECORDING_SECONDS });
    } catch {
      setError('Could not start recording.');
    }
  }, [recorder]);

  const stop = useCallback(async () => {
    try {
      await recorder.stop();
      // Fallback in case the status event is late; `uri` is set once stop resolves.
      if (recorder.uri) setLastRecordingUri(recorder.uri);
    } catch {
      setError('Could not stop recording.');
    } finally {
      await restorePlaybackMode();
    }
  }, [recorder]);

  return {
    isRecording: state.isRecording,
    elapsedMillis: state.durationMillis,
    lastRecordingUri,
    error,
    start,
    stop,
  };
}

/**
 * With `allowsRecording: true`, iOS routes playback to the quiet earpiece speaker.
 * Turning it off after recording sends playback back to the main speaker.
 */
async function restorePlaybackMode(): Promise<void> {
  try {
    await setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true });
  } catch {
    // Not fatal: playback still works, just possibly through the earpiece.
  }
}

/** 65_000 -> "1:05". */
export function formatDuration(millis: number): string {
  const totalSeconds = Math.floor(millis / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${seconds.toString().padStart(2, '0')}`;
}
