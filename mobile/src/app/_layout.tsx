import { DarkTheme, DefaultTheme, Stack, ThemeProvider } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { useCallback, useRef } from 'react';
import { StyleSheet, useColorScheme, View } from 'react-native';

import { palette } from '@/components/ui';
import { CustomerSessionProvider } from '@/contexts/customer-session';

void SplashScreen.preventAutoHideAsync().catch(() => undefined);
export const unstable_settings = { anchor: 'index' };

export default function RootLayout() {
  const scheme = useColorScheme();
  const splashHidden = useRef(false);
  const hideSplashAfterFirstLayout = useCallback(() => {
    if (splashHidden.current) return;
    splashHidden.current = true;
    void SplashScreen.hideAsync().catch(() => undefined);
  }, []);

  return (
    <CustomerSessionProvider>
      <ThemeProvider value={scheme === 'dark' ? DarkTheme : DefaultTheme}>
        <View onLayout={hideSplashAfterFirstLayout} style={styles.root}>
          <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: palette.canvas } }}>
            <Stack.Screen name="(tabs)" />
            <Stack.Screen name="index" />
            <Stack.Screen name="auth" options={{ presentation: 'modal' }} />
            <Stack.Screen name="checkout" />
            <Stack.Screen name="movie-booking-summary" />
            <Stack.Screen name="restaurants/[storeId]" />
            <Stack.Screen name="booking/[kind]/[id]" />
          </Stack>
        </View>
      </ThemeProvider>
    </CustomerSessionProvider>
  );
}

const styles = StyleSheet.create({ root: { flex: 1 } });
