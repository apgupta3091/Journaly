import Ionicons from '@expo/vector-icons/Ionicons';
import { Tabs } from 'expo-router/js-tabs';
import { StatusBar } from 'expo-status-bar';
import type { ComponentProps } from 'react';
import type { ColorValue } from 'react-native';

import { installDevAuth } from '@/auth/dev-auth';

// Runs once when the app loads, before any screen makes a request. No-op in release builds.
installDevAuth();

/**
 * Root layout. With Expo Router every file in src/app is a route; this file decides how
 * they are arranged: a bottom tab bar with Record (index.tsx) and Entries (entries.tsx).
 *
 * JS tabs rather than native tabs: they behave the same on iOS and Android and are
 * easier to style. When sign-in lands, a Stack wraps this to gate it behind auth.
 */
export default function RootLayout() {
  return (
    <>
      <StatusBar style="auto" />
      <Tabs screenOptions={{ tabBarActiveTintColor: '#208AEF' }}>
        <Tabs.Screen
          name="index"
          options={{
            title: 'Record',
            tabBarIcon: ({ color, size }) => <TabIcon name="mic" color={color} size={size} />,
          }}
        />
        <Tabs.Screen
          name="entries"
          options={{
            title: 'Entries',
            tabBarIcon: ({ color, size }) => <TabIcon name="list" color={color} size={size} />,
          }}
        />
      </Tabs>
    </>
  );
}

type TabIconProps = {
  name: ComponentProps<typeof Ionicons>['name'];
  color: ColorValue;
  size: number;
};

// The tab bar hands us a generic ColorValue; Ionicons only accepts string colors.
function TabIcon({ name, color, size }: TabIconProps) {
  return <Ionicons name={name} color={typeof color === 'string' ? color : undefined} size={size} />;
}
