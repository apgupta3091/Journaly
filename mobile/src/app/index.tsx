import { useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { ActivityIndicator, Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import {
  formatDuration,
  MAX_RECORDING_SECONDS,
  useJournalRecorder,
} from '@/hooks/use-journal-recorder';
import { useEntryUpload, type UploadPhase } from '@/hooks/use-entry-upload';
import { useMicPermission } from '@/hooks/use-mic-permission';

/** Record tab: the core of the app. Talk, stop, listen back. */
export default function RecordScreen() {
  const { permission, request } = useMicPermission();

  if (permission === null) {
    return (
      <View style={styles.center}>
        <ActivityIndicator />
      </View>
    );
  }

  if (!permission.granted) {
    // Once denied with canAskAgain=false, the OS will not show the prompt again, so the
    // only way forward is the Settings app.
    const blocked = permission.status === 'denied' && !permission.canAskAgain;
    return (
      <View style={styles.center}>
        <Text style={styles.title}>Microphone access needed</Text>
        <Text style={styles.body}>
          Journaly records your voice so it can transcribe your daily entry.
        </Text>
        <Button
          label={blocked ? 'Open Settings' : 'Allow microphone'}
          onPress={() => void (blocked ? Linking.openSettings() : request())}
        />
      </View>
    );
  }

  return <Recorder />;
}

function Recorder() {
  const { isRecording, elapsedMillis, lastRecordingUri, error, start, stop } =
    useJournalRecorder();
  // Passing the URI (or null) lets the hook swap the player's source after each new take.
  const player = useAudioPlayer(lastRecordingUri);
  const playback = useAudioPlayerStatus(player);

  const togglePlayback = () => {
    if (playback.playing) {
      player.pause();
      return;
    }
    // Restart from the beginning if the previous playthrough reached the end.
    if (playback.didJustFinish || playback.currentTime >= playback.duration) {
      void player.seekTo(0);
    }
    player.play();
  };

  return (
    <View style={styles.center}>
      <Text style={styles.timer}>{formatDuration(elapsedMillis)}</Text>
      <Text style={styles.body}>
        {isRecording
          ? `Recording... stops automatically at ${MAX_RECORDING_SECONDS / 60}:00`
          : 'Tap to start today’s entry'}
      </Text>

      <Button
        label={isRecording ? 'Stop' : 'Record'}
        variant={isRecording ? 'danger' : 'primary'}
        onPress={() => void (isRecording ? stop() : start())}
      />

      {lastRecordingUri && !isRecording && (
        <Button
          label={playback.playing ? 'Pause' : 'Play last recording'}
          variant="secondary"
          onPress={togglePlayback}
        />
      )}

      {/* key: a new recording remounts the section, which resets its upload state. */}
      {lastRecordingUri && !isRecording && (
        <UploadSection key={lastRecordingUri} fileUri={lastRecordingUri} />
      )}
      {error && <Text style={styles.error}>{error}</Text>}
    </View>
  );
}

const PHASE_LABELS: Record<UploadPhase, string> = {
  idle: '',
  creating: 'Creating entry...',
  uploading: 'Uploading audio...',
  confirming: 'Confirming upload...',
  done: 'Saved. It will appear in Entries.',
  error: '',
};

function UploadSection({ fileUri }: { fileUri: string }) {
  const { phase, busy, error, upload } = useEntryUpload(fileUri);

  if (busy) {
    return (
      <View style={styles.uploadStatus}>
        <ActivityIndicator />
        <Text style={styles.body}>{PHASE_LABELS[phase]}</Text>
      </View>
    );
  }
  if (phase === 'done') {
    return <Text style={styles.body}>{PHASE_LABELS.done}</Text>;
  }
  return (
    <>
      <Button
        label={phase === 'error' ? 'Retry upload' : 'Save entry'}
        onPress={() => void upload()}
      />
      {error && <Text style={styles.error}>{error}</Text>}
    </>
  );
}

type ButtonProps = {
  label: string;
  onPress: () => void;
  variant?: 'primary' | 'secondary' | 'danger';
};

function Button({ label, onPress, variant = 'primary' }: ButtonProps) {
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      style={({ pressed }) => [styles.button, styles[variant], pressed && styles.pressed]}>
      <Text style={[styles.buttonLabel, variant === 'secondary' && styles.secondaryLabel]}>
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 16, padding: 24 },
  title: { fontSize: 22, fontWeight: '600', textAlign: 'center' },
  body: { fontSize: 16, color: '#666', textAlign: 'center' },
  timer: { fontSize: 64, fontWeight: '200', fontVariant: ['tabular-nums'] },
  error: { color: '#c62828', textAlign: 'center' },
  uploadStatus: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  button: { minWidth: 220, paddingVertical: 14, borderRadius: 999, alignItems: 'center' },
  primary: { backgroundColor: '#208AEF' },
  danger: { backgroundColor: '#c62828' },
  secondary: { borderWidth: 1, borderColor: '#208AEF' },
  pressed: { opacity: 0.7 },
  buttonLabel: { color: 'white', fontSize: 17, fontWeight: '600' },
  secondaryLabel: { color: '#208AEF' },
});
