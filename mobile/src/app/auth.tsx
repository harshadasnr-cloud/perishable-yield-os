import { pushRoute, replaceRoute } from '@/services/navigation';
import React, { useState } from 'react';
import { ScrollView, StyleSheet, Text } from 'react-native';

import { Button, Field, Notice, palette, Screen, Title } from '@/components/ui';
import { useCustomerSession } from '@/contexts/customer-session';

export default function CustomerSignInScreen() {
  const { signInDemo, loading } = useCustomerSession();
  const [error, setError] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  async function startDemo() {
    setError('');
    try { await signInDemo(); replaceRoute('/'); }
    catch (e) { setError(e instanceof Error ? e.message : 'Demo sign-in is unavailable.'); }
  }
  async function signInWithCredentials() {
    setError('');
    try { await signInDemo({ email: email.trim().toLowerCase(), password }); replaceRoute('/'); }
    catch (e) { setError(e instanceof Error ? e.message : 'Demo sign-in failed.'); }
  }
  return <Screen><ScrollView contentContainerStyle={styles.content}>
    <Text style={styles.brand}>Khaali<Text style={{ color: palette.orange }}>Nahi.</Text></Text>
    <Title eyebrow="Customer sign in">Welcome back.</Title>
    <Notice>This local demo login uses the seeded test customer. It does not create a customer account or verify your email.</Notice>
    <Text style={styles.copy}>Enter the demo email and password configured in the local backend.</Text>
    <Field value={email} onChangeText={setEmail} placeholder="Demo email" autoCapitalize="none" keyboardType="email-address" autoComplete="email" />
    <Field value={password} onChangeText={setPassword} placeholder="Demo password" secureTextEntry autoComplete="password" />
    {error ? <Notice tone="error">{error}</Notice> : null}
    <Button title="Sign in to demo" loading={loading} onPress={signInWithCredentials} disabled={!email.trim() || !password} />
    <Button title="Continue without credentials" secondary loading={loading} onPress={startDemo} />
    <Text style={styles.note}>The demo session is held in memory and ends when you sign out or restart the app.</Text>
  </ScrollView></Screen>;
}

const styles = StyleSheet.create({ content: { flexGrow: 1, justifyContent: 'center', gap: 16 }, brand: { fontSize: 27, fontWeight: '900', color: palette.purpleDark }, copy: { color: palette.muted, lineHeight: 22 }, note: { textAlign: 'center', color: palette.muted, fontSize: 12, marginTop: 12 } });
