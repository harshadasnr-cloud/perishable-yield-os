import { TabList, TabSlot, Tabs, TabTrigger } from 'expo-router/ui';
import { usePathname } from 'expo-router';
import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import Svg, { Circle, Line, Path, Rect } from 'react-native-svg';
import { palette } from '@/components/ui';

const items = [
  { name: 'home', href: '/home', label: 'Home', icon: 'home' },
  { name: 'dining', href: '/dining', label: 'Dining', icon: 'dining' },
  { name: 'offers', href: '/offers', label: 'Offers', icon: 'offers' },
  { name: 'movies', href: '/movies', label: 'Movies', icon: 'movies' },
  { name: 'bookings', href: '/bookings', label: 'Bookings', icon: 'bookings' },
  { name: 'profile', href: '/profile', label: 'Profile', icon: 'profile' },
] as const;

function Icon({ name, color }: { name: typeof items[number]['icon']; color: string }) {
  const common = { stroke: color, strokeWidth: 1.8, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const, fill: 'none' };
  return <Svg width={22} height={22} viewBox="0 0 24 24">
    {name === 'home' ? <><Path {...common} d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z" /></> : null}
    {name === 'dining' ? <><Line {...common} x1="6" y1="3" x2="6" y2="10"/><Line {...common} x1="3" y1="3" x2="3" y2="8"/><Line {...common} x1="9" y1="3" x2="9" y2="8"/><Path {...common} d="M3 8v2a3 3 0 0 0 6 0V8M6 13v8M16 3v18M16 3c4 2 4 7 0 9"/></> : null}
    {name === 'offers' ? <><Path {...common} d="m20 13-7 7L3 10V4h6z"/><Circle cx="7" cy="7" r="1" fill={color}/><Path {...common} d="m12 12 3 3"/></> : null}
    {name === 'movies' ? <><Rect {...common} x="3" y="4" width="18" height="16" rx="2"/><Line {...common} x1="7" y1="4" x2="7" y2="20"/><Line {...common} x1="17" y1="4" x2="17" y2="20"/><Line {...common} x1="3" y1="9" x2="7" y2="9"/><Line {...common} x1="17" y1="9" x2="21" y2="9"/><Line {...common} x1="3" y1="15" x2="7" y2="15"/><Line {...common} x1="17" y1="15" x2="21" y2="15"/></> : null}
    {name === 'bookings' ? <><Path {...common} d="M4 5h16v4a3 3 0 0 0 0 6v4H4v-4a3 3 0 0 0 0-6z"/><Line {...common} x1="12" y1="7" x2="12" y2="9"/><Line {...common} x1="12" y1="12" x2="12" y2="14"/><Line {...common} x1="12" y1="17" x2="12" y2="18"/></> : null}
    {name === 'profile' ? <><Circle {...common} cx="12" cy="8" r="4"/><Path {...common} d="M4 21a8 8 0 0 1 16 0"/></> : null}
  </Svg>;
}

export default function AppTabs() {
  const pathname = usePathname();
  return <Tabs style={styles.root}>
    <TabSlot style={styles.slot} />
    <TabList asChild>
      <SafeAreaView edges={['bottom']} style={styles.bar}>
        {items.map((item) => {
          const focused = pathname === item.href || (item.href !== '/home' && pathname.startsWith(`${item.href}/`));
          const color = focused ? palette.purple : palette.muted;
          return <TabTrigger key={item.name} name={item.name} href={item.href} asChild>
            <Pressable accessibilityRole="tab" accessibilityLabel={item.label} accessibilityState={{ selected: focused }} style={({ pressed }) => [styles.item, pressed && styles.pressed]}>
              <View style={[styles.icon, focused && styles.iconSelected]}><Icon name={item.icon} color={color}/></View>
              <Text numberOfLines={1} style={[styles.label, { color }, focused && styles.labelSelected]}>{item.label}</Text>
            </Pressable>
          </TabTrigger>;
        })}
      </SafeAreaView>
    </TabList>
  </Tabs>;
}

const styles = StyleSheet.create({ root: { flex: 1, backgroundColor: palette.canvas }, slot: { flex: 1 }, bar: { flexDirection: 'row', backgroundColor: palette.white, borderTopWidth: 1, borderTopColor: palette.line, paddingTop: 7, paddingHorizontal: 2 }, item: { flex: 1, minWidth: 0, alignItems: 'center', justifyContent: 'center', paddingVertical: 3, gap: 2 }, icon: { width: 34, height: 27, alignItems: 'center', justifyContent: 'center', borderRadius: 14 }, iconSelected: { backgroundColor: palette.lavender }, label: { fontSize: 9, lineHeight: 12, fontWeight: '600' }, labelSelected: { fontWeight: '900' }, pressed: { opacity: 0.65 } });
