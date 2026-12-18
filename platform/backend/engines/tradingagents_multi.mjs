/**
 * Multi-agent TradingAgents bridge with QuantAI local read-only PIT tool providers
 * and activated builtinCatalog (equity / macro / quant / risk agents + 16 skills).
 *
 * Modes:
 * - `offline_multi`: deterministic multi-turn tool-call + sub-agent delegation contract (0 external calls).
 * - `deepseek_multi`: live DeepSeek multi-turn tool-calling & specialist delegation bounded by `maxCalls`.
 */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const COMMIT = '1441337941cfca71085719daa1997cb3a4335694';
const experiment = resolve(dirname(fileURLToPath(import.meta.url)), '../../.tmp/m0-tradingagents');
const upstream = join(experiment, 'locked-14413379');
const treePath = join(upstream, 'pinned-source-tree.json');
if (existsSync(treePath)) {
  const pinned = JSON.parse(await readFile(treePath, 'utf8'));
  assert.equal(pinned.commit, COMMIT);
}

const outputLimit = Number(process.argv[2] || 1536);
const mode = process.argv[3] || 'offline_multi';
const evidencePath = process.argv[4];
const maxCalls = Math.max(2, Math.min(Number(process.argv[5] || 6), 10));
assert.ok(['offline_multi', 'deepseek_multi'].includes(mode), 'Unsupported multi-agent mode');
assert.ok(evidencePath, 'Evidence file is required');

const evidence = JSON.parse(await readFile(evidencePath, 'utf8'));
const version = JSON.parse(await readFile(join(upstream, 'package.json'), 'utf8')).version;
const live = mode === 'deepseek_multi';
const endpoint = live ? 'https://api.deepseek.com' : 'https://offline-multi.invalid/v1';
const nativeFetch = globalThis.fetch;
const fixedTime = new Date((evidence.as_of || '2025-01-15') + 'T07:00:00Z');

let unexpectedNetwork = 0;
globalThis.fetch = async () => {
  unexpectedNetwork++;
  throw new Error('Unexpected global fetch in TradingAgents multi-agent bridge');
};

const load = p => import(pathToFileURL(join(upstream, 'dist', p)));
const [{ createEngine }, { parseEnvelope }, { DEFAULT_LIMITS }, { builtinCatalog }] = await Promise.all([
  load('engine/factory.js'),
  load('contracts/events.js'),
  load('contracts/limits.js'),
  load('agents/catalog.js'),
]);

const toolAudit = [];

function sourced(data, notes = []) {
  return { data, source: 'quantai-local-pit', notes, after: [] };
}

