export type ReservationOffer = { id: string; remaining_quantity: number };
export type ReservationSlot = { id: string; available_capacity: number };
export type ReservationSession = { access_token: string; expires_at: number };

type ReservationResponse = { reservation_id?: unknown; amount_due?: unknown };
type ReservationRequest = {
  method: 'POST';
  headers: { 'Idempotency-Key': string };
  body: string;
};

export type ReservationApi = <T>(
  path: string,
  options: ReservationRequest,
  token?: string,
) => Promise<T>;

export type DiningReservationInput = {
  offer: ReservationOffer | null;
  selectedSlot: ReservationSlot | null;
  quantity: string;
  session: ReservationSession | null;
  busy: boolean;
};

export type DiningReservationDependencies = {
  api: ReservationApi;
  getIdempotencyKey: (intent: string) => string;
  navigate: (path: string) => void;
  setBusy: (busy: boolean) => void;
  setError: (message: string) => void;
  clearSession?: () => void;
  trace?: (stage: string, details: Record<string, unknown>) => void;
};

export async function submitDiningReservation(
  input: DiningReservationInput,
  dependencies: DiningReservationDependencies,
): Promise<boolean> {
  const { offer, selectedSlot, session, busy } = input;
  const count = Number(input.quantity);

  dependencies.trace?.('handler_enter', {
    offerId: offer?.id ?? null,
    selectedSlotId: selectedSlot?.id ?? null,
    guestCount: count,
    hasSession: Boolean(session),
    busy,
  });

  if (!session) {
    dependencies.trace?.('validation_rejected', { reason: 'session_required' });
    dependencies.setError('Start a local demo session before making a reservation.');
    dependencies.navigate('/auth');
    return false;
  }
  if (!Number.isFinite(session.expires_at) || session.expires_at <= Date.now()) {
    dependencies.clearSession?.();
    dependencies.setError('Your local demo session expired. Start a new session before reserving.');
    dependencies.navigate('/auth');
    return false;
  }
  if (busy) {
    dependencies.trace?.('validation_rejected', { reason: 'request_already_in_progress' });
    return false;
  }
  if (!offer || !selectedSlot) {
    dependencies.trace?.('validation_rejected', { reason: 'offer_or_slot_missing' });
    dependencies.setError('Choose an available time slot first.');
    return false;
  }
  if (!Number.isInteger(count) || count < 1 || count > 12) {
    dependencies.trace?.('validation_rejected', { reason: 'guest_count_invalid' });
    dependencies.setError('Choose between 1 and 12 guests.');
    return false;
  }
  if (count > selectedSlot.available_capacity) {
    dependencies.trace?.('validation_rejected', { reason: 'slot_capacity_insufficient' });
    dependencies.setError(`This time slot has capacity for ${selectedSlot.available_capacity} more guests.`);
    return false;
  }
  if (count > offer.remaining_quantity) {
    dependencies.trace?.('validation_rejected', { reason: 'offer_capacity_insufficient' });
    dependencies.setError(`Only ${offer.remaining_quantity} guests remain for this offer.`);
    return false;
  }

  const intent = `${offer.id}:${selectedSlot.id}:${count}`;
  const idempotencyKey = dependencies.getIdempotencyKey(intent);
  if (!idempotencyKey.trim()) {
    dependencies.trace?.('validation_rejected', { reason: 'idempotency_key_missing' });
    dependencies.setError('Could not prepare this reservation. Please try again.');
    return false;
  }

  dependencies.setBusy(true);
  dependencies.setError('');
  try {
    dependencies.trace?.('request_dispatch', {
      offerId: offer.id,
      selectedSlotId: selectedSlot.id,
      guestCount: count,
      idempotencyKeyPresent: true,
    });
    const booking = await dependencies.api<ReservationResponse>(
      `/marketplace/offers/${encodeURIComponent(offer.id)}/reserve`,
      {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey },
        body: JSON.stringify({ capacity_window_id: selectedSlot.id, quantity: count }),
      },
      session.access_token,
    );

    if (typeof booking?.reservation_id !== 'string' || typeof booking.amount_due !== 'string') {
      throw new Error('The reservation response was incomplete. Please try again.');
    }

    const checkoutPath = `/checkout?kind=dining&id=${encodeURIComponent(booking.reservation_id)}&amount=${encodeURIComponent(booking.amount_due)}`;
    dependencies.trace?.('checkout_navigation', {
      hasReservationId: Boolean(booking.reservation_id),
      amountPresent: Boolean(booking.amount_due),
    });
    dependencies.navigate(checkoutPath);
    return true;
  } catch (error) {
    const unauthorized = typeof error === 'object' && error !== null && 'status' in error && error.status === 401;
    if (unauthorized) {
      dependencies.clearSession?.();
      dependencies.navigate('/auth');
    }
    const message = unauthorized
      ? 'Your local demo session is no longer valid. Start a new session and try again.'
      : error instanceof Error ? error.message : 'Reservation failed. Please try again.';
    dependencies.trace?.('request_failed', {
      errorType: error instanceof Error ? error.name : 'UnknownError',
    });
    dependencies.setError(message);
    return false;
  } finally {
    dependencies.setBusy(false);
  }
}
