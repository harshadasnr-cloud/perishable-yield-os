import { router } from 'expo-router';

// Expo Router refreshes generated typed routes when Metro starts. This helper
// keeps strict TypeScript builds usable before that generated cache is refreshed.
export const pushRoute = (path: string) => router.push(path as never);
export const replaceRoute = (path: string) => router.replace(path as never);