function buildLocalPitProvider(ev) {
  const bars = Array.isArray(ev.bars) ? ev.bars : [];
  const last = bars.at(-1) || {};
  const prev = bars.length >= 2 ? bars.at(-2) : last;
  const symbol = ev.instrument || last.instrument_id || 'CN:SZ:000001';
  const qsum = ev.quantitative_summary || {};
  const disclosures = Array.isArray(ev.fundamental_disclosures) ? ev.fundamental_disclosures : [];
  const newsItems = Array.isArray(ev.news) ? ev.news : [];
  const quantCtx = ev.quant_context || {};

  const instMeta = {
    key: symbol,
    name: ev.name || symbol,
    currency: 'CNY',
    venue: symbol.includes(':SH:') ? 'SSE' : (symbol.includes(':SZ:') ? 'SZSE' : 'CN'),
    classification: { instrument_type: 'stock' },
  };

  const makeQuote = () => {
    const close = Number(last.close ?? 0);
    const prevClose = Number(prev.close ?? close);
    const chg = prevClose > 0 ? close - prevClose : 0;
    const chgPct = prevClose > 0 ? chg / prevClose : 0;
    return {
      instrument: instMeta,
      quote_kind: 'eod_pit',
      price: close,
      price_basis: 'pit_verified',
      session_date: String(last.date || ev.as_of || ''),
      previous_close: prevClose,
      change: Number(chg.toFixed(4)),
      change_percent: Number(chgPct.toFixed(6)),
      day: {
        open: Number(last.open ?? close),
        high: Number(last.high ?? close),
        low: Number(last.low ?? close),
        volume: Number(last.volume ?? 0),
      },
    };
  };

  const noop = (capName) => new Proxy({}, {
    get(_t, prop) {
      return async (...args) => {
        toolAudit.push({ capability: capName, method: String(prop), argsCount: args.length });
        return sourced({ instrument: instMeta, items: [], quant_context: quantCtx, note: `Local PIT ${capName}.${String(prop)}` });
      };
    },
  });

  return {
    name: 'quantai-local-pit',
    capabilities: {
      quotes: {
        async quote(instr) {
          toolAudit.push({ capability: 'quotes', method: 'quote', instrument: instr });
          return sourced(makeQuote());
        },
        async many(instrs) {
          toolAudit.push({ capability: 'quotes', method: 'many', count: instrs?.length || 0 });
          return sourced({ quotes: [{ instrument: symbol, quote: makeQuote(), source: 'quantai-local-pit' }], errors: [] });
        },
      },
      priceHistory: {
        async daily(instr) {
          toolAudit.push({ capability: 'priceHistory', method: 'daily', instrument: instr, rows: bars.length });
          return sourced({
            instrument: instMeta,
            price_basis: 'pit_verified',
            bars: bars.map(b => ({
              date: String(b.date || b.trade_date || '').slice(0, 10),
              open: Number(b.open ?? b.close),
              high: Number(b.high ?? b.close),
              low: Number(b.low ?? b.close),
              close: Number(b.close),
              volume: Number(b.volume ?? 0),
              revision: 'final',
            })),
            coverage: {
              from: bars[0] ? String(bars[0].date || bars[0].trade_date).slice(0, 10) : null,
              through: last.date ? String(last.date || last.trade_date).slice(0, 10) : null,
              complete: true,
              missing_sessions: 0,
            },
            earlier_end: null,
          });
        },
      },
      statements: {
        async get(instr) {
          toolAudit.push({ capability: 'statements', method: 'get', instrument: instr, rows: disclosures.length });
          return sourced({
            instrument: instMeta,
            statements: disclosures.map(d => ({
              kind: d.kind,
              report_period: d.report_period,
              disclosed_at: d.disclosed_at,
              metrics: d.summary || {},
            })),
          });
        },
      },
      news: {
        async list(instr) {
          toolAudit.push({ capability: 'news', method: 'list', instrument: instr, rows: newsItems.length });
          return sourced({
            instrument: instMeta,
            articles: newsItems.map((n, i) => ({
              id: String(n.id || `local-news-${i}`),
              title: n.title || '',
              published_at: n.published_at || ev.as_of,
              source: n.source || 'quantai-local',
              summary: n.summary || '',
            })),
          });
        },
        async article(id) {
          toolAudit.push({ capability: 'news', method: 'article', id });
          const found = newsItems.find((n, i) => String(n.id || `local-news-${i}`) === String(id)) || newsItems[0];
          return sourced(found || { id, title: '', summary: '' });
        },
      },
      technicals: {
        async compute(instr) {
          toolAudit.push({ capability: 'technicals', method: 'compute', instrument: instr });
          return sourced({
            instrument: instMeta,
            as_of: ev.as_of,
            summary: qsum,
            quant_context: quantCtx,
          });
        },
      },
      profiles: noop('profiles'),
      filings: noop('filings'),
      ownership: noop('ownership'),
      corporateActions: noop('corporateActions'),
      syntheses: noop('syntheses'),
      crossSections: noop('crossSections'),
      macroSeries: noop('macroSeries'),
      markets: noop('markets'),
      instruments: noop('instruments'),
    },
  };
}

function makeChunk(choices, usage) {
  return `data: ${JSON.stringify({
    id: 'multi-fixture',
    object: 'chat.completion.chunk',
    created: 0,
    model: 'offline-multi-fixture',
    choices,
    ...(usage ? { usage } : {}),
  })}\n\n`;
}

