import { pushRoute, replaceRoute } from '@/services/navigation';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text } from 'react-native';

import { Button, Card, Field, Notice, palette, Screen, Title } from '@/components/ui';
import { api, Movie } from '@/services/api';

export default function MoviesScreen() {
  const [movies, setMovies] = useState<Movie[]>([]); const [query, setQuery] = useState(''); const [city, setCity] = useState('');
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  useEffect(() => { let active = true; const timer=setTimeout(()=>{setLoading(true);setError('');const suffix=city.trim()?`?city=${encodeURIComponent(city.trim())}`:'';api<Movie[]>(`/movies${suffix}`).then((v) => active && setMovies(v)).catch((e: Error) => active && setError(e.message)).finally(() => active && setLoading(false));},250);return () => {active=false;clearTimeout(timer);}; }, [city, reloadKey]);
  const filtered = movies.filter((m) => `${m.title} ${m.genre ?? ''} ${m.language}`.toLowerCase().includes(query.toLowerCase()));
  return <Screen><ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.content}>
    <Title eyebrow="Movies">Pick a story. Pick your seats.</Title>
    <Field value={city} onChangeText={setCity} placeholder="City for nearby cinemas" accessibilityLabel="Filter cinemas by city" />
    <Field value={query} onChangeText={setQuery} placeholder="Search title, genre or language" accessibilityLabel="Search movies" />
    {loading ? <ActivityIndicator color={palette.purple} style={{ margin: 24 }} /> : null}
    {error ? <Notice tone="error">{error}</Notice> : null}
    {error ? <Button title="Retry loading movies" secondary onPress={() => setReloadKey((value) => value + 1)} /> : null}
    {!loading && !error && filtered.length === 0 ? <Card><Text style={styles.copy}>No movies are listed yet. The local catalog can be populated with the synthetic seed procedure.</Text></Card> : null}
    {filtered.map((movie) => <Card key={movie.id} onPress={() => pushRoute(`/movies/${movie.id}${city.trim()?`?city=${encodeURIComponent(city.trim())}`:''}`)}>
      <Text style={styles.title}>{movie.title}</Text><Text style={styles.copy}>{movie.language} · {movie.duration_minutes} min{movie.rating ? ` · ${movie.rating}` : ''}</Text>
      {movie.genre ? <Text style={styles.tag}>{movie.genre}</Text> : null}
    </Card>)}
  </ScrollView></Screen>;
}
const styles = StyleSheet.create({ content: { paddingBottom: 32 }, title: { fontSize: 18, color: palette.ink, fontWeight: '900' }, copy: { color: palette.muted, marginTop: 6, lineHeight: 20 }, tag: { alignSelf: 'flex-start', color: palette.purple, backgroundColor: palette.lavender, borderRadius: 12, overflow: 'hidden', paddingHorizontal: 10, paddingVertical: 5, marginTop: 10, fontWeight: '700' } });
