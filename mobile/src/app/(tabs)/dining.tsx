import { pushRoute, replaceRoute } from '@/services/navigation';
import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Platform } from 'react-native';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';
import * as Location from 'expo-location';
import * as Notifications from 'expo-notifications';
import Constants from 'expo-constants';

import { Button, Card, Field, Notice, palette, Screen, Title } from '@/components/ui';
import { api, Offer } from '@/services/api';
import { useCustomerSession } from '@/contexts/customer-session';
import { toNeighborhoodGeohash } from '@/services/geohash';

type Restaurant = { id: string; name: string; city: string | null; address: string | null };

export default function DiningScreen() {
  const { session } = useCustomerSession();
  const [offers, setOffers] = useState<Offer[]>([]); const [restaurants, setRestaurants] = useState<Restaurant[]>([]); const [query, setQuery] = useState(''); const [city, setCity] = useState('');
  const [loading, setLoading] = useState(true); const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [coordinates, setCoordinates] = useState<{ latitude: number; longitude: number } | null>(null);
  const [permissionMessage, setPermissionMessage] = useState('');
  const [locating, setLocating] = useState(false);
  const [alertsBusy, setAlertsBusy] = useState(false);
  const [pushRegistered, setPushRegistered] = useState(false);
  const [nearbyAlertsEnabled, setNearbyAlertsEnabled] = useState(false);
  const [testPushBusy, setTestPushBusy] = useState(false);
  useEffect(() => { let active = true; const timer=setTimeout(()=>{setLoading(true);setError('');const offerParams = new URLSearchParams(); if(city.trim()) offerParams.set('city', city.trim()); if(coordinates){offerParams.set('latitude', String(coordinates.latitude));offerParams.set('longitude', String(coordinates.longitude));offerParams.set('radius_meters','5000');} const offerQuery=offerParams.toString();const offerSuffix=offerQuery?`?${offerQuery}`:'';const storeSuffix=city.trim()?`?city=${encodeURIComponent(city.trim())}`:'';Promise.all([api<Offer[]>(`/marketplace/offers${offerSuffix}`),api<Restaurant[]>(`/marketplace/stores${storeSuffix}`)]).then(([o,r]) => { if(active){setOffers(o);setRestaurants(r);} }).catch((e: Error) => active && setError(e.message)).finally(() => active && setLoading(false));},250);return () => {active=false;clearTimeout(timer);}; }, [city, coordinates, reloadKey]);
  useEffect(() => {
    let active = true;
    if (!session) {
      setPushRegistered(false);
      setNearbyAlertsEnabled(false);
      return () => { active = false; };
    }
    api<{ enabled: boolean; push_device_registered: boolean }>(
      '/notifications/nearby-preference',
      {},
      session.access_token,
    ).then((status) => {
      if (active) {
        setNearbyAlertsEnabled(status.enabled);
        setPushRegistered(status.push_device_registered);
      }
    }).catch(() => undefined);
    return () => { active = false; };
  }, [session]);
  async function findNearby() {
    setLocating(true); setPermissionMessage('');
    try {
      const permission = await Location.requestForegroundPermissionsAsync();
      if (permission.status !== 'granted') {
        setPermissionMessage('Location permission was not granted. You can still search by city.');
        return;
      }
      const position = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
      setCoordinates({ latitude: position.coords.latitude, longitude: position.coords.longitude });
      setPermissionMessage('Showing offers within 5 km. Your exact coordinates are used for this search only.');
    } catch {
      setPermissionMessage('Could not read your location. Please try again or search by city.');
    } finally { setLocating(false); }
  }
  async function enableAlerts() {
    setAlertsBusy(true); setPermissionMessage('');
    try {
      if (!session) {
        setPermissionMessage('Continue in demo mode from Home before enabling nearby alerts.');
        return;
      }
      if (Platform.OS !== 'android' && Platform.OS !== 'ios') {
        setPermissionMessage('Nearby push alerts are available in the Android or iOS app.');
        return;
      }
      if (!pushRegistered) {
        const current = await Notifications.getPermissionsAsync();
        const permission = current.granted ? current : await Notifications.requestPermissionsAsync();
        if (!permission.granted) {
          setPermissionMessage('Notification permission was not granted. You can change it in Android Settings.');
          return;
        }
        if (Platform.OS === 'android') {
          await Notifications.setNotificationChannelAsync('nearby-offers', {
            name: 'Nearby offers',
            importance: Notifications.AndroidImportance.DEFAULT,
          });
        }
        const projectId = Constants.easConfig?.projectId ?? Constants.expoConfig?.extra?.eas?.projectId;
        if (!projectId) throw new Error('Expo project ID is missing from app configuration.');
        const expoPushToken = (await Notifications.getExpoPushTokenAsync({ projectId })).data;
        await api('/notifications/devices', {
          method: 'POST',
          body: JSON.stringify({ expo_push_token: expoPushToken, platform: Platform.OS }),
        }, session.access_token);
        setPushRegistered(true);
      }
      if (nearbyAlertsEnabled) {
        setPermissionMessage('Nearby alerts are enabled for your approximate neighborhood.');
        return;
      }
      Alert.alert(
        'Allow background nearby alerts?',
        'To match offers while the app is closed, KhaaliNahi will save only an approximate neighborhood area (~1.2 km), never your exact GPS. You can turn this off anytime.',
        [
          { text: 'Not now', style: 'cancel', onPress: () => setPermissionMessage('Push is enabled. Approximate-area matching is off until you opt in.') },
          { text: 'Allow approximate area', onPress: () => { void enableCoarseAreaAlerts(); } },
        ],
      );
    } catch (error) {
      setPermissionMessage(error instanceof Error ? error.message : 'Could not enable nearby alerts. Please retry.');
    } finally { setAlertsBusy(false); }
  }
  async function enableCoarseAreaAlerts() {
    if (!session) return;
    setAlertsBusy(true);
    try {
      let location = coordinates;
      if (!location) {
        const permission = await Location.requestForegroundPermissionsAsync();
        if (permission.status !== 'granted') {
          setPermissionMessage('Location permission is needed to save an approximate neighborhood area.');
          return;
        }
        const position = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced });
        location = { latitude: position.coords.latitude, longitude: position.coords.longitude };
      }
      const neighborhoodGeohash = toNeighborhoodGeohash(location.latitude, location.longitude);
      await api('/notifications/nearby-preference', {
        method: 'PUT',
        body: JSON.stringify({ enabled: true, neighborhood_geohash: neighborhoodGeohash }),
      }, session.access_token);
      setNearbyAlertsEnabled(true);
      setPermissionMessage('Nearby alerts enabled. Only your approximate neighborhood is saved; exact GPS is not.');
    } catch (error) {
      setPermissionMessage(error instanceof Error ? error.message : 'Could not save the approximate area. Please retry.');
    } finally { setAlertsBusy(false); }
  }
  async function disableNearbyAlerts() {
    if (!session) return;
    setAlertsBusy(true);
    try {
      await api('/notifications/nearby-preference', {
        method: 'PUT',
        body: JSON.stringify({ enabled: false }),
      }, session.access_token);
      setNearbyAlertsEnabled(false);
      setPermissionMessage('Nearby alerts are off and the saved neighborhood area was removed.');
    } catch (error) {
      setPermissionMessage(error instanceof Error ? error.message : 'Could not turn off nearby alerts. Please retry.');
    } finally { setAlertsBusy(false); }
  }
  async function sendTestPush() {
    if (!session) return;
    setTestPushBusy(true);
    try {
      await api('/notifications/test', { method: 'POST' }, session.access_token);
      setPermissionMessage('Test notification accepted. Check your phone notification tray.');
    } catch (error) {
      setPermissionMessage(error instanceof Error ? error.message : 'Could not send the test notification.');
    } finally { setTestPushBusy(false); }
  }
  const filtered = offers.filter((o) => `${o.title} ${o.store_name} ${o.city ?? ''}`.toLowerCase().includes(query.toLowerCase()));
  const filteredRestaurants = useMemo(() => restaurants.filter((r) => `${r.name} ${r.city ?? ''}`.toLowerCase().includes(query.toLowerCase())), [restaurants, query]);
  return <Screen><ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.content}>
    <View style={styles.headingRow}><View style={styles.headingText}><Title eyebrow="Dining">Fresh finds near you.</Title></View><Button title="Refresh" secondary onPress={() => setReloadKey((value) => value + 1)} accessibilityLabel="Refresh dining offers" /></View>
    <Card style={styles.nearbyCard}>
      <Text style={styles.nearbyEyebrow}>NEARBY SETTINGS</Text>
      <Text style={styles.title}>Find offers close by</Text>
      <Text style={styles.copy}>Search uses your exact location once. Alerts use only an approximate neighborhood (~1.2 km) and are optional.</Text>

      <View style={styles.settingSection}>
        <View style={styles.settingHeading}>
          <Text style={styles.settingTitle}>Search nearby</Text>
          <Text style={styles.settingStatus}>{coordinates ? 'Within 5 km' : 'Location not in use'}</Text>
        </View>
        <Text style={styles.settingCopy}>Your precise location is used only to find nearby offers.</Text>
        <Button title={locating ? 'Finding nearby offers…' : coordinates ? 'Refresh nearby offers' : 'Use my location'} loading={locating} onPress={findNearby} />
        {coordinates ? <Button title="Clear location filter" secondary onPress={() => { setCoordinates(null); setPermissionMessage('Location filter cleared.'); }} /> : null}
      </View>

      <View style={styles.settingSection}>
        <View style={styles.settingHeading}>
          <Text style={styles.settingTitle}>Background alerts</Text>
          <Text style={[styles.statusPill, nearbyAlertsEnabled ? styles.statusOn : styles.statusOff]}>{nearbyAlertsEnabled ? 'ON' : 'OFF'}</Text>
        </View>
        <Text style={styles.settingCopy}>Get notified about matching offers while away. You can turn alerts off anytime.</Text>
        <Button title={nearbyAlertsEnabled ? 'Turn off alerts' : pushRegistered ? 'Set approximate alert area' : 'Enable nearby alerts'} loading={alertsBusy} secondary onPress={nearbyAlertsEnabled ? disableNearbyAlerts : enableAlerts} />
        {pushRegistered ? <Button title={testPushBusy ? 'Sending test…' : 'Send test notification'} loading={testPushBusy} secondary onPress={sendTestPush} /> : null}
      </View>

      {permissionMessage ? <Notice tone={permissionMessage.toLowerCase().includes('could not') || permissionMessage.toLowerCase().includes('not granted') ? 'error' : 'success'}>{permissionMessage}</Notice> : null}
    </Card>
    <Field value={city} onChangeText={setCity} placeholder="City" accessibilityLabel="Filter dining by city" />
    <Field value={query} onChangeText={setQuery} placeholder="Search restaurant or offer" accessibilityLabel="Search dining" />
    {loading ? <ActivityIndicator color={palette.purple} style={{ margin: 24 }} /> : null}
    {error ? <Notice tone="error">{error}</Notice> : null}
    {error ? <Button title="Retry loading offers" secondary onPress={() => setReloadKey((value) => value + 1)} /> : null}
    <Text style={styles.section}>Restaurants <Text style={styles.count}>· {filteredRestaurants.length}</Text></Text>
    {!loading && !error && filteredRestaurants.length === 0 ? <Card><Text style={styles.copy}>No restaurants match this search.</Text></Card> : null}
    {filteredRestaurants.map((restaurant) => <Card key={restaurant.id} onPress={() => pushRoute(`/restaurants/${restaurant.id}`)}>
      <Text style={styles.title}>{restaurant.name}</Text><Text style={styles.copy}>{[restaurant.city, restaurant.address].filter(Boolean).join(' · ') || 'Restaurant details'}</Text>
      <Text style={styles.link}>View restaurant and menu offers →</Text>
    </Card>)}
    <Text style={styles.section}>Available dining offers <Text style={styles.count}>· {filtered.length}</Text></Text>
    {!loading && !error && filtered.length === 0 ? <Card><Text style={styles.copy}>No offers match this search. Try another name or check back later.</Text></Card> : null}
    {filtered.map((offer) => <Card key={offer.id} onPress={() => pushRoute(`/dining/${offer.id}`)}>
      <Text style={styles.title}>{offer.title}</Text><Text style={styles.copy}>{offer.store_name}{offer.city ? ` · ${offer.city}` : ''}</Text>
      <Text style={styles.price}>₹{offer.offer_price}  <Text style={styles.old}>₹{offer.original_price}</Text></Text>
      <Text style={styles.saving}>{offer.discount_percent}% off · {offer.remaining_quantity} remaining</Text>
    </Card>)}
  </ScrollView></Screen>;
}
const styles = StyleSheet.create({
  content: { paddingBottom: 38 }, headingRow: { flexDirection: 'row', alignItems: 'center', gap: 10 }, headingText: { flex: 1 },
  nearbyCard: { padding: 18, backgroundColor: '#FFFEFF' }, nearbyEyebrow: { color: palette.orange, fontSize: 10, fontWeight: '900', letterSpacing: 1.3, marginBottom: 6 },
  settingSection: { marginTop: 15, paddingTop: 15, borderTopWidth: 1, borderTopColor: palette.line, gap: 8 },
  settingHeading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 }, settingTitle: { color: palette.ink, fontSize: 15, fontWeight: '900' },
  settingStatus: { color: palette.muted, fontSize: 11, fontWeight: '700' }, settingCopy: { color: palette.muted, fontSize: 12, lineHeight: 18 },
  statusPill: { overflow: 'hidden', borderRadius: 12, paddingHorizontal: 9, paddingVertical: 4, fontSize: 10, fontWeight: '900', letterSpacing: 0.6 },
  statusOn: { backgroundColor: '#E8F6EE', color: palette.green }, statusOff: { backgroundColor: '#F2EAF8', color: palette.muted },
  section: { fontSize: 20, color: palette.ink, fontWeight: '900', marginTop: 22, marginBottom: 10 }, count: { color: palette.muted, fontSize: 14, fontWeight: '700' },
  title: { fontSize: 18, color: palette.ink, fontWeight: '900' }, copy: { color: palette.muted, lineHeight: 21, marginTop: 6 }, link: { color: palette.purple, fontWeight: '800', marginTop: 10 }, price: { color: palette.purple, fontWeight: '900', fontSize: 20, marginTop: 10 }, old: { color: palette.muted, fontSize: 14, textDecorationLine: 'line-through' }, saving: { color: palette.green, fontWeight: '700', marginTop: 6 },
});
