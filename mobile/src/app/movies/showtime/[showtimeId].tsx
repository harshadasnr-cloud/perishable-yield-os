import { pushRoute, replaceRoute } from '@/services/navigation';
import { useLocalSearchParams } from 'expo-router';
import React, { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Button, Card, Notice, palette, Screen, Title } from '@/components/ui';
import { useCustomerSession } from '@/contexts/customer-session';
import { api, newIdempotencyKey } from '@/services/api';

type Seat = { id: string; label: string; class: string; price: string; available: boolean };
export default function ShowtimeSeatsScreen() {
  const { showtimeId } = useLocalSearchParams<{showtimeId:string}>(); const {session}=useCustomerSession();
  const bookingIntent = useRef(''); const bookingKey = useRef('');
  const [seats,setSeats]=useState<Seat[]>([]); const [selected,setSelected]=useState<string[]>([]); const [loading,setLoading]=useState(true); const [busy,setBusy]=useState(false); const [error,setError]=useState('');
  async function load(){setLoading(true);try{setSeats(await api<Seat[]>(`/movies/showtimes/${showtimeId}/seats`));setError('');}catch(e){setError(e instanceof Error?e.message:'Could not load seats.');}finally{setLoading(false);}}
  useEffect(()=>{void load();},[showtimeId]);
  function toggle(seat:Seat){if(!seat.available)return;setSelected((prev)=>prev.includes(seat.id)?prev.filter(id=>id!==seat.id):prev.length<10?[...prev,seat.id]:prev);}
  const total=seats.filter(s=>selected.includes(s.id)).reduce((n,s)=>n+Number(s.price),0);
  const seatRows=[...new Set(seats.map(seat=>seat.label.match(/^[A-Za-z]+/)?.[0]??'Seats'))];
  const selectedSeatsAreAvailable = selected.length > 0 && selected.every((id) => seats.some((seat) => seat.id === id && seat.available));
  async function book(){if(!session){pushRoute('/auth');return;}if(!selectedSeatsAreAvailable){setError('Select at least one currently available seat.');return;}const intent=`${showtimeId}:${[...selected].sort().join(',')}`;if(bookingIntent.current!==intent){bookingIntent.current=intent;bookingKey.current=newIdempotencyKey();}setBusy(true);setError('');try{const result=await api<{booking_id:string}>('/movies/bookings',{method:'POST',headers:{'Idempotency-Key':bookingKey.current},body:JSON.stringify({showtime_id:showtimeId,seat_ids:selected})},session.access_token);pushRoute(`/movie-booking-summary?id=${result.booking_id}`);}catch(e){setError(e instanceof Error?e.message:'Could not hold those seats.');await load();}finally{setBusy(false);}}
  return <Screen><ScrollView contentContainerStyle={styles.content}><Title eyebrow="Choose your seats">Available seats</Title><Text style={styles.copy}>Choose up to 10 seats. Holds last up to 10 minutes. Price is per seat.</Text>
    {loading?<ActivityIndicator color={palette.purple} style={{margin:20}}/>:null}{error?<Notice tone="error">{error}</Notice>:null}
    {!loading && error ? <Button title="Retry loading seats" secondary onPress={() => { void load(); }} /> : null}
    <Card><Text style={styles.screenLabel}>SCREEN</Text></Card><View style={styles.legend}><Text style={styles.legendItem}>○ Available</Text><Text style={styles.legendItem}>● Selected</Text><Text style={styles.legendItem}>■ Unavailable</Text></View>
    <View style={styles.rows}>{seatRows.map(row=><View key={row} style={styles.gridRow}><Text style={styles.rowLabel}>{row}</Text>{seats.filter(seat=>(seat.label.match(/^[A-Za-z]+/)?.[0]??'Seats')===row).map(seat=><Pressable key={seat.id} accessibilityRole="button" accessibilityLabel={`${seat.label}, ${seat.class}, ₹${seat.price}${seat.available?' available':' unavailable'}`} accessibilityState={{selected:selected.includes(seat.id),disabled:!seat.available}} onPress={()=>toggle(seat)} style={[styles.seat,selected.includes(seat.id)&&styles.chosen,!seat.available&&styles.taken]}><Text style={[styles.seatText,selected.includes(seat.id)&&styles.seatTextChosen,!seat.available&&styles.seatTextTaken]}>{seat.label}</Text></Pressable>)}</View>)}</View>
    {seats.length?<Text style={styles.copy}>Classes: {[...new Set(seats.map(s=>`${s.class} ₹${s.price}`))].join(' · ')}</Text>:null}
    {!loading&&!seats.length?<Notice>No seats have been configured for this showtime.</Notice>:null}
    <Text style={styles.price}>Selected {selected.length} · ₹{total.toFixed(2)}</Text><Button title="Hold seats & continue" onPress={book} loading={busy} disabled={!selectedSeatsAreAvailable||loading}/>
  </ScrollView></Screen>;
}
const styles=StyleSheet.create({content:{paddingBottom:32},copy:{color:palette.muted,lineHeight:21,marginBottom:15},screenLabel:{textAlign:'center',letterSpacing:4,fontSize:11,color:palette.muted,fontWeight:'900'},legend:{flexDirection:'row',justifyContent:'space-between',marginBottom:12},legendItem:{fontSize:10,color:palette.muted},rows:{gap:7,paddingBottom:16},gridRow:{flexDirection:'row',alignItems:'center',justifyContent:'center',gap:5},rowLabel:{width:18,textAlign:'center',fontSize:10,color:palette.muted,fontWeight:'700'},seat:{width:34,minHeight:35,alignItems:'center',justifyContent:'center',borderRadius:8,backgroundColor:palette.lavender,borderWidth:1,borderColor:palette.line},seatText:{fontSize:9,color:palette.purple,fontWeight:'800'},seatTextChosen:{color:palette.white},seatTextTaken:{color:'#89838C'},chosen:{backgroundColor:palette.purple,borderColor:palette.purple},taken:{backgroundColor:'#E3DFE5'},price:{fontSize:18,fontWeight:'900',color:palette.ink,marginVertical:14}});
