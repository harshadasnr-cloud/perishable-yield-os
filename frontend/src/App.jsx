
import { useCallback, useEffect, useState } from 'react'
import {
  ShoppingBag, Ticket, LayoutDashboard, RefreshCw,
  Plus, MapPin, CheckCircle2, CreditCard, Tag,
  Utensils, LoaderCircle, TrendingUp, Package, IndianRupee, LogOut
} from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { Html5QrcodeScanner } from 'html5-qrcode'
import './App.css'

const API = '/api/v1/marketplace'

const CONSUMER_ID = '2b4401d9-ba99-490f-bc35-114248f363f6'
const asLocalDateTimeInput = date => {
  const localDate = new Date(date.getTime() - date.getTimezoneOffset() * 60000)
  return localDate.toISOString().slice(0, 16)
}

function App() {
  const [page, setPage] = useState('overview')
  const [offers, setOffers] = useState([])
  const [stores, setStores] = useState([])
  const [merchantReservations, setMerchantReservations] = useState([])
  const [reservationsLoading, setReservationsLoading] = useState(false)
  const [selectedStoreId, setSelectedStoreId] = useState('')
  const [analytics, setAnalytics] = useState(null)
  const [forecast, setForecast] = useState(null)
  const [authToken, setAuthToken] = useState(() => sessionStorage.getItem('khaalinahi.merchant.token') || '')
  const [merchant, setMerchant] = useState(null)
  const [authChecking, setAuthChecking] = useState(true)
  const [authMode, setAuthMode] = useState('login')
  const [authForm, setAuthForm] = useState({
    full_name: '', email: '', password: '', legal_name: '', brand_name: '', vertical: 'restaurant',
  })
  const [storeForm, setStoreForm] = useState({ display_name: '', store_code: '', city: '', address_line: '', latitude: '', longitude: '' })
  const [capacityResource, setCapacityResource] = useState(null)
  const [capacityForm, setCapacityForm] = useState({
    name: 'Dining tables',
    starts_at: asLocalDateTimeInput(new Date(Date.now() + 60 * 60 * 1000)),
    ends_at: asLocalDateTimeInput(new Date(Date.now() + 2 * 60 * 60 * 1000)),
    total_capacity: 10,
  })
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [reservation, setReservation] = useState(null)
  const [busy, setBusy] = useState(false)
  const [redeemCode, setRedeemCode] = useState('')
  const [redeemResult, setRedeemResult] = useState('')
  const [scannerActive, setScannerActive] = useState(false)

  const [offerForm, setOfferForm] = useState({
    title: 'Fresh Bites Special',
    description: 'Limited-time discounted dining offer',
    original_price: 1000,
    discount_percent: 10,
    quantity_available: 10,
    starts_at: asLocalDateTimeInput(new Date(Date.now() + 15 * 60 * 1000)),
    expires_at: asLocalDateTimeInput(new Date(Date.now() + 24 * 60 * 60 * 1000)),
  })

  async function request(path, options = {}) {
    const response = await fetch(`${API}${path}`, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...(authToken ? { Authorization: `Bearer ${authToken}` } : {}),
        ...options.headers,
      },
    })

    const data = await response.json().catch(() => ({}))

    if (!response.ok) {
      throw new Error(
        data.detail || data.message || `Request failed (${response.status})`
      )
    }

    return data
  }

  async function loadOffers() {
    setLoading(true)
    try {
      const data = await request('/offers')
      setOffers(data)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  async function loadStores() {
    if (!merchant?.merchant_id) return
    try {
      const data = await request(`/merchant/stores?merchant_id=${encodeURIComponent(merchant.merchant_id)}`)
      setStores(data)
      setSelectedStoreId(current => data.some(store => store.id === current) ? current : (data[0]?.id || ''))
    } catch (err) {
      setError(`Stores: ${err.message}`)
    }
  }

  async function loadAnalytics() {
    if (!merchant?.merchant_id) return
    try {
      const data = await request(`/analytics/summary?merchant_id=${encodeURIComponent(merchant.merchant_id)}`)
      setAnalytics(data)
    } catch (err) {
      setError(`Analytics: ${err.message}`)
    }
  }

  async function loadForecast() {
    if (!merchant?.merchant_id) return
    try {
      const data = await request(`/analytics/forecast?merchant_id=${encodeURIComponent(merchant.merchant_id)}`)
      setForecast(data)
    } catch (err) {
      setError(`Forecast: ${err.message}`)
    }
  }

  async function loadMerchantReservations() {
    if (!merchant?.merchant_id) return
    setReservationsLoading(true)
    try {
      const data = await request(`/merchant/reservations?merchant_id=${encodeURIComponent(merchant.merchant_id)}`)
      setMerchantReservations(data)
    } catch (err) {
      setError(`Bookings: ${err.message}`)
    } finally {
      setReservationsLoading(false)
    }
  }

  async function refreshDashboard() {
    await Promise.all([loadOffers(), loadStores(), loadAnalytics(), loadForecast()])
  }

  useEffect(() => {
    let cancelled = false
    async function restoreSession() {
      if (!authToken) {
        setAuthChecking(false)
        return
      }
      try {
        const response = await fetch('/api/v1/auth/me', {
          headers: { Authorization: `Bearer ${authToken}` },
        })
        if (!response.ok) throw new Error('Session expired. Please sign in again.')
        const identity = await response.json()
        if (cancelled) return
        setMerchant(identity.memberships?.[0] || null)
        if (!identity.memberships?.length) setError('This account has no merchant workspace yet.')
      } catch (err) {
        sessionStorage.removeItem('khaalinahi.merchant.token')
        if (!cancelled) {
          setAuthToken('')
          setMerchant(null)
          setError(err.message)
        }
      } finally {
        if (!cancelled) setAuthChecking(false)
      }
    }
    restoreSession()
    return () => { cancelled = true }
  }, [authToken])

  useEffect(() => {
    if (!authChecking && authToken && merchant) refreshDashboard()
  }, [authChecking, authToken, merchant?.merchant_id])

  async function submitAuth(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const endpoint = authMode === 'login' ? '/api/v1/auth/merchant/login' : '/api/v1/auth/merchant/register'
      const payload = authMode === 'login'
        ? { email: authForm.email, password: authForm.password }
        : authForm
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      const result = await response.json().catch(() => ({}))
      if (!response.ok) throw new Error(result.detail || `Sign-in failed (${response.status})`)
      if (!result.user?.memberships?.length) throw new Error('This account has no merchant workspace. Use Create account to set one up.')
      sessionStorage.setItem('khaalinahi.merchant.token', result.access_token)
      setMerchant(result.user?.memberships?.[0] || null)
      setAuthToken(result.access_token)
      if (!result.user?.memberships?.length) setError('Account is signed in, but no merchant workspace is linked.')
      setMessage(authMode === 'login' ? 'Signed in to KhaaliNahi Business.' : 'Merchant workspace created. Complete business onboarding to use merchant tools.')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  function signOut() {
    sessionStorage.removeItem('khaalinahi.merchant.token')
    setAuthToken('')
    setMerchant(null)
    setAnalytics(null)
    setForecast(null)
  }

  async function createOffer(event) {
    event.preventDefault()
    setBusy(true)
    setMessage('')
    setError('')

    try {
      const result = await request('/offers', {
        method: 'POST',
        body: JSON.stringify({
          ...offerForm,
          store_id: selectedStoreId,
          original_price: Number(offerForm.original_price),
          discount_percent: Number(offerForm.discount_percent),
          quantity_available: Number(offerForm.quantity_available),
          starts_at: new Date(offerForm.starts_at).toISOString(),
          expires_at: new Date(offerForm.expires_at).toISOString(),
        }),
      })

      setMessage(`Offer published! New price: ₹${result.offer_price}`)
      await refreshDashboard()
      setPage('offers')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function createStore(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await request('/stores', {
        method: 'POST',
        body: JSON.stringify({
          ...storeForm,
          merchant_id: merchant.merchant_id,
          latitude: Number(storeForm.latitude),
          longitude: Number(storeForm.longitude),
        }),
      })
      setMessage(`Store ${result.display_name} created.`)
      setStoreForm({ display_name: '', store_code: '', city: '', address_line: '', latitude: '', longitude: '' })
      await loadStores()
      setPage('create')
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function createCapacitySlot(event) {
    event.preventDefault()
    if (!selectedStoreId) {
      setError('Add a store before creating capacity.')
      return
    }
    setBusy(true)
    setError('')
    setMessage('')
    try {
      let resource = capacityResource
      if (!resource || resource.store_id !== selectedStoreId) {
        resource = await request('/capacity', {
          method: 'POST',
          body: JSON.stringify({
            store_id: selectedStoreId,
            name: capacityForm.name,
            resource_type: 'table',
            unit: 'place',
          }),
        })
        setCapacityResource(resource)
      }
      const window = await request('/capacity/windows', {
        method: 'POST',
        body: JSON.stringify({
          resource_id: resource.id,
          starts_at: new Date(capacityForm.starts_at).toISOString(),
          ends_at: new Date(capacityForm.ends_at).toISOString(),
          total_capacity: Number(capacityForm.total_capacity),
        }),
      })
      setMessage(`Capacity slot created with ${window.available_capacity} places. Open the customer app to make a demo booking.`)
      await loadAnalytics()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function reserveOffer(offerId) {
    setBusy(true)
    setError('')
    setMessage('')

    try {
      const result = await request(`/offers/${offerId}/reserve`, {
        method: 'POST',
        body: JSON.stringify({
          consumer_id: CONSUMER_ID,
          quantity: 1,
        }),
      })

      setReservation(result)
      setMessage('Offer reserved. Complete payment to confirm your booking.')
      await refreshDashboard()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function payReservation() {
    if (!reservation) return

    setBusy(true)
    setError('')

    try {
      const result = await request(
        `/reservations/${reservation.reservation_id}/pay`,
        { method: 'POST' }
      )

      setReservation({ ...reservation, ...result })
      setMessage('Payment successful! Your reservation is confirmed.')
      await loadAnalytics()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleQrScan = useCallback((decodedText) => {
    setRedeemCode(decodedText.trim())
    setRedeemResult('QR code detected. Verify the reservation to complete check-in.')
    setScannerActive(false)
  }, [])

  async function redeemReservation(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setRedeemResult('')

    try {
      const result = await request('/reservations/redeem', {
        method: 'POST',
        body: JSON.stringify({ reservation_code: redeemCode }),
      })

      setRedeemResult(result.message)
      setRedeemCode('')
      setMessage('Reservation redeemed successfully.')
      await Promise.all([loadAnalytics(), loadMerchantReservations()])
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const stats = [
    {
      label: 'Total offers',
      value: analytics?.total_offers ?? 0,
      icon: Tag,
    },
    {
      label: 'Confirmed units',
      value: analytics?.confirmed_units ?? 0,
      icon: ShoppingBag,
    },
    {
      label: 'Redeemed units',
      value: analytics?.redeemed_units ?? 0,
      icon: Ticket,
    },
    {
      label: 'Simulated revenue',
      value: `₹${Number(
        analytics?.simulated_revenue_inr ?? 0
      ).toLocaleString('en-IN')}`,
      icon: CreditCard,
    },
  ]

  const inventoryUtilization = analytics?.total_inventory_units
    ? Math.min(
        100,
        Math.round(
          (analytics.reserved_units / analytics.total_inventory_units) * 100
        )
      )
    : 0

  const totalInventory = Number(analytics?.total_inventory_units ?? 0)
  const reservedUnits = Number(analytics?.reserved_units ?? 0)
  const availableUnits = Math.max(0, totalInventory - reservedUnits)
  const pendingUnits = Number(analytics?.pending_units ?? 0)
  const redeemedUnits = Number(analytics?.redeemed_units ?? 0)
  // confirmed_units includes redeemed units in the backend analytics query.
  const confirmedNotRedeemed = Math.max(
    0,
    Number(analytics?.confirmed_units ?? 0) - redeemedUnits
  )
  const reservationUnits = pendingUnits + confirmedNotRedeemed + redeemedUnits

  if (authChecking) {
    return <div className="auth-shell"><div className="auth-card"><div className="brand-icon-wrap"><img src="/khaalinahi-icon.png" alt="" /></div><h1>KhaaliNahi Business</h1><p>Checking your merchant session…</p></div></div>
  }

  if (!authToken) {
    return (
      <div className="auth-shell">
        <form className="auth-card" onSubmit={submitAuth}>
          <img className="auth-logo" src="/khaalinahi-icon.png" alt="KhaaliNahi" />
          <span className="eyebrow">MERCHANT WORKSPACE</span>
          <h1>{authMode === 'login' ? 'Sign in to KhaaliNahi' : 'Create your merchant account'}</h1>
          <p className="muted">Access your offers, demand forecast and pricing guidance.</p>
          {authMode === 'register' && <>
            <label>Full name<input required minLength="2" value={authForm.full_name} onChange={e => setAuthForm({ ...authForm, full_name: e.target.value })} /></label>
            <label>Business legal name<input required minLength="2" value={authForm.legal_name} onChange={e => setAuthForm({ ...authForm, legal_name: e.target.value })} /></label>
            <label>Brand name<input required minLength="2" value={authForm.brand_name} onChange={e => setAuthForm({ ...authForm, brand_name: e.target.value })} /></label>
            <label>Business type<select value={authForm.vertical} onChange={e => setAuthForm({ ...authForm, vertical: e.target.value })}><option value="restaurant">Restaurant</option><option value="hotel">Hotel</option><option value="cinema">Cinema</option><option value="event">Event</option><option value="salon">Salon</option><option value="multi">Multi-category</option></select></label>
          </>}
          <label>Email<input required type="email" autoComplete="email" value={authForm.email} onChange={e => setAuthForm({ ...authForm, email: e.target.value })} /></label>
          <label>Password<input required type="password" autoComplete={authMode === 'login' ? 'current-password' : 'new-password'} minLength={authMode === 'register' ? 12 : undefined} value={authForm.password} onChange={e => setAuthForm({ ...authForm, password: e.target.value })} />{authMode === 'register' && <small>Use at least 12 characters.</small>}</label>
          {error && <div className="alert error">{error}<button type="button" onClick={() => setError('')}>×</button></div>}
          <button className="primary-btn full-btn" disabled={busy}>{busy ? 'Please wait…' : authMode === 'login' ? 'Sign in' : 'Create account'}</button>
          <button type="button" className="text-btn auth-switch" onClick={() => { setAuthMode(authMode === 'login' ? 'register' : 'login'); setError('') }}>
            {authMode === 'login' ? 'New to KhaaliNahi Business? Create an account' : 'Already registered? Sign in'}
          </button>
        </form>
      </div>
    )
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <img
            className="brand-icon"
            src="/khaalinahi-icon.png"
            alt="KhaaliNahi logo"
          />
          <div>
            <strong>KhaaliNahi</strong>
            <span>BUSINESS DASHBOARD</span>
          </div>
        </div>

        <div className="nav-label">WORKSPACE</div>

        <button
          className={page === 'overview' ? 'nav-item active' : 'nav-item'}
          onClick={() => setPage('overview')}
        >
          <LayoutDashboard size={18} /> Overview
        </button>

        <button
          className={page === 'offers' ? 'nav-item active' : 'nav-item'}
          onClick={() => setPage('offers')}
        >
          <ShoppingBag size={18} /> Marketplace
        </button>

        <button
          className={page === 'forecast' ? 'nav-item active' : 'nav-item'}
          onClick={() => { setPage('forecast'); loadForecast() }}
        >
          <TrendingUp size={18} /> Demand & pricing
        </button>

        <button
          className={page === 'create' ? 'nav-item active' : 'nav-item'}
          onClick={() => setPage('create')}
        >
          <Plus size={18} /> Create offer
        </button>

        <button
          className={page === 'stores' ? 'nav-item active' : 'nav-item'}
          onClick={() => setPage('stores')}
        >
          <MapPin size={18} /> Stores
        </button>

        <button
          className={page === 'capacity' ? 'nav-item active' : 'nav-item'}
          onClick={() => setPage('capacity')}
        >
          <Package size={18} /> Capacity
        </button>

        <button
          className={page === 'bookings' ? 'nav-item active' : 'nav-item'}
          onClick={() => { setPage('bookings'); loadMerchantReservations() }}
        >
          <Ticket size={18} /> Bookings
        </button>

        <button
          className={page === 'redeem' ? 'nav-item active' : 'nav-item'}
          onClick={() => setPage('redeem')}
        >
          <Ticket size={18} /> Redemption
        </button>

        <div className="sidebar-bottom">
          <div className="status-dot"></div>
          <div>
            <strong>Backend connected</strong>
            <span>FastAPI · Local environment</span>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div>
            <span className="eyebrow">KHAALINAHI BUSINESS</span>
            <h1>
              {page === 'overview'
                ? 'Dashboard overview'
                : page === 'offers'
                ? 'Discover offers'
              : page === 'forecast'
                ? 'Demand forecast & pricing'
                : page === 'create'
                ? 'Publish a flash offer'
                : page === 'stores'
                ? 'Manage stores'
                : page === 'capacity'
                ? 'Live capacity'
                : page === 'bookings'
                ? 'Customer bookings'
                : 'Reservation redemption'}
            </h1>
          </div>

          <div className="top-actions">
            {merchant && <span className="merchant-name">{merchant.brand_name}</span>}
            <span className="live-pill"><span></span> System live</span>
            <button className="avatar signout-btn" title="Sign out" onClick={signOut}><LogOut size={17} /></button>
          </div>
        </header>

        {message && (
          <div className="alert success">
            <CheckCircle2 size={18} />
            {message}
            <button onClick={() => setMessage('')}>×</button>
          </div>
        )}

        {error && (
          <div className="alert error">
            {error}
            <button onClick={() => setError('')}>×</button>
          </div>
        )}

        {page === 'forecast' && (
          <section className="form-card forecast-page">
            <div className="section-heading">
              <div>
                <span className="eyebrow">7-DAY BOOKING BASELINE</span>
                <h2>Demand forecast & pricing guidance</h2>
                <p className="muted">Based on your merchant booking history; recommendations are advisory only.</p>
              </div>
              <button className="secondary-btn" onClick={loadForecast}><RefreshCw size={16} /> Refresh forecast</button>
            </div>
            {forecast ? <>
              <div className="stats-grid forecast-stats">
                <div className="stat-card"><span>Projected bookings (next 7 days)</span><strong>{forecast.projected_booked_units}</strong></div>
                <div className="stat-card"><span>Recent 7-day units</span><strong>{forecast.recent_7_day_booked_units}</strong></div>
                <div className="stat-card"><span>Demand trend · confidence</span><strong>{forecast.trend} · {forecast.confidence}</strong></div>
              </div>
              <p className="muted">Method: {forecast.method.replaceAll('_', ' ')} · {forecast.observations} booking records. Automated price changes are off.</p>
              <h3>Active offer recommendations</h3>
              {forecast.pricing_recommendations?.length ? <div className="recommendation-list">
                {forecast.pricing_recommendations.map(item => <article className="recommendation-card" key={item.offer_id}>
                  <div className="recommendation-heading"><div><h3>{item.title}</h3><span className="muted">Current offer price ₹{Number(item.current_offer_price_inr).toFixed(2)}</span></div><span className={`recommendation-badge ${item.action === 'review_small_markdown' ? 'review' : ''}`}>{item.action.replaceAll('_', ' ')}</span></div>
                  <div className="recommendation-metrics"><span>{item.remaining_units} units left</span><span>{item.projected_demand_until_expiry_units} projected bookings before expiry</span><span>{item.projected_sell_through_pct}% projected sell-through</span></div>
                  <p>{item.reason}</p>
                  {item.suggested_markdown_pct > 0 && <p><strong>Suggested markdown to review: up to {item.suggested_markdown_pct}%.</strong></p>}
                  <small>{item.guardrail}</small>
                </article>)}
              </div> : <div className="empty-state"><TrendingUp size={28} /><h3>No active offers to forecast</h3><p>Publish an offer and collect bookings to get offer-level guidance.</p></div>}
            </> : <div className="loading"><LoaderCircle className="spin" /> Loading forecast…</div>}
          </section>
        )}

        {page === 'stores' && (
          <section className="form-card">
            <span className="eyebrow">YOUR MERCHANT LOCATIONS</span>
            <h2>Stores</h2>
            {stores.length > 0 ? <div className="recommendation-list">{stores.map(store => <article className="recommendation-card" key={store.id}><h3>{store.display_name}</h3><p>{store.city || 'City not set'} · {store.vertical}</p></article>)}</div> : <p className="muted">No store locations yet. Add a location to publish offers and start collecting demand data.</p>}
            <form className="offer-form store-form" onSubmit={createStore}>
              <h3>Add a store location</h3>
              <label>Store name<input required value={storeForm.display_name} onChange={e => setStoreForm({ ...storeForm, display_name: e.target.value })} /></label>
              <div className="form-row"><label>Store code<input required value={storeForm.store_code} onChange={e => setStoreForm({ ...storeForm, store_code: e.target.value })} /></label><label>City<input value={storeForm.city} onChange={e => setStoreForm({ ...storeForm, city: e.target.value })} /></label></div>
              <label>Address<input value={storeForm.address_line} onChange={e => setStoreForm({ ...storeForm, address_line: e.target.value })} /></label>
              <div className="form-row"><label>Latitude<input required type="number" min="-90" max="90" step="any" value={storeForm.latitude} onChange={e => setStoreForm({ ...storeForm, latitude: e.target.value })} /></label><label>Longitude<input required type="number" min="-180" max="180" step="any" value={storeForm.longitude} onChange={e => setStoreForm({ ...storeForm, longitude: e.target.value })} /></label></div>
              <small>Enter the store’s coordinates. These identify the business location for nearby offer discovery.</small>
              <button className="primary-btn full-btn" disabled={busy}>{busy ? 'Saving…' : 'Add store'}</button>
            </form>
          </section>
        )}

        {page === 'capacity' && (
          <section className="form-card">
            <span className="eyebrow">LIVE CAPACITY</span>
            <h2>Create a bookable dining time slot</h2>
            <p className="muted">This creates available places for customers to reserve. The slot must fall within an active offer’s start and expiry times.</p>
            {stores.length ? <form className="offer-form store-form" onSubmit={createCapacitySlot}>
              <label>Store location<select required value={selectedStoreId} onChange={e => { setSelectedStoreId(e.target.value); setCapacityResource(null) }}>{stores.map(store => <option value={store.id} key={store.id}>{store.display_name}{store.city ? ` · ${store.city}` : ''}</option>)}</select></label>
              <label>Capacity resource name<input required value={capacityForm.name} onChange={e => setCapacityForm({ ...capacityForm, name: e.target.value })} /></label>
              <div className="form-row"><label>Slot starts at<input required type="datetime-local" value={capacityForm.starts_at} onChange={e => setCapacityForm({ ...capacityForm, starts_at: e.target.value })} /></label><label>Slot ends at<input required type="datetime-local" value={capacityForm.ends_at} onChange={e => setCapacityForm({ ...capacityForm, ends_at: e.target.value })} /></label></div>
              <label>Available places<input required type="number" min="1" value={capacityForm.total_capacity} onChange={e => setCapacityForm({ ...capacityForm, total_capacity: e.target.value })} /></label>
              <button className="primary-btn full-btn" disabled={busy}>{busy ? 'Creating slot…' : 'Create capacity slot'}</button>
            </form> : <div className="empty-state"><MapPin size={28} /><h3>Add a store first</h3><p>Create a business location before setting capacity.</p><button className="secondary-btn" onClick={() => setPage('stores')}>Open Stores</button></div>}
          </section>
        )}

        {page === 'overview' && (
          <>
            <section className="welcome">
              <div>
                <span className="eyebrow light">MUMBAI · INDIA</span>
                <h2>Turn unused capacity<br />into real revenue.</h2>
                <p>
                  Manage surplus inventory, publish smart offers
                  and connect with nearby customers.
                </p>
                <button
                  className="primary-btn"
                  onClick={() => setPage('create')}
                >
                  <Plus size={17} /> Create flash offer
                </button>
              </div>

              <div className="welcome-art">
                <div className="art-circle"><Utensils size={58} /></div>
                <span className="art-tag">SMART YIELD</span>
              </div>
            </section>

            <section className="stats-grid">
              {stats.map(({ label, value, icon: Icon }) => (
                <div className="stat-card" key={label}>
                  <div className="stat-icon"><Icon size={20} /></div>
                  <span>{label}</span>
                  <strong>{value}</strong>
                </div>
              ))}
            </section>

            <section className="section-heading">
              <div>
                <span className="eyebrow">BUSINESS PERFORMANCE</span>
                <h2>Merchant analytics</h2>
              </div>
              <button className="secondary-btn" onClick={refreshDashboard}>
                <RefreshCw size={16} /> Refresh analytics
              </button>
            </section>

            <section className="stats-grid">
              <div className="stat-card">
                <div className="stat-icon"><Package size={20} /></div>
                <span>Total inventory units</span>
                <strong>{analytics?.total_inventory_units ?? 0}</strong>
              </div>

              <div className="stat-card">
                <div className="stat-icon"><ShoppingBag size={20} /></div>
                <span>Reserved units</span>
                <strong>{analytics?.reserved_units ?? 0}</strong>
              </div>

              <div className="stat-card">
                <div className="stat-icon"><Ticket size={20} /></div>
                <span>Pending units</span>
                <strong>{analytics?.pending_units ?? 0}</strong>
              </div>

              <div className="stat-card">
                <div className="stat-icon"><TrendingUp size={20} /></div>
                <span>Successful payments</span>
                <strong>{analytics?.successful_payments ?? 0}</strong>
              </div>
            </section>

            <section className="form-card analytics-card">
              <div className="section-heading">
                <div>
                  <span className="eyebrow">INVENTORY PERFORMANCE</span>
                  <h2>Inventory utilization</h2>
                </div>
                <strong>{inventoryUtilization}%</strong>
              </div>

              <div className="utilization-track">
                <div
                  className="utilization-fill"
                  style={{ width: `${inventoryUtilization}%` }}
                />
              </div>

              <div className="utilization-labels">
                <span>{reservedUnits} reserved</span>
                <span>{availableUnits} available</span>
              </div>
              <p className="muted">
                Reservation inventory utilization across all offers.
              </p>
            </section>

            <section style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '20px', marginTop: '22px' }}>
              <div className="form-card analytics-card">
                <span className="eyebrow">INVENTORY BREAKDOWN</span>
                <h2>Reserved vs available</h2>
                <p className="muted">Share of total inventory currently reserved.</p>
                <AnalyticsBar
                  label="Reserved"
                  value={reservedUnits}
                  total={totalInventory}
                  color="#6d5dfc"
                />
                <AnalyticsBar
                  label="Available"
                  value={availableUnits}
                  total={totalInventory}
                  color="#16a37b"
                />
                <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: '14px', paddingTop: '12px', borderTop: '1px solid #eeeeF3' }}>
                  <span className="muted">Total inventory</span>
                  <strong>{totalInventory} units</strong>
                </div>
              </div>

              <div className="form-card analytics-card">
                <span className="eyebrow">RESERVATION STATUS</span>
                <h2>Booking breakdown</h2>
                <p className="muted">Units by their current reservation outcome.</p>
                <AnalyticsBar
                  label="Pending payment"
                  value={pendingUnits}
                  total={reservationUnits}
                  color="#e7a23b"
                />
                <AnalyticsBar
                  label="Confirmed, not redeemed"
                  value={confirmedNotRedeemed}
                  total={reservationUnits}
                  color="#5687e8"
                />
                <AnalyticsBar
                  label="Redeemed"
                  value={redeemedUnits}
                  total={reservationUnits}
                  color="#16a37b"
                />
                <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: '14px', paddingTop: '12px', borderTop: '1px solid #eeeeF3' }}>
                  <span className="muted">Total reserved units</span>
                  <strong>{reservationUnits}</strong>
                </div>
              </div>
            </section>

            <section className="section-heading">
              <div>
                <span className="eyebrow">LIVE INVENTORY</span>
                <h2>Recent marketplace offers</h2>
              </div>
              <button
                className="text-btn"
                onClick={() => {
                  setPage('offers')
                  loadOffers()
                }}
              >
                View marketplace →
              </button>
            </section>

            <OfferList
              offers={offers.slice(0, 3)}
              onReserve={reserveOffer}
              busy={busy}
            />
          </>
        )}

        {page === 'offers' && (
          <>
            <section className="section-heading">
              <div>
                <span className="eyebrow">NEARBY DEALS</span>
                <h2>Available right now</h2>
                <p>Discounted capacity from local merchants.</p>
              </div>
              <button className="secondary-btn" onClick={loadOffers}>
                <RefreshCw size={16} /> Refresh
              </button>
            </section>

            {loading ? (
              <div className="loading">
                <LoaderCircle className="spin" /> Loading offers...
              </div>
            ) : (
              <OfferList
                offers={offers}
                onReserve={reserveOffer}
                busy={busy}
              />
            )}
          </>
        )}

        {page === 'create' && (
          <section className="form-card">
            <span className="eyebrow">MERCHANT WORKSPACE</span>
            <h2>Create a flash offer</h2>
            <p className="muted">
              Publish discounted inventory for your nearby customers.
            </p>

            <form onSubmit={createOffer} className="offer-form">
              {stores.length ? <label>Store location<select required value={selectedStoreId} onChange={e => setSelectedStoreId(e.target.value)}>{stores.map(store => <option value={store.id} key={store.id}>{store.display_name}{store.city ? ` · ${store.city}` : ''}</option>)}</select></label> : <div className="info-note"><MapPin size={17} /> Add a store location before publishing your first offer. <button type="button" className="text-btn" onClick={() => setPage('stores')}>Set up store</button></div>}
              <label>
                Offer title
                <input
                  required
                  value={offerForm.title}
                  onChange={e =>
                    setOfferForm({ ...offerForm, title: e.target.value })
                  }
                />
              </label>

              <label>
                Description
                <textarea
                  value={offerForm.description}
                  onChange={e =>
                    setOfferForm({ ...offerForm, description: e.target.value })
                  }
                />
              </label>

              <div className="form-row">
                <label>
                  Original price (₹)
                  <input
                    type="number"
                    min="1"
                    required
                    value={offerForm.original_price}
                    onChange={e =>
                      setOfferForm({
                        ...offerForm,
                        original_price: e.target.value,
                      })
                    }
                  />
                </label>

                <label>
                  Quantity available
                  <input
                    type="number"
                    min="1"
                    required
                    value={offerForm.quantity_available}
                    onChange={e =>
                      setOfferForm({
                        ...offerForm,
                        quantity_available: e.target.value,
                      })
                    }
                  />
                </label>
                <label>
                  Discount percent
                  <input
                    type="number"
                    min="0.01"
                    max="90"
                    step="0.01"
                    required
                    value={offerForm.discount_percent}
                    onChange={e => setOfferForm({ ...offerForm, discount_percent: e.target.value })}
                  />
                </label>
              </div>

              <div className="form-row">
                <label>
                  Starts at
                  <input
                    type="datetime-local"
                    required
                    value={offerForm.starts_at}
                    onChange={e =>
                      setOfferForm({ ...offerForm, starts_at: e.target.value })
                    }
                  />
                </label>

                <label>
                  Expires at
                  <input
                    type="datetime-local"
                    required
                    value={offerForm.expires_at}
                    onChange={e =>
                      setOfferForm({ ...offerForm, expires_at: e.target.value })
                    }
                  />
                </label>
              </div>

              <div className="info-note">
                <Tag size={17} />
                Your pricing engine automatically calculates the discount
                based on expiry time.
              </div>

                <button className="primary-btn full-btn" disabled={busy || !selectedStoreId}>
                {busy ? 'Publishing...' : 'Publish flash offer'}
              </button>
            </form>
          </section>
        )}

        {page === 'redeem' && (
          <section className="form-card redeem-card">
            <div className="redeem-icon"><Ticket size={30} /></div>
            <span className="eyebrow">MERCHANT CHECK-IN</span>
            <h2>Redeem a reservation</h2>
            <p className="muted">
              Scan the customer's booking QR code or enter the reservation code manually.
            </p>

            <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', margin: '18px 0' }}>
              <button
                type="button"
                className="primary-btn"
                onClick={() => {
                  setRedeemResult('')
                  setScannerActive(active => !active)
                }}
              >
                {scannerActive ? 'Close camera scanner' : 'Scan booking QR'}
              </button>
            </div>

            {scannerActive && (
              <div style={{ margin: '16px 0', padding: '12px', border: '1px solid #e8e8ef', borderRadius: '14px' }}>
                <p className="muted">Allow camera access when your browser asks. Point the camera at the customer's booking QR.</p>
                <QrScanner onScan={handleQrScan} />
              </div>
            )}

            <form onSubmit={redeemReservation} className="offer-form">
              <label>
                Reservation code
                <input
                  required
                  value={redeemCode}
                  onChange={e => setRedeemCode(e.target.value)}
                  placeholder="Enter reservation code"
                />
              </label>

              <button className="primary-btn full-btn" disabled={busy}>
                {busy ? 'Verifying...' : 'Verify & redeem'}
              </button>
            </form>

            {redeemResult && (
              <div className="redeem-success">
                <CheckCircle2 /> {redeemResult}
              </div>
            )}
          </section>
        )}

        {page === 'bookings' && (
          <section>
            <div className="section-heading">
              <div>
                <span className="eyebrow">YOUR STORES</span>
                <h2>Customer bookings</h2>
                <p className="muted">Reservations for your merchant locations. Customer contact details are not shown.</p>
              </div>
              <button className="secondary-btn" onClick={loadMerchantReservations} disabled={reservationsLoading}>
                <RefreshCw size={16} /> {reservationsLoading ? 'Refreshing…' : 'Refresh bookings'}
              </button>
            </div>
            {reservationsLoading ? <div className="loading"><LoaderCircle className="spin" /> Loading bookings…</div> :
              merchantReservations.length ? <div className="merchant-bookings-list">
                {merchantReservations.map(item => <article className="merchant-booking-card" key={item.id}>
                  <div className="merchant-booking-heading">
                    <div><span className="eyebrow">{item.store_name}</span><h3>{item.offer_title}</h3></div>
                    <span className={`booking-status status-${item.status}`}>{item.status}</span>
                  </div>
                  <div className="merchant-booking-details">
                    <span>{item.starts_at ? new Date(item.starts_at).toLocaleString() : 'Time not set'}{item.ends_at ? ` – ${new Date(item.ends_at).toLocaleTimeString()}` : ''}</span>
                    <span>{item.quantity} guest{item.quantity === 1 ? '' : 's'}</span>
                    <strong>₹{Number(item.amount).toFixed(2)}</strong>
                  </div>
                  <div className="merchant-booking-code">Reservation code: <strong>{item.reservation_code}</strong></div>
                  {item.redeemed_at && <p className="muted">Checked in {new Date(item.redeemed_at).toLocaleString()}</p>}
                </article>)}
              </div> : <div className="empty-state"><Ticket size={28} /><h3>No bookings yet</h3><p>Customer reservations for your stores will appear here.</p></div>
            }
          </section>
        )}

        {reservation && (
          <div className="modal-backdrop">
            <div className="booking-modal">
              <button
                className="close-btn"
                onClick={() => setReservation(null)}
              >
                ×
              </button>

              <div className="redeem-icon"><Ticket size={28} /></div>

              <span className="eyebrow">YOUR RESERVATION</span>

              <h2>
                {reservation.payment_status === 'success'
                  ? 'Booking confirmed!'
                  : 'Offer reserved!'}
              </h2>

              <p className="muted">Reservation code</p>

              <div className="reservation-code">
                {reservation.reservation_code}
              </div>

              <div className="booking-meta">
                <span>Status</span>
                <strong>
                  {reservation.reservation_status || reservation.status}
                </strong>
              </div>

              {reservation.payment_status === 'success' && (
                <div className="qr-ticket">
                  <QRCodeSVG
                    value={reservation.reservation_code}
                    size={180}
                    level="H"
                    includeMargin
                  />
                  <strong>Your booking QR</strong>
                  <span>Show this code to the merchant at check-in.</span>
                </div>
              )}

              {reservation.payment_status !== 'success' ? (
                <button
                  className="primary-btn full-btn"
                  onClick={payReservation}
                  disabled={busy}
                >
                  <CreditCard size={17} />
                  {busy ? 'Processing...' : `Pay ₹${reservation.amount_due}`}
                </button>
              ) : (
                <div className="redeem-success">
                  <CheckCircle2 />
                  Payment successful. Show your code to the merchant.
                </div>
              )}
            </div>
          </div>
        )}

        <footer>
          © 2026 KhaaliNahi Business
          <span>
            Real-time perishable yield & hyperlocal proximity platform
          </span>
        </footer>
      </main>
    </div>
  )
}

function QrScanner({ onScan }) {
  useEffect(() => {
    const scanner = new Html5QrcodeScanner(
      'yieldos-qr-reader',
      {
        fps: 10,
        qrbox: { width: 240, height: 240 },
        rememberLastUsedCamera: true,
      },
      false
    )

    scanner.render(
      decodedText => {
        onScan(decodedText)
        scanner.clear().catch(() => {})
      },
      () => {}
    )

    return () => {
      scanner.clear().catch(() => {})
    }
  }, [onScan])

  return <div id="yieldos-qr-reader" style={{ width: '100%' }} />
}

function OfferList({ offers, onReserve, busy }) {
  if (!offers.length) {
    return (
      <div className="empty-state">
        <ShoppingBag size={32} />
        <h3>No offers available</h3>
        <p>Create a flash offer or refresh the marketplace.</p>
      </div>
    )
  }

  return (
    <div className="offers-grid">
      {offers.map(offer => (
        <article className="offer-card" key={offer.id}>
          <div className="offer-image">
            <div className="food-icon"><Utensils size={34} /></div>
            <span className="discount-badge">
              {offer.discount_percent}% OFF
            </span>
          </div>

          <div className="offer-body">
            <div className="offer-location">
              <MapPin size={14} />
              {offer.store_name} · {offer.city}
            </div>

            <h3>{offer.title}</h3>

            <div className="price-row">
              <strong>₹{Number(offer.offer_price).toFixed(0)}</strong>
              <del>₹{Number(offer.original_price).toFixed(0)}</del>
            </div>

            <div className="offer-bottom">
              <span>
                <ShoppingBag size={14} />
                {offer.remaining_quantity} available
              </span>

              <button
                disabled={busy || offer.remaining_quantity < 1}
                onClick={() => onReserve(offer.id)}
              >
                Reserve
              </button>
            </div>
          </div>
        </article>
      ))}
    </div>
  )
}


function AnalyticsBar({ label, value, total, color }) {
  const numericValue = Number(value ?? 0)
  const numericTotal = Number(total ?? 0)
  const percentage = numericTotal > 0
    ? Math.min(100, Math.max(0, (numericValue / numericTotal) * 100))
    : 0

  return (
    <div style={{ marginTop: '18px' }}>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          gap: '12px',
          marginBottom: '8px',
          fontSize: '14px',
        }}
      >
        <span>{label}</span>
        <strong>{numericValue} <span className="muted">({percentage.toFixed(0)}%)</span></strong>
      </div>
      <div
        style={{
          width: '100%',
          height: '10px',
          overflow: 'hidden',
          borderRadius: '999px',
          background: '#ececf2',
        }}
      >
        <div
          style={{
            width: `${percentage}%`,
            height: '100%',
            borderRadius: '999px',
            background: color,
            transition: 'width 250ms ease',
          }}
        />
      </div>
    </div>
  )
}

export default App

