import React from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, TextInput, View, ViewStyle } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

export const palette = {
  ink: '#2C1742', purple: '#643394', purpleDark: '#48216F', orange: '#F28B35',
  canvas: '#FBF8FC', white: '#FFFFFF', muted: '#776D7E', line: '#E9E0EF',
  green: '#16794A', red: '#A63232', lavender: '#F2EAF8',
};

export function Screen({ children, style }: React.PropsWithChildren<{ style?: ViewStyle }>) {
  return <SafeAreaView edges={['top', 'left', 'right']} style={[styles.screen, style]}>{children}</SafeAreaView>;
}

export function Title({ children, eyebrow }: React.PropsWithChildren<{ eyebrow?: string }>) {
  return <View style={styles.titleBlock}>{eyebrow ? <Text style={styles.eyebrow}>{eyebrow.toUpperCase()}</Text> : null}<Text style={styles.title}>{children}</Text></View>;
}

export function Button({ title, onPress, onPressIn, loading = false, disabled = false, secondary = false, accessibilityLabel }: {
  title: string; onPress: () => void; onPressIn?: () => void; loading?: boolean; disabled?: boolean; secondary?: boolean; accessibilityLabel?: string;
}) {
  return <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel ?? title}
    disabled={disabled || loading} onPressIn={onPressIn} onPress={onPress} style={({ pressed }) => [styles.button, secondary && styles.buttonSecondary,
      (disabled || loading) && styles.buttonDisabled, pressed && !disabled && styles.pressed]}>
    {loading ? <ActivityIndicator color={secondary ? palette.purple : palette.white} /> : <Text style={[styles.buttonText, secondary && styles.buttonTextSecondary]}>{title}</Text>}
  </Pressable>;
}

export function Card({ children, onPress, style }: React.PropsWithChildren<{ onPress?: () => void; style?: ViewStyle }>) {
  const content = <View style={[styles.card, style]}>{children}</View>;
  return onPress ? <Pressable accessibilityRole="button" onPress={onPress}>{content}</Pressable> : content;
}

export function Field(props: React.ComponentProps<typeof TextInput>) {
  return <TextInput {...props} style={[styles.field, props.style]} placeholderTextColor={palette.muted} />;
}

export function Notice({ children, tone = 'info' }: React.PropsWithChildren<{ tone?: 'info' | 'error' | 'success' }>) {
  return <View style={[styles.notice, tone === 'error' && styles.noticeError, tone === 'success' && styles.noticeSuccess]}><Text style={styles.noticeText}>{children}</Text></View>;
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: palette.canvas, paddingHorizontal: 20, paddingTop: 16 },
  titleBlock: { marginBottom: 16 }, eyebrow: { color: palette.orange, fontSize: 10, fontWeight: '900', letterSpacing: 1.5 },
  title: { color: palette.ink, fontSize: 29, lineHeight: 35, fontWeight: '900', marginTop: 5, letterSpacing: -0.4 },
  button: { minHeight: 50, alignItems: 'center', justifyContent: 'center', backgroundColor: palette.purple,
    borderRadius: 15, paddingHorizontal: 18, paddingVertical: 13, elevation: 2, shadowColor: palette.purple,
    shadowOpacity: 0.14, shadowRadius: 7, shadowOffset: { width: 0, height: 3 } },
  buttonSecondary: { backgroundColor: palette.lavender, borderWidth: 1, borderColor: '#E9DFF1', elevation: 0, shadowOpacity: 0 },
  buttonDisabled: { opacity: 0.56 }, pressed: { opacity: 0.82, transform: [{ scale: 0.99 }] },
  buttonText: { color: palette.white, fontSize: 15, fontWeight: '800' },
  buttonTextSecondary: { color: palette.purpleDark },
  card: { backgroundColor: palette.white, borderWidth: 1, borderColor: palette.line, borderRadius: 20, padding: 17, marginBottom: 13,
    shadowColor: '#32194A', shadowOpacity: 0.045, shadowRadius: 12, shadowOffset: { width: 0, height: 5 }, elevation: 1 },
  field: { backgroundColor: palette.white, borderWidth: 1, borderColor: palette.line, borderRadius: 15, paddingHorizontal: 16, minHeight: 54, color: palette.ink, fontSize: 15 },
  notice: { borderRadius: 14, padding: 14, backgroundColor: palette.lavender, marginVertical: 9 },
  noticeError: { backgroundColor: '#FBEAEA', borderColor: '#F3D4D4', borderWidth: 1 }, noticeSuccess: { backgroundColor: '#E8F6EE', borderColor: '#D7EDDF', borderWidth: 1 },
  noticeText: { color: palette.ink, fontSize: 13, lineHeight: 20 },
});
