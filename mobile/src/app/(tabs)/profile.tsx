import { replaceRoute } from '@/services/navigation';
import React, { useState } from 'react';
import { ScrollView, StyleSheet, Text } from 'react-native';

import { Button, Card, Notice, palette, Screen, Title } from '@/components/ui';
import { useCustomerSession } from '@/contexts/customer-session';

export default function ProfileScreen() {
  const { session, signOut, signInDemo, loading } = useCustomerSession();
  const [error, setError] = useState('');
  async function continueInDemoMode() {
    setError('');
    try { await signInDemo(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Local demo sign-in is unavailable.'); }
  }
  return <Screen><ScrollView contentContainerStyle={styles.content}>
    <Title eyebrow="Your account">Profile & settings</Title>
    <Notice>Local demo mode. Customer OTP and profile registration remain disabled until identity safety infrastructure is ready.</Notice>
    <Card><Text style={styles.label}>Session</Text><Text style={styles.copy}>{session ? 'Local demo customer' : 'Not signed in'}</Text>{session ? <Text selectable style={styles.id}>Synthetic profile · {session.customer.id}</Text> : null}</Card>
    <Card><Text style={styles.label}>Payments</Text><Text style={styles.copy}>All checkout payments are simulated. No card or bank details are collected.</Text></Card>
    {error ? <Notice tone="error">{error}</Notice> : null}
    {session ? <Button title="Sign out" secondary onPress={() => { signOut(); replaceRoute('/home'); }} /> : <Button title="Continue in demo mode" loading={loading} onPress={continueInDemoMode} />}
    <Text style={styles.footer}>KhaaliNahi · Never Let Capacity Go Unused.</Text>
  </ScrollView></Screen>;
}

const styles = StyleSheet.create({ content: { paddingBottom: 32 }, label: { color: palette.ink, fontWeight: '800', marginBottom: 6 }, copy: { color: palette.muted, lineHeight: 20 }, id: { color: palette.muted, fontSize: 11, marginTop: 8 }, footer: { color: palette.muted, textAlign: 'center', marginTop: 30 } });
