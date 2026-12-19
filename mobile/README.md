# KhaaliNahi Customer Mobile App

**Never Let Capacity Go Unused.**

This is the React Native + Expo SDK 58 customer app for **KhaaliNahi** (Android package: `com.khaalinahi.customer`, URL scheme: `khaalinahi`).

## Features

- File-based routing with Expo Router (`src/app/`):
  - **Tabs:** `Home`, `Dining`, `Offers`, `Movies`, `Bookings`, `Profile`
  - **Flows:** Restaurant & offer details, movie details & interactive seat selection, simulated checkout, booking history, cancellation, QR confirmation code, and local demo sign-in (`/auth`)
- Opt-in nearby offer push notifications (`expo-location`, `expo-notifications`) with Expo project ID configured in `app.json`
- In-memory customer demo session (tokens are never persisted across app restarts)
- Branded KhaaliNahi icon, adaptive Android foreground icon, and light/dark splash screens

## Local Development

1. Install dependencies:

   ```powershell
   npm install
   ```

2. Point the app at the running local demo backend (see [../docs/customer-app-local-development.md](../docs/customer-app-local-development.md)):

   ```powershell
   # Physical Android phone on the same trusted private Wi-Fi
   $env:EXPO_PUBLIC_API_URL = 'http://<your-lan-ip>:8000/api/v1'
   # Android emulator
   # $env:EXPO_PUBLIC_API_URL = 'http://10.0.2.2:8000/api/v1'
   npx expo start --lan --clear
   ```

## Building an Installable Android APK

The EAS project is configured in `app.json` (`owner: harshada11012001`, `slug: khaalinahi`), and `eas.json` defines:

- `preview` — internal distribution **APK** (`buildType: "apk"`)
- `production` — store **AAB** (`buildType: "app-bundle"`)

> **HTTPS API URL Required:** `app.config.js` enforces that all EAS and release Android builds receive a valid **HTTPS** `EXPO_PUBLIC_API_URL` (no `localhost`, `127.0.0.1`, credentials, query string, or fragment). Never place secrets in `EXPO_PUBLIC_*` variables.

### Option 1: EAS Cloud Build (recommended when Android SDK is not installed)

```powershell
$env:EXPO_PUBLIC_API_URL = 'https://<your-deployed-api-host>/api/v1'
$env:RELEASE_API_URL_REQUIRED = 'true'
npx eas-cli login
npx eas-cli build --platform android --profile preview
```

After the build finishes, EAS provides a download link and QR code to install the APK directly on Android devices.

### Option 2: Local Gradle Release APK (requires Android SDK, `ANDROID_HOME`, and Java 17/21)

```powershell
$env:EXPO_PUBLIC_API_URL = 'https://<your-deployed-api-host>/api/v1'
$env:RELEASE_API_URL_REQUIRED = 'true'
npx expo prebuild --platform android
cd android
.\gradlew.bat assembleRelease
```

Output artifact: `android/app/build/outputs/apk/release/app-release.apk`

> Do not hand-edit generated `android/` or `ios/` directories; configure native settings in `app.json` / `app.config.js`.

## Verification

```powershell
# TypeScript check
npx tsc --noEmit

# Customer journey tests
node --test tests/dining-reservation.test.mjs
```

> Note: Running `npx expo start` refreshes generated Expo Router types in `.expo/types/router.d.ts`, which strict `tsc --noEmit` relies on for typed routes.

## Current Limitations

- All bookings and payments run in **simulated / test mode**.
- Customer OTP registration is intentionally disabled on the backend; only the opted-in local demo session is available when `APP_ENV=development` and `CUSTOMER_DEMO_AUTH_ENABLED=true`.
- No production API URL or Android signing keystore is stored in this repository.
