import React, { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react';

import { api, CustomerSession } from '@/services/api';
import { authenticateDemoCustomerSession, createInMemoryCustomerSessionStore, registerRejectedCustomerSessionHandler } from '@/services/customer-session';

type SessionContextValue = {
  session: CustomerSession | null;
  loading: boolean;
  signInDemo: (credentials?: { email: string; password: string }) => Promise<void>;
  signOut: () => void;
};

const SessionContext = createContext<SessionContextValue | null>(null);

export function CustomerSessionProvider({ children }: React.PropsWithChildren) {
  const [session, setSession] = useState<CustomerSession | null>(null);
  const [loading, setLoading] = useState(false);
  const store = useRef(createInMemoryCustomerSessionStore());

  useEffect(() => registerRejectedCustomerSessionHandler(() => {
    store.current.clear();
    setSession(null);
  }), []);

  async function signInDemo(credentials?: { email: string; password: string }) {
    setLoading(true);
    try {
      const created = await authenticateDemoCustomerSession(api, Date.now(), credentials);
      store.current.set(created);
      setSession(created);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!session) return undefined;
    const delay = Math.max(0, session.expires_at - Date.now());
    const timer = setTimeout(() => {
      store.current.clear();
      setSession(null);
    }, delay);
    return () => clearTimeout(timer);
  }, [session]);

  const value = useMemo(() => ({
    session,
    loading,
    signInDemo,
    signOut: () => { store.current.clear(); setSession(null); },
  }), [session, loading]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useCustomerSession() {
  const value = useContext(SessionContext);
  if (!value) throw new Error('CustomerSessionProvider is missing.');
  return value;
}