function toTaSymbol(raw) {
  const parts = String(raw || '').split(':');
  if (parts.length === 3 && parts[0] === 'CN') {
    const mic = parts[1] === 'SH' ? 'XSHG' : (parts[1] === 'SZ' ? 'XSHE' : 'BJSE');
    return `${mic}:${parts[2]}`;
  }
  return String(raw || '000001.SZ').replace(/:/g, '.');
}

function offlineMultiTransport() {
  const calls = { count: 0 };
  const textBytes = new TextEncoder();
  const sym = toTaSymbol(evidence.instrument || 'CN:SZ:000001');
  const lastDate = evidence.bars?.at(-1)?.date || evidence.as_of || '2025-01-15';
  const lastClose = evidence.bars?.at(-1)?.close ?? 10.0;

  return {
    calls,
    async fetch(input, init) {
      assert.equal(String(input), `${endpoint}/chat/completions`);
      const body = JSON.parse(init.body);
      const toolNames = (body.tools || []).map(t => t.function?.name).filter(Boolean);
      calls.count++;
      const step = calls.count;

      let delta;
      let finish = 'stop';

      if (step === 1 && toolNames.includes('quote')) {
        // Step 1: Main agent calls local PIT quote tool
        delta = {
          role: 'assistant',
          tool_calls: [{
            index: 0,
            id: 'call-quote-1',
            type: 'function',
            function: { name: 'quote', arguments: JSON.stringify({ symbols: [sym] }) },
          }],
        };
        finish = 'tool_calls';
      } else if (step === 2 && toolNames.includes('run_agent')) {
        // Step 2: Main agent delegates to specialist quant agent via run_agent
        delta = {
          role: 'assistant',
          tool_calls: [{
            index: 0,
            id: 'call-run-agent-quant',
            type: 'function',
            function: {
              name: 'run_agent',
              arguments: JSON.stringify({
                agent: 'quant',
                title: `Quant PIT review for ${sym}`,
                brief: `Review PIT quantitative metrics and daily price history for ${sym} through ${lastDate} using local tools.`,
              }),
            },
          }],
        };
        finish = 'tool_calls';
      } else if (step === 3 && !toolNames.includes('run_agent') && toolNames.includes('price_history')) {
        // Step 3: Inside delegated quant specialist — calls local price_history tool
        delta = {
          role: 'assistant',
          tool_calls: [{
            index: 0,
            id: 'call-hist-1',
            type: 'function',
            function: { name: 'price_history', arguments: JSON.stringify({ symbol: sym, interval: 'daily', period: '3mo' }) },
          }],
        };
        finish = 'tool_calls';
      } else if (step === 4 && !toolNames.includes('run_agent')) {
        // Step 4: Quant specialist returns structured assessment to main agent
        delta = {
          role: 'assistant',
          content: `[Quant Specialist] Verified local PIT history for ${sym} through ${lastDate}; latest close ${lastClose}. Risk: historical pattern is non-predictive.`,
        };
      } else {
        // Final synthesis by main agent combining verified tool outputs + specialist brief
        delta = {
          role: 'assistant',
          content:
            `Multi-Agent Research Report (${sym}, as of ${lastDate}):\n` +
            `- Observations: Verified local PIT close ${lastClose} on ${lastDate} via quantai-local-pit tools.\n` +
            `- Specialist Review (quant): Confirmed historical price series and quantitative risk metrics.\n` +
            `- Risks & Uncertainties: Historical observations do not guarantee future returns; not investment advice.`,
        };
      }

      const stream = new ReadableStream({
        start(controller) {
          controller.enqueue(textBytes.encode(makeChunk([{ index: 0, delta, finish_reason: null }])));
          controller.enqueue(textBytes.encode(makeChunk([{ index: 0, delta: {}, finish_reason: finish }])));
          controller.enqueue(textBytes.encode(makeChunk([], { prompt_tokens: 40, completion_tokens: 20, total_tokens: 60 })));
          controller.enqueue(textBytes.encode('data: [DONE]\n\n'));
          controller.close();
        },
      });
      return new Response(stream, { headers: { 'content-type': 'text/event-stream' } });
    },
  };
}

