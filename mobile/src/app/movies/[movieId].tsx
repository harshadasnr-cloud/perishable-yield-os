import { pushRoute, replaceRoute } from '@/services/navigation';
import { useLocalSearchParams } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Image, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Button, Card, Notice, palette, Screen, Title } from '@/components/ui';
import { api } from '@/services/api';

type Showtime = { id: string; cinema_id: string; cinema_name: string; city: string | null; starts_at: string; ends_at: string; base_price: string };
type MovieDetail = { id: string; title: string; synopsis: string | null; language: string; duration_minutes: number; rating: string | null; genre: string | null; poster_url?:string|null; showtimes: Showtime[] };

export default function MovieDetailScreen() {
  const { movieId, city } = useLocalSearchParams<{movieId: string; city?: string}>(); const [movie, setMovie] = useState<MovieDetail | null>(null); const [loading,setLoading]=useState(true); const [error,setError]=useState(''); const [reloadKey,setReloadKey]=useState(0); const [cinema,setCinema]=useState(''); const [date,setDate]=useState('');
  useEffect(()=>{let active=true;setLoading(true);setError('');const suffix=city?`?city=${encodeURIComponent(city)}`:'';api<MovieDetail>(`/movies/${movieId}${suffix}`).then(v=>active&&setMovie(v)).catch((e:Error)=>active&&setError(e.message)).finally(()=>active&&setLoading(false));return()=>{active=false;};},[movieId,city,reloadKey]);
  return <Screen><ScrollView contentContainerStyle={styles.content}>
    {loading?<ActivityIndicator color={palette.purple} style={{margin:30}}/>:null}{error?<Notice tone="error">{error}</Notice>:null}
    {error?<Button title="Retry loading movie" secondary onPress={()=>setReloadKey((value)=>value+1)}/>:null}
    {movie?<><Title eyebrow={`${movie.language} · ${movie.duration_minutes} min`}>{movie.title}</Title>{movie.poster_url?<Image source={{uri:movie.poster_url}} accessibilityLabel={`${movie.title} poster`} style={styles.poster} resizeMode="cover"/>:null}{movie.rating?<Text style={styles.rating}>{movie.rating}{movie.genre?` · ${movie.genre}`:''}</Text>:movie.genre?<Text style={styles.rating}>{movie.genre}</Text>:null}<Text style={styles.copy}>{movie.synopsis || 'Choose a nearby cinema and showtime.'}</Text>
      <Text style={styles.section}>Choose a date</Text>{!movie.showtimes.length?<Notice>No upcoming showtimes have been listed.</Notice>:null}
      <View style={styles.chips}>{[...new Set(movie.showtimes.map(show=>show.starts_at.slice(0,10)))].map(day=><Text key={day} onPress={()=>setDate(day)} accessibilityRole="button" accessibilityState={{selected:(date||movie.showtimes[0]?.starts_at.slice(0,10))===day}} style={[styles.chip,(date||movie.showtimes[0]?.starts_at.slice(0,10))===day&&styles.chipSelected]}>{new Date(`${day}T12:00:00`).toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'})}</Text>)}</View>
      <Text style={styles.section}>Choose a cinema</Text>{[...new Set(movie.showtimes.filter(show=>!date||show.starts_at.startsWith(date)).map(show=>show.cinema_id))].map(cinemaId=>{const cinemaShows=movie.showtimes.filter(show=>show.cinema_id===cinemaId&&(!date||show.starts_at.startsWith(date)));const name=cinemaShows[0]?.cinema_name;return <View key={cinemaId}><Text onPress={()=>setCinema(cinema===cinemaId?'':cinemaId)} style={[styles.cinema,cinema===cinemaId&&styles.cinemaSelected]}>{name} · {cinemaShows[0]?.city ?? 'Local'} {cinema===cinemaId?'▾':'›'}</Text>{(!cinema||cinema===cinemaId)&&cinemaShows.map(show=><Card key={show.id} onPress={()=>pushRoute(`/movies/showtime/${show.id}`)}><Text style={styles.title}>{new Date(show.starts_at).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'})}</Text><Text style={styles.copy}>{new Date(show.starts_at).toLocaleDateString()}</Text><Text style={styles.price}>From ₹{show.base_price}</Text></Card>)}</View>})}
    </>:null}
  </ScrollView></Screen>;
}
const styles=StyleSheet.create({content:{paddingBottom:30},poster:{width:'100%',height:210,borderRadius:18,marginBottom:12,backgroundColor:palette.lavender},rating:{color:palette.purple,fontWeight:'800'},copy:{color:palette.muted,lineHeight:21,marginTop:8},section:{fontSize:19,fontWeight:'900',color:palette.ink,marginTop:20,marginBottom:10},chips:{flexDirection:'row',flexWrap:'wrap',gap:8},chip:{paddingVertical:8,paddingHorizontal:12,borderRadius:16,overflow:'hidden',backgroundColor:palette.white,color:palette.muted,fontWeight:'700'},chipSelected:{backgroundColor:palette.purple,color:palette.white},cinema:{fontSize:15,fontWeight:'800',color:palette.ink,paddingVertical:14},cinemaSelected:{color:palette.purple},title:{fontSize:17,fontWeight:'800',color:palette.ink},price:{fontSize:17,color:palette.purple,fontWeight:'900',marginTop:7}});
