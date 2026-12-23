/**
 * Resolve the pinned TradingAgents engine directory without hard-coding `.tmp`.
 *
 * Resolution order:
 * 1. `QUANTAI_TRADINGAGENTS_DIR` environment variable
 * 2. `platform/vendor/tradingagents/locked-14413379` (formal packaged runtime path)
 * 3. `platform/.tmp/m0-tradingagents/locked-14413379` (legacy local dev fallback)
 */
import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const LOCKED_SUBDIR = 'locked-14413379';

export function resolveTradingAgentsDir() {
  const override = (process.env.QUANTAI_TRADINGAGENTS_DIR || '').trim();
  if (override) {
    return resolve(override);
  }
  const platformRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
  const vendor = join(platformRoot, 'vendor', 'tradingagents', LOCKED_SUBDIR);
  if (existsSync(vendor)) {
    return vendor;
  }
  const legacy = join(platformRoot, '.tmp', 'm0-tradingagents', LOCKED_SUBDIR);
  if (existsSync(legacy)) {
    return legacy;
  }
  return vendor;
}
