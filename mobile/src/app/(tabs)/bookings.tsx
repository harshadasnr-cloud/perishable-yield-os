import { pushRoute, replaceRoute } from '@/services/navigation';
import React, { useCallback, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useFocusEffect } from 'expo-router';

import { Button, Card, Notice, palette, Screen, Title } from '@/components/ui';
import { useCustomerSession } from '@/contexts/customer-session';
import { api } from '@/services/api';

type Booking = { id: string; code: string; status: string; offer_title?: string; store_name?: string; movie_title?: string; cinema_name?: string; starts_at?: string|null; created_at?:string; quantity?: number; amount?: string };

export default function BookingsScreen() {
  const { session } = useCustomerSession(); const [items, setItems] = useState<{kind: 'dining'|'movie'; value: Booking}[]>([]);
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [filter,setFilter]=useState<'All'|'Upcoming'|'Past'>('All');
  useFocusEffect(useCallback(() => {
    let active = true;
    if (!session) { setItems([]); setLoading(false); return () => { active = false; }; }
    setLoading(true);
    setError('');
    Promise.all([
      api<Booking[]>('/marketplace/reservations', {}, session.access_token),
      api<Booking[]>('/movies/bookings', {}, session.access_token),
    ]).then(([dining, movies]) => { if (active) setItems([
      ...dining.map((value) => ({ kind: 'dining' as const, value })),
      ...movies.map((value) => ({ kind: 'movie' as const, value })),
    ].sort((a, b) => (b.value.starts_at ?? '').localeCompare(a.value.starts_at ?? ''))); setError(''); })
      .catch((e: Error) => active && setError(e.message)).finally(() => active && setLoading(false));
    return () => { active = false; };
  }, [session, reloadKey]));

  const visibleItems=items.filter(({value})=>{const date=value.starts_at?new Date(value.starts_at):new Date(value.created_at??0);return filter==='All'||(filter==='Upcoming'?date.getTime()>=Date.now():date.getTime()<Date.now());});
  return <Screen><ScrollView contentContainerStyle={styles.content}>
    <Title eyebrow="Your plans">Bookings</Title>
    {!session ? <Card><Text style={styles.copy}>Sign in with the local demo session to see your tickets and reservations.</Text><Button title="Sign in" onPress={() => pushRoute('/auth')} /></Card> : null}
    {loading ? <ActivityIndicator color={palette.purple} style={{ margin: 24 }} /> : null}
    {error ? <Notice tone="error">{error}</Notice> : null}
    {error ? <Button title="Retry loading bookings" secondary onPress={() => setReloadKey((value) => value + 1)} /> : null}
    {session?<View style={styles.filters}>{(['All','Upcoming','Past'] as const).map(item=><Text key={item} accessibilityRole="button" accessibilityState={{selected:filter===item}} onPress={()=>setFilter(item)} style={[styles.filter,filter===item&&styles.filterSelected]}>{item}</Text>)}</View>:null}
    {session && !loading && !visibleItems.length && !error ? <Card><Text style={styles.copy}>{items.length?'No bookings in this time range.':'Your next great find will show up here.'}</Text></Card> : null}
    {visibleItems.map(({kind, value}) => <Card key={`${kind}-${value.id}`} onPress={() => pushRoute(`/booking/${kind}/${value.id}`)}>
      <View style={styles.row}><Text style={styles.kind}>{kind === 'dining' ? 'DINING' : 'MOVIE'}</Text><Text style={styles.status}>{value.status}</Text></View>
      <Text style={styles.title}>{value.offer_title ?? value.movie_title}</Text>
      <Text style={styles.copy}>{value.store_name ?? value.cinema_name}{value.starts_at ? ` · ${new Date(value.starts_at).toLocaleString()}` : ' · Date to be confirmed'}</Text>
      <Text style={styles.total}>₹{value.amount ?? '—'}{value.quantity ? ` · ${value.quantity} guests` : ''}</Text>
    </Card>)}
  </ScrollView></Screen>;
}

const styles = StyleSheet.create({ content: { paddingBottom: 32 }, filters:{flexDirection:'row',gap:8,marginVertical:8},filter:{paddingVertical:8,paddingHorizontal:13,borderRadius:16,overflow:'hidden',backgroundColor:palette.white,color:palette.muted,fontWeight:'700'},filterSelected:{backgroundColor:palette.purple,color:palette.white},row: { flexDirection: 'row', justifyContent: 'space-between' }, kind: { color: palette.orange, fontWeight: '900', fontSize: 11, letterSpacing: 1 }, status: { color: palette.purple, textTransform: 'capitalize', fontWeight: '700' }, title: { color: palette.ink, fontSize: 17, fontWeight: '800', marginTop: 8 }, copy: { color: palette.muted, lineHeight: 20, marginVertical: 9 },total:{color:palette.purple,fontWeight:'900'} });
