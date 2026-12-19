import { useLocalSearchParams } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text } from 'react-native';
import { Button, Card, Notice, palette, Screen, Title } from '@/components/ui';
import { api } from '@/services/api';
import { pushRoute } from '@/services/navigation';

type RestaurantDetail = { id:string; name:string; city:string|null; address:string|null; offers:Array<{id:string;title:string;description:string|null;original_price:string;offer_price:string;discount_percent:string;expires_at:string}> };
export default function RestaurantScreen() {
  const { storeId } = useLocalSearchParams<{storeId:string}>(); const [item,setItem]=useState<RestaurantDetail|null>(null); const [loading,setLoading]=useState(true); const [error,setError]=useState(''); const [retry,setRetry]=useState(0);
  useEffect(()=>{let active=true;setLoading(true);setError('');api<RestaurantDetail>(`/marketplace/stores/${storeId}`).then(v=>active&&setItem(v)).catch((e:Error)=>active&&setError(e.message)).finally(()=>active&&setLoading(false));return()=>{active=false;};},[storeId,retry]);
  return <Screen><ScrollView contentContainerStyle={styles.content}>{loading?<ActivityIndicator color={palette.purple} style={{margin:25}}/>:null}{error?<Notice tone="error">{error}</Notice>:null}{error?<Button title="Retry restaurant" secondary onPress={()=>setRetry(v=>v+1)}/>:null}
    {item?<><Title eyebrow={[item.city,item.address].filter(Boolean).join(' · ') || 'Restaurant'}>{item.name}</Title><Text style={styles.copy}>Offers and availability are supplied by the restaurant catalog.</Text><Text style={styles.heading}>Current offers</Text>{item.offers.length===0?<Notice>No active offers for this restaurant right now.</Notice>:null}
      {item.offers.map(offer=><Card key={offer.id} onPress={()=>pushRoute(`/dining/${offer.id}`)}><Text style={styles.name}>{offer.title}</Text>{offer.description?<Text style={styles.copy}>{offer.description}</Text>:null}<Text style={styles.price}>₹{offer.offer_price}  <Text style={styles.old}>₹{offer.original_price}</Text></Text><Text style={styles.saving}>{offer.discount_percent}% off · Expires {new Date(offer.expires_at).toLocaleDateString()}</Text></Card>)}</>:null}</ScrollView></Screen>;
}
const styles=StyleSheet.create({content:{paddingBottom:32},heading:{fontSize:20,fontWeight:'900',color:palette.ink,marginVertical:12},name:{fontSize:17,fontWeight:'800',color:palette.ink},copy:{color:palette.muted,lineHeight:20,marginTop:7},price:{fontSize:22,fontWeight:'900',color:palette.purple,marginTop:10},old:{fontSize:14,color:palette.muted,textDecorationLine:'line-through'},saving:{color:palette.green,fontWeight:'800',marginTop:6}});
