import { useEffect, useState } from 'react';
import { FlatList, StyleSheet, Text, View } from 'react-native';

import { getHealth } from '@/api/client';

// Placeholder rows so the list layout exists before real data does.
// TODO(entries PR): fetch GET /api/v1/entries (cursor-paginated, needs Cognito sign-in).
const COMING_SOON = [
  { id: 'list', title: 'Your past entries', detail: 'Coming soon' },
  { id: 'insights', title: 'Mood and themes per entry', detail: 'Coming soon' },
  { id: 'wrapped', title: 'Weekly and monthly Wrapped', detail: 'Coming soon' },
];

export default function EntriesScreen() {
  // Quick connectivity check: confirms EXPO_PUBLIC_API_URL is reachable from this device.
  const [apiStatus, setApiStatus] = useState('Checking API...');
  useEffect(() => {
    getHealth()
      .then((health) => setApiStatus(`API reachable (${health.environment})`))
      .catch(() => setApiStatus('API unreachable: check EXPO_PUBLIC_API_URL'));
  }, []);

  return (
    <FlatList
      data={COMING_SOON}
      keyExtractor={(item) => item.id}
      contentContainerStyle={styles.list}
      renderItem={({ item }) => (
        <View style={styles.row}>
          <Text style={styles.title}>{item.title}</Text>
          <Text style={styles.detail}>{item.detail}</Text>
        </View>
      )}
      ListFooterComponent={<Text style={styles.footer}>{apiStatus}</Text>}
    />
  );
}

const styles = StyleSheet.create({
  list: { padding: 16, gap: 12 },
  row: { padding: 16, borderRadius: 12, backgroundColor: '#f2f2f7' },
  title: { fontSize: 17, fontWeight: '600' },
  detail: { fontSize: 14, color: '#666', marginTop: 4 },
  footer: { fontSize: 13, color: '#999', textAlign: 'center', marginTop: 8 },
});
