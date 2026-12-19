import { useLocalSearchParams } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text } from 'react-native';
import { Button, Card, Notice, palette, Screen, Title } from '@/components/ui';
import { useCustomerSession } from '@/contexts/customer-session';
import { api } from '@/services/api';
import { pushRoute } from '@/services/navigation';
type Booking={id:string;code:string;status:string;movie_title:string;cinema_name:string;starts_at:string;ends_at:string;seats:string[];amount:string;expires_at:string};
export default function MovieBookingSummaryScreen(){
  const {id}=useLocalSearchParams<{id:string}>();const {session}=useCustomerSession();const [booking,setBooking]=useState<Booking|null>(null);const [loading,setLoading]=useState(true);const [error,setError]=useState('');const [retry,setRetry]=useState(0);
  useEffect(()=>{let active=true;if(!session){setLoading(false);setError('Sign in to review this booking.');return()=>{active=false;};}setLoading(true);setError('');api<Booking>(`/movies/bookings/${id}`,{},session.access_token).then(v=>active&&setBooking(v)).catch((e:Error)=>active&&setError(e.message)).finally(()=>active&&setLoading(false));return()=>{active=false;};},[id,session,retry]);
  return <Screen><ScrollView contentContainerStyle={styles.content}><Title eyebrow="Booking summary">Review your seats.</Title>{loading?<ActivityIndicator color={palette.purple} style={{margin:25}}/>:null}{error?<Notice tone="error">{error}</Notice>:null}{error?<Button title="Retry booking details" secondary onPress={()=>setRetry(v=>v+1)}/>:null}{booking?<><Card><Text style={styles.movie}>{booking.movie_title}</Text><Text style={styles.copy}>{booking.cinema_name}</Text><Text style={styles.copy}>{new Date(booking.starts_at).toLocaleString()}</Text><Text style={styles.copy}>Seats: {booking.seats.join(', ')}</Text><Text style={styles.copy}>Hold status: {booking.status}</Text><Text style={styles.amount}>Total ₹{booking.amount}</Text><Text style={styles.note}>Seat availability was verified by the server when this hold was created. The hold expires {new Date(booking.expires_at).toLocaleTimeString()}.</Text></Card><Button title="Continue to simulated checkout" disabled={booking.status!=='pending'} onPress={()=>pushRoute(`/checkout?kind=movie&id=${booking.id}`)}/></>:null}</ScrollView></Screen>;
}
const styles=StyleSheet.create({content:{paddingBottom:32},movie:{fontSize:20,fontWeight:'900',color:palette.ink},copy:{color:palette.muted,lineHeight:21,marginTop:9},amount:{fontSize:24,fontWeight:'900',color:palette.purple,marginTop:16},note:{fontSize:12,lineHeight:18,color:palette.muted,marginTop:10}});
