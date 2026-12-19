import type { CustomerSession } from '@/services/api';

export type CustomerSessionApi = <T>(path: string, options?: RequestInit, token?: string) => Promise<T>;

const MAX_DEMO_SESSION_SECONDS = 60 * 60;
let rejectedSessionHandler: (() => void) | null = null;

export function registerRejectedCustomerSessionHandler(handler: () => void): () => void {
  rejectedSessionHandler = handler;
  return () => {
    if (rejectedSessionHandler === handler) rejectedSessionHandler = null;
  };
}

export function clearRejectedCustomerSession(): void {
  rejectedSessionHandler?.();
}

/** Validate the server-issued demo session and prove it is accepted by the customer guard. */
export async function authenticateDemoCustomerSession(
  request: CustomerSessionApi,
  now = Date.now(),
  credentials?: { email: string; password: string },
): Promise<CustomerSession> {
  const response = await request<unknown>(credentials ? '/auth/customer/demo-login' : '/auth/customer/demo-session', {
    method: 'POST',
    ...(credentials ? { body: JSON.stringify(credentials) } : {}),
  });
  if (!response || typeof response !== 'object') {
    throw new Error('The local demo session response was invalid.');
  }

  const value = response as Record<string, unknown>;
  const customer = value.customer;
  if (
    typeof value.access_token !== 'string' || !value.access_token.trim() ||
    typeof value.token_type !== 'string' || value.token_type.toLowerCase() !== 'bearer' ||
    typeof value.expires_in !== 'number' || !Number.isInteger(value.expires_in) ||
    value.expires_in <= 0 || value.expires_in > MAX_DEMO_SESSION_SECONDS ||
    value.mode !== 'local_demo_only' || !customer || typeof customer !== 'object' ||
    typeof (customer as Record<string, unknown>).id !== 'string' ||
    (customer as Record<string, unknown>).status !== 'active'
  ) {
    throw new Error('The local demo session response was invalid.');
  }

  const session: CustomerSession = {
    access_token: value.access_token,
    token_type: value.token_type,
    expires_in: value.expires_in,
    expires_at: now + value.expires_in * 1000,
    mode: 'local_demo_only',
    customer: {
      id: (customer as Record<string, string>).id,
      status: 'active',
    },
  };

  const verified = await request<{ id?: unknown; status?: unknown; mode?: unknown }>(
    '/auth/customer/me',
    {},
    session.access_token,
  );
  if (
    verified.id !== session.customer.id || verified.status !== 'active' ||
    verified.mode !== 'local_demo_only'
  ) {
    throw new Error('The local demo session could not be verified. Start a new session.');
  }
  return session;
}

export function isCustomerSessionUsable(session: CustomerSession | null, now = Date.now()): session is CustomerSession {
  return Boolean(
    session && session.mode === 'local_demo_only' &&
    typeof session.access_token === 'string' && session.access_token.length > 0 &&
    Number.isFinite(session.expires_at) && session.expires_at > now,
  );
}

/** Session storage is deliberately process-memory-only; sign-out/restart clears it. */
export function createInMemoryCustomerSessionStore() {
  let current: CustomerSession | null = null;
  return {
    get: () => current,
    set: (session: CustomerSession) => { current = session; },
    clear: () => { current = null; },
  };
}
