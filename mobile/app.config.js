const appConfig = require('./app.json').expo;

function validateReleaseApiUrl() {
  const profile = process.env.EAS_BUILD_PROFILE;
  const releaseBuild = Boolean(profile) || process.env.RELEASE_API_URL_REQUIRED === 'true';
  if (!releaseBuild) return;

  const raw = process.env.EXPO_PUBLIC_API_URL?.trim();
  if (!raw) {
    throw new Error(`EXPO_PUBLIC_API_URL is required for the ${profile ?? 'release'} Android build.`);
  }

  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error('EXPO_PUBLIC_API_URL must be an absolute HTTP(S) API base URL.');
  }
  const loopbackHosts = new Set(['localhost', '127.0.0.1', '::1', '0.0.0.0']);
  if (!['http:', 'https:'].includes(parsed.protocol)
      || parsed.username || parsed.password || parsed.search || parsed.hash
      || loopbackHosts.has(parsed.hostname.toLowerCase())) {
    throw new Error('Release API URL must be HTTP(S), contain no credentials/query/fragment, and must not use localhost.');
  }
  if (parsed.protocol !== 'https:') {
    throw new Error('Android release builds require an HTTPS EXPO_PUBLIC_API_URL.');
  }
}

module.exports = () => {
  validateReleaseApiUrl();
  return {
    ...appConfig,
    owner: 'harshada11012001',
    extra: {
      ...appConfig.extra,
      eas: {
        ...appConfig.extra?.eas,
      },
    },
  };
};
