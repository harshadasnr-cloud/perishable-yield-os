import { pushRoute } from '@/services/navigation';
import { useLocalSearchParams } from 'expo-router';
import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Button, Card, Field, Notice, palette, Screen, Title } from '@/components/ui';
import { useCustomerSession } from '@/contexts/customer-session';
import { api, newIdempotencyKey } from '@/services/api';
import { submitDiningReservation } from '@/services/dining-reservation';

type OfferDetail = { id: string; title: string; description: string | null; store_id: string; store_name: string; city: string | null; address: string | null; original_price: string; offer_price: string; discount_percent: string; remaining_quantity: number; expires_at: string; terms: string };
type Slot = { id: string; resource: string; starts_at: string; ends_at: string; available_capacity: number };

export default function DiningOfferScreen() {
  const { offerId } = useLocalSearchParams<{offerId: string}>(); const { session, signOut } = useCustomerSession();
  const [offer, setOffer] = useState<OfferDetail | null>(null); const [slots, setSlots] = useState<Slot[]>([]);
  const [slot, setSlot] = useState(''); const [date, setDate] = useState(''); const [quantity, setQuantity] = useState('2'); const [loading, setLoading] = useState(true); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const reservationIntent = useRef(''); const reservationKey = useRef('');
  useEffect(() => { let active = true; setLoading(true); setError(''); Promise.all([api<OfferDetail>(`/marketplace/offers/${offerId}`), api<Slot[]>(`/marketplace/offers/${offerId}/slots`)]).then(([o,s]) => { if (active) { setOffer(o); setSlots(s); if (s.length) { setSlot(s[0].id); setDate(s[0].starts_at.slice(0,10)); } } }).catch((e: Error) => active && setError(e.message)).finally(() => active && setLoading(false)); return () => { active=false; }; }, [offerId, reloadKey]);
  // Keep displayed inventory fresh while this offer is open. Booking remains
  // protected by the backend's row locks and revalidates the selected capacity.
  useEffect(() => {
    let active = true;
    const refreshAvailability = async () => {
      try {
        const [nextOffer, nextSlots] = await Promise.all([
          api<OfferDetail>(`/marketplace/offers/${offerId}`),
          api<Slot[]>(`/marketplace/offers/${offerId}/slots`),
        ]);
        if (active) {
          setOffer(nextOffer);
          setSlots(nextSlots);
        }
      } catch {
        // Retain the last successful snapshot; the explicit reload path reports errors.
      }
    };
    const timer = setInterval(refreshAvailability, 15_000);
    return () => { active = false; clearInterval(timer); };
  }, [offerId]);
  function traceReserve(stage: string, details: Record<string, unknown>) {
    if (__DEV__) console.info('[Dining reserve]', { stage, ...details });
  }
  function getIdempotencyKey(intent: string) {
    if (reservationIntent.current !== intent) {
      reservationIntent.current = intent;
      reservationKey.current = newIdempotencyKey();
    }
    return reservationKey.current;
  }
  async function reserve() {
    const selectedSlot = slots.find((item) => item.id === slot) ?? null;
    traceReserve('press_handler_enter', {
      offerId: offer?.id ?? null,
      selectedSlotId: selectedSlot?.id ?? null,
      guestCount: Number(quantity),
      hasSession: Boolean(session),
      busy,
    });
    await submitDiningReservation(
      { offer, selectedSlot, quantity, session, busy },
      {
        api,
        getIdempotencyKey,
        navigate: pushRoute,
        setBusy,
        setError,
        clearSession: signOut,
        trace: traceReserve,
      },
    );
  }
  const guestCount = Number(quantity);
  const selectedSlot = slots.find((item) => item.id === slot);
  const canReserve = Boolean(
    offer && selectedSlot && Number.isInteger(guestCount) && guestCount >= 1 && guestCount <= 12 &&
    guestCount <= selectedSlot.available_capacity && guestCount <= offer.remaining_quantity,
  );
  if (loading) return <Screen><ActivityIndicator color={palette.purple} style={{margin: 30}} /></Screen>;
  return <Screen><ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.content}>
    {error ? <Notice tone="error">{error}</Notice> : null}
    {error ? <Button title="Retry loading offer" secondary onPress={() => setReloadKey((value) => value + 1)} /> : null}
    {offer ? <><Title eyebrow={offer.store_name}>{offer.title}</Title><Text style={styles.copy}>{offer.description || 'A little extra value from a nearby local restaurant.'}</Text>
      <Card><Text style={styles.price}>₹{offer.offer_price}  <Text style={styles.old}>₹{offer.original_price}</Text></Text><Text style={styles.good}>{offer.discount_percent}% off · {offer.remaining_quantity} remaining</Text><Text style={styles.copy}>{offer.city}{offer.address ? ` · ${offer.address}` : ''}</Text></Card>
      <Text style={styles.section}>Choose a date</Text>
      <View style={styles.dates}>{[...new Set(slots.map(item=>item.starts_at.slice(0,10)))].map(day=><Text key={day} onPress={()=>{setDate(day);const next=slots.find(item=>item.starts_at.startsWith(day));if(next)setSlot(next.id);}} accessibilityRole="button" accessibilityState={{selected:date===day}} style={[styles.date, date===day&&styles.dateSelected]}>{new Date(`${day}T12:00:00`).toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'})}</Text>)}</View>
      <Text style={styles.section}>Choose a time slot</Text>
      {!slots.length ? <Notice>No available time slots for this offer right now.</Notice> : null}
      {slots.filter(item=>!date||item.starts_at.startsWith(date)).map((item) => <Card key={item.id} onPress={() => setSlot(item.id)} style={slot === item.id ? styles.selected : undefined}><Text style={styles.slot}>{new Date(item.starts_at).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'})}</Text><Text style={styles.copy}>{item.resource} · {item.available_capacity} places available</Text></Card>)}
      <Text style={styles.section}>Guests</Text><Field value={quantity} onChangeText={setQuantity} keyboardType="number-pad" accessibilityLabel="Number of guests" />
      {selectedSlot && guestCount > selectedSlot.available_capacity
        ? <Notice tone="error">This time slot has capacity for {selectedSlot.available_capacity} more guests.</Notice>
        : null}
      <Notice>{offer.terms}</Notice><Button title="Reserve & continue" onPressIn={() => traceReserve('button_press_in', { disabled: !canReserve, busy })} onPress={reserve} loading={busy} disabled={!canReserve} />
    </> : null}
  </ScrollView></Screen>;
}
const styles = StyleSheet.create({content:{paddingBottom:36},copy:{color:palette.muted,lineHeight:21,marginTop:7},price:{color:palette.purple,fontSize:22,fontWeight:'900'},old:{fontSize:14,color:palette.muted,textDecorationLine:'line-through'},good:{color:palette.green,fontWeight:'800',marginTop:7},section:{color:palette.ink,fontSize:17,fontWeight:'900',marginTop:12,marginBottom:10},dates:{flexDirection:'row',flexWrap:'wrap',gap:8},date:{paddingVertical:8,paddingHorizontal:12,borderRadius:16,overflow:'hidden',backgroundColor:palette.white,color:palette.muted,fontWeight:'700'},dateSelected:{backgroundColor:palette.purple,color:palette.white},slot:{color:palette.ink,fontWeight:'800'},selected:{borderColor:palette.purple,borderWidth:2}});
