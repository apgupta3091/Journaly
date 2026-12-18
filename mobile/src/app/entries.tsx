import { useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, StyleSheet, Text, View } from 'react-native';

import { ApiError, listEntries, type EntryListItem, type EntryStatus } from '@/api/client';

const STATUS_LABELS: Record<EntryStatus, string> = {
  pending_upload: 'Waiting for upload',
  uploaded: 'Uploaded',
  transcribing: 'Transcribing',
  transcribed: 'Transcribed',
  analyzed: 'Ready',
  failed: 'Failed',
};

export default function EntriesScreen() {
  const [items, setItems] = useState<EntryListItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Guards against overlapping requests. A ref updates synchronously, so two quick
  // onEndReached calls can't both slip through before a re-render.
  const loading = useRef(false);

  /** First page: replaces the list. Used on focus and on pull-to-refresh. */
  const refresh = useCallback(async () => {
    if (loading.current) return;
    loading.current = true;
    setRefreshing(true);
    try {
      const page = await listEntries(null);
      setItems(page.items);
      setNextCursor(page.next_cursor);
      setError(null);
    } catch (e) {
      setError(describeListError(e));
    } finally {
      loading.current = false;
      setRefreshing(false);
    }
  }, []);

  /** Next page: appends. The cursor marks where the previous page ended, so rows don't
   * shift or repeat when new entries are added meanwhile (unlike offset pagination). */
  const loadMore = useCallback(async () => {
    if (loading.current || !nextCursor) return;
    loading.current = true;
    setLoadingMore(true);
    try {
      const page = await listEntries(nextCursor);
      setItems((prev) => [...prev, ...page.items]);
      setNextCursor(page.next_cursor);
    } catch (e) {
      setError(describeListError(e));
    } finally {
      loading.current = false;
      setLoadingMore(false);
    }
  }, [nextCursor]);

  // Reload whenever the tab gains focus, so an entry saved on the Record tab shows up
  // (with its latest status) without a manual pull.
  useFocusEffect(
    useCallback(() => {
      void refresh();
    }, [refresh]),
  );

  return (
    <FlatList
      data={items}
      keyExtractor={(item) => item.id}
      contentContainerStyle={styles.list}
      renderItem={({ item }) => <EntryRow item={item} />}
      refreshing={refreshing}
      onRefresh={() => void refresh()}
      onEndReached={() => void loadMore()}
      onEndReachedThreshold={0.5}
      ListEmptyComponent={
        refreshing || error ? undefined : (
          <Text style={styles.footer}>No entries yet. Record one on the Record tab.</Text>
        )
      }
      ListFooterComponent={
        <>
          {loadingMore && <ActivityIndicator style={styles.spinner} />}
          {error && <Text style={styles.error}>{error}</Text>}
        </>
      }
    />
  );
}

function EntryRow({ item }: { item: EntryListItem }) {
  return (
    <View style={styles.row}>
      <Text style={styles.title}>{formatEntryDate(item.entry_date)}</Text>
      <Text style={[styles.detail, item.status === 'failed' && styles.failed]}>
        {STATUS_LABELS[item.status]}
        {item.duration_seconds !== null ? ` · ${formatSeconds(item.duration_seconds)}` : ''}
      </Text>
    </View>
  );
}

/**
 * "2026-12-18" -> "Fri, Dec 18, 2026". Built from parts on purpose: `new Date("2026-12-18")`
 * parses as UTC midnight, which shows as the previous day in timezones west of UTC.
 */
function formatEntryDate(isoDate: string): string {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day).toLocaleDateString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

function formatSeconds(total: number): string {
  return `${Math.floor(total / 60)}:${(total % 60).toString().padStart(2, '0')}`;
}

function describeListError(e: unknown): string {
  if (e instanceof ApiError && e.status === 401) {
    return __DEV__
      ? 'Not signed in. Set EXPO_PUBLIC_DEV_USER and run the API in fake auth mode.'
      : 'Please sign in again.';
  }
  if (e instanceof ApiError) return `Couldn't load entries (${e.status}). Pull to retry.`;
  return "Can't reach the API: check EXPO_PUBLIC_API_URL. Pull to retry.";
}

const styles = StyleSheet.create({
  list: { padding: 16, gap: 12 },
  row: { padding: 16, borderRadius: 12, backgroundColor: '#f2f2f7' },
  title: { fontSize: 17, fontWeight: '600' },
  detail: { fontSize: 14, color: '#666', marginTop: 4 },
  footer: { fontSize: 13, color: '#999', textAlign: 'center', marginTop: 8 },
  error: { color: '#c62828', textAlign: 'center' },
  failed: { color: '#c62828' },
  spinner: { marginVertical: 12 },
});
