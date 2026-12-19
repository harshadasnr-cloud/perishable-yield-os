import { pushRoute } from '@/services/navigation';
import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { Button, Card, Field, Notice, palette, Screen, Title } from '@/components/ui';
import { useCustomerSession } from '@/contexts/customer-session';
import { api, Movie, Offer } from '@/services/api';

export default function HomeScreen() {
  const { session } = useCustomerSession();
  const [offers, setOffers] = useState<Offer[]>([]);
  const [movies, setMovies] = useState<Movie[]>([]);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let mounted = true;
    setLoading(true);
    Promise.allSettled([api<Offer[]>('/marketplace/offers'), api<Movie[]>('/movies')])
      .then(([diningResult, moviesResult]) => {
        if (!mounted) return;
        const failures: string[] = [];
        if (diningResult.status === 'fulfilled') setOffers(diningResult.value);
        else failures.push(`Dining: ${diningResult.reason instanceof Error ? diningResult.reason.message : 'Could not load offers.'}`);
        if (moviesResult.status === 'fulfilled') setMovies(moviesResult.value);
        else failures.push(`Movies: ${moviesResult.reason instanceof Error ? moviesResult.reason.message : 'Could not load listings.'}`);
        setError(failures.join(' '));
      })
      .finally(() => { if (mounted) setLoading(false); });
    return () => { mounted = false; };
  }, [reloadKey]);

  const matchingOffers = offers.filter((item) => `${item.title} ${item.store_name} ${item.city ?? ''}`.toLowerCase().includes(search.toLowerCase()));
  const matchingMovies = movies.filter((item) => `${item.title} ${item.genre ?? ''}`.toLowerCase().includes(search.toLowerCase()));

  return (
    <Screen style={styles.screen}>
      <ScrollView contentContainerStyle={styles.content} showsVerticalScrollIndicator={false}>
        <View style={styles.header}>
          <View><Text style={styles.logo}>Khaali<Text style={{ color: palette.orange }}>Nahi.</Text></Text>
            <Text style={styles.tagline}>Never Let Capacity Go Unused.</Text></View>
          <Text style={styles.avatar} accessibilityLabel="Profile">{session ? '✓' : 'KN'}</Text>
        </View>
        <View style={styles.hero}>
          <Text style={styles.heroEyebrow}>DISCOVER NEARBY</Text>
          <Text style={styles.heroTitle}>Good finds,{`\n`}closer to you.</Text>
          <Text style={styles.heroCopy}>Fresh local offers for your next meal or movie.</Text>
        </View>
        <Field value={search} onChangeText={setSearch} placeholder="Search restaurants, offers or movies" returnKeyType="search" accessibilityLabel="Search" />
        {!session ? <Card style={styles.demoCard}>
          <Text style={styles.demoTitle}>Customer demo sign-in</Text>
          <Text style={styles.muted}>Use the local demo email and password, or continue with the one-tap demo session.</Text>
          <Button title="Open demo sign-in" onPress={() => pushRoute('/auth')} />
        </Card> : null}
        {error ? <Notice tone="error">{error}</Notice> : null}
        {loading ? <ActivityIndicator color={palette.purple} style={{ margin: 30 }} /> : null}
        {error ? <Button title="Retry loading" secondary onPress={() => setReloadKey((value) => value + 1)} /> : null}
        <View style={styles.sectionRow}><Text style={styles.section}>Dining deals</Text><Pressable accessibilityRole="button" onPress={() => pushRoute('/dining')} style={styles.linkButton}><Text style={styles.link}>Explore</Text></Pressable></View>
        {!loading && !matchingOffers.length ? <Card><Text style={styles.muted}>No active dining offers right now. Check back soon.</Text></Card> : null}
        {matchingOffers.slice(0, 3).map((offer) => <Card key={offer.id} onPress={() => pushRoute(`/dining/${offer.id}`)} style={styles.offerCard}>
          <View style={styles.offerArt}><Text style={styles.offerArtIcon}>✦</Text><Text style={styles.offerArtLabel}>LOCAL FIND · {offer.discount_percent}% OFF</Text></View>
          <View style={styles.offerBody}>
            <Text style={styles.cardTitle}>{offer.title}</Text><Text style={styles.muted}>{offer.store_name}{offer.city ? ` · ${offer.city}` : ''}</Text>
            <View style={styles.priceRow}><Text style={styles.price}>₹{offer.offer_price}</Text><Text style={styles.strike}>₹{offer.original_price}</Text><Text style={styles.discount}>{offer.discount_percent}% off</Text></View>
            <Text style={styles.viewDeal}>View offer <Text>→</Text></Text>
          </View>
        </Card>)}
        <View style={styles.sectionRow}><Text style={styles.section}>Movies</Text><Pressable accessibilityRole="button" onPress={() => pushRoute('/movies')} style={styles.linkButton}><Text style={styles.link}>Explore</Text></Pressable></View>
        {!loading && !matchingMovies.length ? <Card><Text style={styles.muted}>Movie listings will appear here when your local catalog is seeded.</Text></Card> : null}
        {matchingMovies.slice(0, 3).map((movie) => <Card key={movie.id} onPress={() => pushRoute(`/movies/${movie.id}`)} style={styles.movieCard}>
          <Text style={styles.movieEyebrow}>NOW SHOWING</Text><Text style={styles.cardTitle}>{movie.title}</Text><Text style={styles.muted}>{movie.language} · {movie.duration_minutes} min{movie.genre ? ` · ${movie.genre}` : ''}</Text>
        </Card>)}
        <Text style={styles.footer}>Test-mode bookings only · No real payments</Text>
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  screen: { paddingHorizontal: 0, paddingTop: 0 }, content: { paddingHorizontal: 20, paddingTop: 12, paddingBottom: 42 },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginVertical: 8 },
  logo: { fontSize: 25, color: palette.purpleDark, fontWeight: '900' }, tagline: { color: palette.muted, marginTop: 2 },
  avatar: { width: 44, height: 44, borderRadius: 22, textAlign: 'center', textAlignVertical: 'center', overflow: 'hidden', backgroundColor: palette.lavender, color: palette.purple, fontWeight: '900' },
  hero: { paddingTop: 24, paddingBottom: 19 }, heroEyebrow: { color: palette.orange, fontSize: 11, fontWeight: '900', letterSpacing: 1.6 },
  heroTitle: { color: palette.ink, fontSize: 34, lineHeight: 39, letterSpacing: -0.8, fontWeight: '900', marginTop: 8 },
  heroCopy: { color: palette.muted, fontSize: 15, lineHeight: 22, marginTop: 9 },
  demoCard: { marginTop: 16, backgroundColor: '#FFF6EC', borderColor: '#F4E7D8' }, demoTitle: { fontSize: 16, color: palette.ink, fontWeight: '800', marginBottom: 6 },
  muted: { color: palette.muted, lineHeight: 20 }, sectionRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 18, marginBottom: 12 },
  section: { fontSize: 20, color: palette.ink, fontWeight: '900' }, linkButton: { padding: 4 }, link: { color: palette.purple, fontWeight: '800', padding: 8 },
  cardTitle: { fontSize: 18, fontWeight: '900', color: palette.ink, marginTop: 3 }, offerCard: { padding: 0, overflow: 'hidden' }, offerBody: { paddingHorizontal: 17, paddingBottom: 17 },
  offerArt: { height: 88, backgroundColor: '#F8E4D7', flexDirection: 'row', alignItems: 'center', paddingHorizontal: 17, gap: 12, marginBottom: 14 },
  offerArtIcon: { width: 48, height: 48, overflow: 'hidden', borderRadius: 24, backgroundColor: '#FFF9F2', color: palette.purple, textAlign: 'center', textAlignVertical: 'center', fontSize: 26, fontWeight: '900' },
  offerArtLabel: { color: '#8E5638', fontSize: 10, fontWeight: '900', letterSpacing: 1.1 },
  priceRow: { flexDirection: 'row', gap: 10, alignItems: 'center', marginTop: 10 },
  price: { fontSize: 20, fontWeight: '900', color: palette.purple }, strike: { color: palette.muted, textDecorationLine: 'line-through' }, discount: { color: palette.green, fontWeight: '800' },
  viewDeal: { color: palette.purple, fontSize: 13, fontWeight: '900', marginTop: 2 },
  movieCard: { borderLeftWidth: 4, borderLeftColor: palette.orange }, movieEyebrow: { color: palette.orange, fontSize: 10, fontWeight: '900', letterSpacing: 1.2, marginBottom: 5 },
  footer: { textAlign: 'center', color: palette.muted, fontSize: 12, marginVertical: 24 },
});
