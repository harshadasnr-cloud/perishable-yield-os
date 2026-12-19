import { pushRoute, replaceRoute } from '@/services/navigation';
import { useFocusEffect, useLocalSearchParams } from 'expo-router';
import React, { useCallback, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';
import QRCode from 'react-native-qrcode-svg';

import { Button, Card, Notice, palette, Screen, Title } from '@/components/ui';
import { useCustomerSession } from '@/contexts/customer-session';
import { api } from '@/services/api';

type Detail = { id:string; code:string; status:string; quantity?:number; offer_title?:string; store_name?:string; movie_title?:string; cinema_name?:string; starts_at?:string; ends_at?:string; seats?:string[]; amount:string; expires_at?:string; qr_payload:string };
export default function BookingDetailScreen(){
  const {kind,id}=useLocalSearchParams<{kind:'dining'|'movie';id:string}>();const {session}=useCustomerSession();const [detail,setDetail]=useState<Detail|null>(null);const [loading,setLoading]=useState(true);const [canceling,setCanceling]=useState(false);const [error,setError]=useState('');const [reloadKey,setReloadKey]=useState(0);
  const load=useCallback(()=>{let active=true;if(!session){setLoading(false);return()=>{active=false;};}setLoading(true);setError('');const path=kind==='dining'?`/marketplace/reservations/${id}`:`/movies/bookings/${id}`;api<Detail>(path,{},session.access_token).then(v=>active&&setDetail(v)).catch((e:Error)=>active&&setError(e.message)).finally(()=>active&&setLoading(false));return()=>{active=false;};},[kind,id,session,reloadKey]);
  useFocusEffect(load);
  async function cancel(){if(!session||canceling)return;setCanceling(true);setError('');try{const path=kind==='dining'?`/marketplace/reservations/${id}/cancel`:`/movies/bookings/${id}/cancel`;await api(path,{method:'POST'},session.access_token);setReloadKey(value=>value+1);}catch(e){setError(e instanceof Error?e.message:'Cancellation failed.');}finally{setCanceling(false);}}
  const canCancel=detail&&['pending','confirmed'].includes(detail.status);
  return <Screen><ScrollView contentContainerStyle={styles.content}>{loading?<ActivityIndicator color={palette.purple} style={{margin:25}}/>:null}{error?<Notice tone="error">{error}</Notice>:null}
    {error?<Button title="Retry loading booking" secondary onPress={()=>setReloadKey((value)=>value+1)}/>:null}
    {!session?<><Title>Sign in to view this booking.</Title><Button title="Sign in" onPress={()=>pushRoute('/auth')}/></>:detail?<>
      <Title eyebrow={kind==='dining'?'Dining reservation':'Movie ticket'}>{kind==='dining'?detail.offer_title:detail.movie_title}</Title>
      <Card><Text style={styles.name}>{kind==='dining'?detail.store_name:detail.cinema_name}</Text>{detail.starts_at?<Text style={styles.copy}>{new Date(detail.starts_at).toLocaleString()}</Text>:null}{detail.ends_at?<Text style={styles.copy}>Ends {new Date(detail.ends_at).toLocaleTimeString()}</Text>:null}{detail.seats?.length?<Text style={styles.copy}>Seats: {detail.seats.join(', ')}</Text>:null}{detail.quantity?<Text style={styles.copy}>Guests: {detail.quantity}</Text>:null}<Text style={styles.copy}>Status: {detail.status} · Total ₹{detail.amount}</Text></Card>
      {detail.status==='confirmed'?<Card style={styles.qrCard}><Text style={styles.qrTitle}>Show this code at the venue</Text><View style={styles.qr}><QRCode value={detail.qr_payload} size={210} backgroundColor="#FFFFFF" color={palette.ink}/></View><Text selectable style={styles.code}>{detail.code}</Text><Text style={styles.copy}>This QR contains only a random booking code. Venue staff validate it with the server.</Text></Card>:null}
      {canCancel?<Button title="Cancel booking" secondary onPress={cancel} loading={canceling}/>:null}
    </>:null}</ScrollView></Screen>;
}
const styles=StyleSheet.create({content:{paddingBottom:36},name:{fontSize:18,fontWeight:'900',color:palette.ink},copy:{color:palette.muted,lineHeight:20,marginTop:8},qrCard:{alignItems:'center',marginTop:14},qrTitle:{fontSize:16,fontWeight:'900',color:palette.ink},qr:{padding:12,backgroundColor:'white',marginVertical:16},code:{fontSize:15,fontWeight:'900',color:palette.purple,letterSpacing:1},});
