import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

import { submitDiningReservation } from '../src/services/dining-reservation.ts';
import { authenticateDemoCustomerSession, clearRejectedCustomerSession, createInMemoryCustomerSessionStore, isCustomerSessionUsable, registerRejectedCustomerSessionHandler } from '../src/services/customer-session.ts';

const validInput = () => ({
  offer: { id: 'offer-synthetic-1', remaining_quantity: 30 },
  selectedSlot: { id: 'slot-synthetic-1', available_capacity: 12 },
  quantity: '2',
  session: { access_token: 'synthetic-session-token', expires_at: Date.now() + 60_000 },
  busy: false,
});

test('Dining screen lets a child button receive taps while the guest keyboard is open', () => {
  const screen = readFileSync(new URL('../src/app/dining/[offerId].tsx', import.meta.url), 'utf8');
  assert.match(screen, /<ScrollView\s+keyboardShouldPersistTaps="handled"/);
  assert.match(screen, /onPressIn=\{\(\) => traceReserve\('button_press_in'/);
  assert.match(screen, /onPress=\{reserve\}/);
});

function harness(apiImplementation = async () => ({ reservation_id: 'reservation-1', amount_due: '1120.00' })) {
  const calls = { requests: [], routes: [], busy: [], errors: [], traces: [] };
  const dependencies = {
    api: async (...args) => {
      calls.requests.push(args);
      return apiImplementation(...args);
    },
    getIdempotencyKey: (intent) => {
      calls.intent = intent;
      return 'stable-idempotency-key';
    },
    navigate: (path) => calls.routes.push(path),
    setBusy: (value) => calls.busy.push(value),
    setError: (message) => calls.errors.push(message),
    trace: (stage, details) => calls.traces.push({ stage, details }),
  };
  return { calls, dependencies };
}

test('reservation handler dispatches authenticated idempotent request and opens checkout', async () => {
  const { calls, dependencies } = harness();
  const completed = await submitDiningReservation(validInput(), dependencies);

  assert.equal(completed, true);
  assert.equal(calls.intent, 'offer-synthetic-1:slot-synthetic-1:2');
  assert.deepEqual(calls.requests[0], [
    '/marketplace/offers/offer-synthetic-1/reserve',
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'stable-idempotency-key' },
      body: JSON.stringify({ capacity_window_id: 'slot-synthetic-1', quantity: 2 }),
    },
    'synthetic-session-token',
  ]);
  assert.deepEqual(calls.routes, ['/checkout?kind=dining&id=reservation-1&amount=1120.00']);
  assert.deepEqual(calls.busy, [true, false]);
  assert.deepEqual(calls.errors, ['']);
});

test('demo login verifies the backend-issued customer token before returning a session', async () => {
  const calls = [];
  const request = async (path, options, token) => {
    calls.push({ path, options, token });
    if (path === '/auth/customer/demo-session') {
      return {
        access_token: 'server-issued-synthetic-token', token_type: 'bearer',
        expires_in: 1800, mode: 'local_demo_only',
        customer: { id: 'consumer-synthetic-1', status: 'active' },
      };
    }
    return { id: 'consumer-synthetic-1', status: 'active', mode: 'local_demo_only' };
  };

  const session = await authenticateDemoCustomerSession(request, 1_000);
  assert.deepEqual(calls.map(({ path }) => path), [
    '/auth/customer/demo-session', '/auth/customer/me',
  ]);
  assert.equal(calls[1].token, 'server-issued-synthetic-token');
  assert.equal(session.expires_at, 1_801_000);
});

test('Continue in demo mode invokes the verified demo-login flow instead of only navigating', () => {
  const home = readFileSync(new URL('../src/app/(tabs)/home.tsx', import.meta.url), 'utf8');
  assert.match(home, /await signInDemo\(\)/);
  assert.match(home, /onPress=\{continueInDemoMode\}/);
});

test('session remains in app-memory storage until sign-out and expires on schedule', () => {
  const store = createInMemoryCustomerSessionStore();
  const session = {
    access_token: 'synthetic-session-token', token_type: 'bearer', expires_in: 10,
    expires_at: 5_000, mode: 'local_demo_only',
    customer: { id: 'consumer-synthetic-1', status: 'active' },
  };
  assert.equal(store.get(), null);
  store.set(session);
  assert.equal(store.get(), session);
  assert.equal(isCustomerSessionUsable(store.get(), 4_999), true);
  assert.equal(isCustomerSessionUsable(store.get(), 5_000), false);
  store.clear();
  assert.equal(store.get(), null);
});

test('a rejected bearer session clears the registered app session without exposing token data', () => {
  let cleared = 0;
  const unregister = registerRejectedCustomerSessionHandler(() => { cleared += 1; });
  clearRejectedCustomerSession();
  assert.equal(cleared, 1);
  unregister();
  clearRejectedCustomerSession();
  assert.equal(cleared, 1);
});

test('expired session is rejected locally and never sent to reservation API', async () => {
  const { calls, dependencies } = harness();
  const input = { ...validInput(), session: { access_token: 'expired-synthetic-token', expires_at: 1 } };
  let cleared = 0;
  dependencies.clearSession = () => { cleared += 1; };
  assert.equal(await submitDiningReservation(input, dependencies), false);
  assert.equal(calls.requests.length, 0);
  assert.equal(cleared, 1);
  assert.deepEqual(calls.routes, ['/auth']);
  assert.match(calls.errors[0], /session expired/i);
});

