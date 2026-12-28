/** Provider origin; an override is accepted only for a loopback test double, never a remote host. */
const DEFAULT_BASE_URL = 'https://api.deepseek.com';
const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);

export function deepseekBaseURL() {
  const override = process.env.QUANTAI_DEEPSEEK_BASE_URL;
  if (!override) return DEFAULT_BASE_URL;
  const url = new URL(override);
  if (url.protocol !== 'http:' || !LOOPBACK_HOSTS.has(url.hostname) || url.username || url.password
      || !['', '/'].includes(url.pathname) || url.search || url.hash) {
    throw new Error('DEEPSEEK_ENDPOINT_INVALID');
  }
  return override.replace(/\/$/, '');
}
