import { Platform } from 'react-native';
import { clearRejectedCustomerSession } from '@/services/customer-session';

export type CustomerSession = {
  access_token: string;
  token_type: string;
  expires_in: number;
  /** Client-only absolute expiry; never persisted outside app memory. */
  expires_at: number;
  mode: 'local_demo_only';
  customer: { id: string; status: string };
};

export type Offer = {
  id: string;
  title: string;
  store_name: string;
  city: string | null;
  original_price: string;
  offer_price: string;
  discount_percent: string;
  remaining_quantity: number;
  expires_at: string;
  store_id: string;
};

export type Movie = {
  id: string;
  title: string;
  synopsis: string | null;
  language: string;
  duration_minutes: number;
  rating: string | null;
  genre: string | null;
  poster_url: string | null;
  upcoming_showtime_count?: number;
  starting_price?: string | null;
};

const configuredApiUrl = process.env.EXPO_PUBLIC_API_URL;
const API_TIMEOUT_MS = 15_000;

function normalizeApiBase(value: string | undefined): string | null {
  const trimmed = value?.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (
      !['http:', 'https:'].includes(parsed.protocol) ||
      parsed.username || parsed.password || parsed.search || parsed.hash
    ) return null;
    return `${parsed.origin}${parsed.pathname.replace(/\/+$/, '')}`;
  } catch {
    return null;
  }
}

const API_BASE = configuredApiUrl === undefined || configuredApiUrl.trim() === ''
  ? Platform.OS === 'web' ? 'http://127.0.0.1:8000/api/v1' : null
  : normalizeApiBase(configuredApiUrl);

function safeDiagnosticUrl(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    const safePath = parsed.pathname.replace(
      /\/[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}(?=\/|$)/gi,
      '/:id',
    );
    // URL.origin strips user-info; omit query and fragment to avoid logging
    // arbitrary user input or sensitive parameters.
    return `${parsed.origin}${safePath}`;
  } catch {
    return '[invalid-api-url]';
  }
}

function diagnostic(method: string, url: string, details: Record<string, unknown>): void {
  if (__DEV__) console.info('[KhaaliNahi API]', { method, url: safeDiagnosticUrl(url), ...details });
}

export class ApiError extends Error {
  constructor(message: string, public readonly status: number) {
    super(message);
    this.name = 'ApiError';
  }
}

export async function api<T>(path: string, options: RequestInit = {}, token?: string): Promise<T> {
  if (!API_BASE) {
    diagnostic(options.method ?? 'GET', configuredApiUrl ?? '', {
      status: null,
      category: configuredApiUrl?.trim() ? 'invalid_api_url' : 'missing_api_url',
    });
    throw new ApiError(
      configuredApiUrl?.trim()
        ? 'EXPO_PUBLIC_API_URL must be an HTTP(S) base URL without credentials, query parameters, or a fragment.'
        : 'Set EXPO_PUBLIC_API_URL to the computer’s LAN address for a physical Android phone, or http://10.0.2.2:8000/api/v1 for the Android emulator, then restart Expo.',
      0,
    );
  }
  if (Platform.OS === 'android' && configuredApiUrl && /\/\/(localhost|127\.0\.0\.1)(:|\/|$)/i.test(configuredApiUrl)) {
    diagnostic(options.method ?? 'GET', configuredApiUrl, {
      status: null,
      category: 'android_loopback_url',
    });
    throw new ApiError(
      'Android cannot reach a backend through localhost. Use http://10.0.2.2:8000/api/v1 for the emulator or the computer’s LAN address for a physical phone.',
      0,
    );
  }
  const headers = new Headers(options.headers);
  headers.set('Accept', 'application/json');
  if (options.body) headers.set('Content-Type', 'application/json');
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const method = (options.method ?? (options.body ? 'POST' : 'GET')).toUpperCase();
  const requestUrl = `${API_BASE}${path}`;
  diagnostic(method, requestUrl, {
    category: 'request',
    status: null,
    authorizationPresent: Boolean(token),
  });
  const timeoutController = new AbortController();
  const callerSignal = options.signal;
  const abortFromCaller = () => timeoutController.abort();
  if (callerSignal?.aborted) {
    timeoutController.abort();
  } else {
    callerSignal?.addEventListener('abort', abortFromCaller, { once: true });
  }
  const timeoutHandle = setTimeout(() => timeoutController.abort(), API_TIMEOUT_MS);
  let response: Response;
  try {
    response = await fetch(requestUrl, {
      ...options,
      headers,
      signal: timeoutController.signal,
    });
  } catch (error) {
    const callerCancelled = callerSignal?.aborted === true;
    const timedOut = timeoutController.signal.aborted && !callerCancelled;
    const errorType = error instanceof Error ? error.name : 'UnknownError';
    diagnostic(method, requestUrl, {
      status: null,
      category: callerCancelled
        ? 'caller_cancelled'
        : timedOut
          ? 'timeout'
          : errorType === 'TypeError'
            ? 'network_rejected'
            : 'fetch_error',
      errorType,
    });
    throw new ApiError(
      callerCancelled
        ? 'This request was cancelled.'
        : timedOut
          ? 'KhaaliNahi did not respond within 15 seconds. Check the backend and local network.'
          : 'Cannot reach KhaaliNahi. Check the Android local-network permission, backend address, and Wi-Fi connection.',
      0,
    );
  } finally {
    clearTimeout(timeoutHandle);
    callerSignal?.removeEventListener('abort', abortFromCaller);
  }
  diagnostic(method, requestUrl, {
    status: response.status,
    category: response.ok ? 'http_success' : 'http_error',
  });
  if (!response.ok) {
    if (token && response.status === 401) clearRejectedCustomerSession();
    let message = 'Something went wrong. Please try again.';
    try {
      const body = (await response.json()) as { detail?: string };
      if (typeof body.detail === 'string') message = body.detail;
    } catch { /* Keep the generic message for non-JSON errors. */ }
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  try {
    return (await response.json()) as T;
  } catch {
    diagnostic(method, requestUrl, { status: response.status, category: 'invalid_json' });
    throw new ApiError('KhaaliNahi returned an unreadable response.', response.status);
  }
}

export function newIdempotencyKey(): string {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
}