test('reservation authorization rejection clears the stale session and asks for sign-in again', async () => {
  const { calls, dependencies } = harness(async () => {
    const error = new Error('Customer authentication required.');
    error.status = 401;
    throw error;
  });
  let cleared = 0;
  dependencies.clearSession = () => { cleared += 1; };
  assert.equal(await submitDiningReservation(validInput(), dependencies), false);
  assert.equal(calls.requests.length, 1);
  assert.equal(cleared, 1);
  assert.deepEqual(calls.routes, ['/auth']);
  assert.match(calls.errors[1], /session is no longer valid/i);
  assert.deepEqual(calls.busy, [true, false]);
});

test('missing session routes to demo authentication without sending a reservation', async () => {
  const { calls, dependencies } = harness();
  const input = { ...validInput(), session: null };

  assert.equal(await submitDiningReservation(input, dependencies), false);
  assert.equal(calls.requests.length, 0);
  assert.deepEqual(calls.routes, ['/auth']);
  assert.match(calls.errors[0], /demo session/i);
  assert.deepEqual(calls.busy, []);
});

test('invalid or insufficient capacity is rejected before API dispatch', async () => {
  const { calls, dependencies } = harness();
  const input = { ...validInput(), selectedSlot: { id: 'slot-synthetic-1', available_capacity: 1 } };

  assert.equal(await submitDiningReservation(input, dependencies), false);
  assert.equal(calls.requests.length, 0);
  assert.match(calls.errors[0], /capacity/i);
  assert.deepEqual(calls.busy, []);
});

test('missing slot, invalid guest count, and exhausted offer never dispatch', async (context) => {
  const cases = [
    { input: { ...validInput(), selectedSlot: null }, error: /time slot/i },
    { input: { ...validInput(), quantity: '13' }, error: /between 1 and 12/i },
    { input: { ...validInput(), offer: { id: 'offer-synthetic-1', remaining_quantity: 1 } }, error: /remain/i },
  ];
  for (const item of cases) {
    await context.test(item.error.source, async () => {
      const { calls, dependencies } = harness();
      assert.equal(await submitDiningReservation(item.input, dependencies), false);
      assert.equal(calls.requests.length, 0);
      assert.match(calls.errors[0], item.error);
      assert.deepEqual(calls.busy, []);
    });
  }
});

test('API failure is displayed and busy state is always reset', async () => {
  const { calls, dependencies } = harness(async () => { throw new Error('Capacity changed. Select another slot.'); });

  assert.equal(await submitDiningReservation(validInput(), dependencies), false);
  assert.deepEqual(calls.errors, ['', 'Capacity changed. Select another slot.']);
  assert.deepEqual(calls.busy, [true, false]);
  assert.deepEqual(calls.routes, []);
});

test('incomplete success payload does not navigate to checkout', async () => {
  const { calls, dependencies } = harness(async () => ({ reservation_id: 'reservation-1' }));

  assert.equal(await submitDiningReservation(validInput(), dependencies), false);
  assert.deepEqual(calls.routes, []);
  assert.match(calls.errors[1], /response was incomplete/i);
  assert.deepEqual(calls.busy, [true, false]);
});

test('six customer destinations are registered with visible tab labels', () => {
  const tabs = readFileSync(new URL('../src/components/app-tabs.tsx', import.meta.url), 'utf8');
  const webTabs = readFileSync(new URL('../src/components/app-tabs.web.tsx', import.meta.url), 'utf8');
  for (const destination of ['Home', 'Dining', 'Offers', 'Movies', 'Bookings', 'Profile']) {
    assert.match(tabs, new RegExp(`label: '${destination}'`));
  }
  assert.match(tabs, /<TabSlot/);
  assert.match(tabs, /accessibilityState=\{\{ selected: focused \}\}/);
  assert.match(webTabs, /name="offers" href=\{'\/offers' as never\}/);
});

test('dining discovery uses backend restaurants and offer detail route', () => {
  const dining = readFileSync(new URL('../src/app/(tabs)/dining.tsx', import.meta.url), 'utf8');
  const restaurant = readFileSync(new URL('../src/app/restaurants/[storeId].tsx', import.meta.url), 'utf8');
  assert.match(dining, /api<Restaurant\[]>\(`\/marketplace\/stores/);
  assert.match(dining, /api<Offer\[]>\(`\/marketplace\/offers/);
  assert.match(restaurant, /api<RestaurantDetail>\(`\/marketplace\/stores\/\$\{storeId\}`\)/);
  assert.ok(restaurant.includes('pushRoute(`/dining/${offer.id}`)'));
});

test('movie seat selection is interactive and booking uses server hold before summary', () => {
  const seats = readFileSync(new URL('../src/app/movies/showtime/[showtimeId].tsx', import.meta.url), 'utf8');
  const summary = readFileSync(new URL('../src/app/movie-booking-summary.tsx', import.meta.url), 'utf8');
  assert.match(seats, /<Pressable[^>]+onPress=\{\(\)=>toggle\(seat\)\}/);
  assert.match(seats, /\/movies\/bookings/);
  assert.match(seats, /\/movie-booking-summary\?id=/);
  assert.match(summary, /\/movies\/bookings\/\$\{id\}/);
  assert.match(summary, /\/checkout\?kind=movie&id=/);
});

test('checkout loads server-authoritative amount and requires pending booking', () => {
  const checkout = readFileSync(new URL('../src/app/checkout.tsx', import.meta.url), 'utf8');
  assert.match(checkout, /\/marketplace\/reservations\/\$\{id\}/);
  assert.match(checkout, /\/movies\/bookings\/\$\{id\}/);
  assert.match(checkout, /booking\.status!=='pending'/);
  assert.match(checkout, /₹\{booking\.amount\}/);
  assert.doesNotMatch(checkout, /₹\{amount/);
});