function deepseekMultiTransport() {
  const calls = { count: 0 };
  return {
    calls,
    async fetch(input, init) {
      assert.equal(String(input), endpoint + '/chat/completions');
      assert.ok(calls.count < maxCalls + 2, 'Multi-agent live request limit reached');
      assert.ok(process.env.DEEPSEEK_API_KEY, 'DEEPSEEK_API_KEY missing');
      const request = JSON.parse(init.body);
      calls.count++;
      // On the final allowed call, omit tools so the model synthesizes a final answer cleanly.
      const allowTools = calls.count < maxCalls && request.tools?.length;
      return nativeFetch(input, {
        method: 'POST',
        redirect: 'error',
        signal: init.signal,
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + process.env.DEEPSEEK_API_KEY },
        body: JSON.stringify({
          model: 'deepseek-chat',
          messages: request.messages,
          ...(allowTools ? { tools: request.tools } : {}),
          stream: true,
          stream_options: { include_usage: true },
          max_tokens: outputLimit,
        }),
      });
    },
  };
}

const catalog = builtinCatalog();
const localProvider = buildLocalPitProvider(evidence);
const transport = live ? deepseekMultiTransport() : offlineMultiTransport();

const limits = {
  ...DEFAULT_LIMITS,
  question: { ...DEFAULT_LIMITS.question, steps: Math.min(maxCalls, 8) },
};

const engine = createEngine({
  model: {
    provider: 'openai-compatible',
    baseURL: endpoint,
    model: live ? 'deepseek-chat' : 'offline-multi-fixture',
    thinking: 'none',
    sampling: { thinking: {}, plain: {} },
  },
  version,
  limits,
  today: fixedTime,
  contextWindow: 65536,
  modelLimits: { output: outputLimit },
  fetch: transport.fetch,
  providers: { tauric: localProvider },
  catalog,
});

const question =
  `Conduct a multi-agent investment research analysis for ${evidence.instrument || 'the target security'} ` +
  `as of ${evidence.as_of || 'latest available date'}. Use the local PIT data tools (quote, price_history, statements, technicals, news) ` +
  `and delegate to specialist agents (quant, equity, risk) where helpful. Cite exact YYYY-MM-DD dates from tool outputs. ` +
  `Distinguish observations, interpretations, risks, and uncertainties. Do not invent numbers or recommend trades.`;

const watchdog = setTimeout(() => process.exit(2), live ? 55000 : 20000);
try {
  const turn = engine.ask(question);
  const events = [];
  for await (const envelope of turn.events) {
    const parsed = parseEnvelope(envelope);
    assert.ok(parsed.ok && parsed.value !== null, 'Invalid engine envelope');
    events.push(envelope);
  }
  const outcome = await turn.outcome;
  assert.equal(outcome.status, 'completed', `Multi-agent turn failed: ${outcome.status}`);
  assert.equal(unexpectedNetwork, 0);

  const delegated = events
    .filter(e => e.event.type === 'agent.started' || e.event.type === 'tool.started')
    .map(e => ({ seq: e.seq, type: e.event.type, agent: e.event.agent, tool: e.event.tool || e.event.name }));

  process.stdout.write(JSON.stringify({
    engine: 'TradingAgents',
    commit: COMMIT,
    mode,
    node_version: process.versions.node,
    active_agents: catalog.agents.map(a => a.name),
    active_skills_count: catalog.skills.length,
    tool_calls: toolAudit,
    delegation_trace: delegated,
    answer: outcome.answer,
    usage: outcome.usage,
    transport_calls: transport.calls.count,
    external_calls: live ? transport.calls.count : 0,
    events: events.map(e => ({ seq: e.seq, type: e.event.type })),
  }) + '\n');
} catch (err) {
  process.stderr.write(`MULTI_AGENT_CONTRACT_FAILED: ${err?.message || err}\n`);
  process.exitCode = 1;
} finally {
  clearTimeout(watchdog);
}
