import { pushRoute } from '@/services/navigation';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';
import { Button, Card, Notice, palette, Screen, Title } from '@/components/ui';
import { api, Movie, Offer } from '@/services/api';

type Category='All'|'Dining'|'Movies';
export default function OffersScreen() {
  const [category,setCategory]=useState<Category>('All'); const [offers,setOffers]=useState<Offer[]>([]); const [movies,setMovies]=useState<Movie[]>([]); const [loading,setLoading]=useState(true); const [error,setError]=useState(''); const [retry,setRetry]=useState(0);
  useEffect(()=>{let active=true;setLoading(true);setError('');Promise.all([api<Offer[]>('/marketplace/offers'),api<Movie[]>('/movies')]).then(([o,m])=>{if(active){setOffers(o);setMovies(m);}}).catch((e:Error)=>active&&setError(e.message)).finally(()=>active&&setLoading(false));return()=>{active=false;};},[retry]);
  const selectedOffers=category==='Movies'?[]:offers; const selectedMovies=category==='Dining'?[]:movies;
  return <Screen><ScrollView contentContainerStyle={styles.content}><Title eyebrow="Curated for you">Offers & showtimes</Title><View style={styles.filters}>{(['All','Dining','Movies'] as Category[]).map(value=><Text key={value} onPress={()=>setCategory(value)} accessibilityRole="button" accessibilityState={{selected:category===value}} style={[styles.filter,category===value&&styles.active]}>{value}</Text>)}</View>
    {loading?<ActivityIndicator color={palette.purple} style={{margin:24}}/>:null}{error?<Notice tone="error">{error}</Notice>:null}{error?<Button title="Retry offers" secondary onPress={()=>setRetry(v=>v+1)}/>:null}
    {selectedOffers.map(offer=><Card key={`d-${offer.id}`} onPress={()=>pushRoute(`/dining/${offer.id}`)}><Text style={styles.label}>DINING OFFER</Text><Text style={styles.title}>{offer.title}</Text><Text style={styles.copy}>{offer.store_name} · {offer.city ?? 'Local restaurant'}</Text><Text style={styles.price}>₹{offer.offer_price} · {offer.discount_percent}% off</Text></Card>)}
    {selectedMovies.map(movie=><Card key={`m-${movie.id}`} onPress={()=>pushRoute(`/movies/${movie.id}`)}><Text style={styles.label}>MOVIE SHOWTIMES</Text><Text style={styles.title}>{movie.title}</Text><Text style={styles.copy}>{movie.language} · {movie.upcoming_showtime_count ?? 0} upcoming showtimes</Text><Text style={styles.price}>{movie.starting_price ? `Showtimes from ₹${movie.starting_price}` : 'See available cinemas and showtimes'}</Text></Card>)}
    {!loading&&!error&&!selectedOffers.length&&!selectedMovies.length?<Card><Text style={styles.copy}>No offers or showtimes are currently listed in this category.</Text></Card>:null}
  </ScrollView></Screen>;
}
const styles=StyleSheet.create({content:{paddingBottom:32},filters:{flexDirection:'row',gap:8,marginBottom:14},filter:{paddingVertical:9,paddingHorizontal:15,borderRadius:18,overflow:'hidden',backgroundColor:palette.white,color:palette.muted,fontWeight:'700'},active:{backgroundColor:palette.purple,color:palette.white},label:{color:palette.orange,fontSize:10,fontWeight:'900',letterSpacing:1},title:{color:palette.ink,fontWeight:'900',fontSize:17,marginTop:5},copy:{color:palette.muted,lineHeight:20,marginTop:5},price:{color:palette.purple,fontWeight:'900',marginTop:10}});
