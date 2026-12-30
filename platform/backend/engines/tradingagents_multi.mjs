/**
 * Multi-agent TradingAgents bridge with QuantAI local read-only PIT tool providers
 * and activated builtinCatalog (equity / macro / quant / risk agents + 16 skills).
 *
 * Live DeepSeek multi-turn tool-calling & specialist delegation bounded by `maxCalls`.
 */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, writeFileSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { resolveTradingAgentsDir } from './tradingagents_paths.mjs';
import { deepseekBaseURL } from './model_endpoint.mjs';

const COMMIT = '1441337941cfca71085719daa1997cb3a4335694';
const upstream = resolveTradingAgentsDir();
const treePath = join(upstream, 'pinned-source-tree.json');
if (existsSync(treePath)) {
  const pinned = JSON.parse(await readFile(treePath, 'utf8'));
  assert.equal(pinned.commit, COMMIT);
}

const outputLimit = Number(process.argv[2] || 1536);
const mode = process.argv[3];
const evidencePath = process.argv[4];
const maxCalls = Math.max(2, Math.min(Number(process.argv[5] || 6), 10));
assert.equal(mode, 'deepseek_multi', 'Unsupported multi-agent mode');
assert.ok(evidencePath, 'Evidence file is required');

const evidence = JSON.parse(await readFile(evidencePath, 'utf8'));
const disclosures = Array.isArray(evidence.fundamental_disclosures) ? evidence.fundamental_disclosures : [];
const newsItems = Array.isArray(evidence.news) ? evidence.news : [];
const version = JSON.parse(await readFile(join(upstream, 'package.json'), 'utf8')).version;
const endpoint = deepseekBaseURL();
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

// Providers return their raw data: the engine's router wraps it as { data, source, notes, after }.
// Wrapping it here as well made every capability read `answer.data` as an envelope (no price, no bars).
function sourced(data) {
  return data;
}

// The engine's instrument keys name an A-share by MIC:SYMBOL (XSHG:600009), not by CN:SH:600009
// or 600009.SH. Used for the question text and the provider's instrument keys.
const MIC_OF_EXCHANGE = { SH: 'XSHG', SZ: 'XSHE', BJ: 'XBSE' };
function engineKey(raw) {
  const s = String(raw || '').trim();
  const colonParts = s.split(':');
  if (colonParts.length === 3 && colonParts[0] === 'CN' && MIC_OF_EXCHANGE[colonParts[1]]) {
    return `${MIC_OF_EXCHANGE[colonParts[1]]}:${colonParts[2]}`;
  }
  const dotMatch = /^(\d{6})\.(SH|SZ|BJ)$/i.exec(s);
  if (dotMatch) {
    return `${MIC_OF_EXCHANGE[dotMatch[2].toUpperCase()]}:${dotMatch[1]}`;
  }
  return s;
}

function buildLocalPitProvider(ev) {
  const bars = Array.isArray(ev.bars) ? ev.bars : [];
  const last = bars.at(-1) || {};
  const prev = bars.length >= 2 ? bars.at(-2) : last;
  const symbol = ev.instrument || last.instrument_id || 'CN:SZ:000001';
  const targetCode = String(symbol).match(/\d{6}/)?.[0] || String(symbol).split(':').pop();
  // The local PIT data is for one instrument only: any other request is reported as unserved,
  // never answered with this instrument's figures.
  const serves = (instr) => {
    const code = String(instr ?? '').match(/\d{6}/)?.[0];
    return Boolean(code && code === targetCode);
  };
  const notServed = (instr) => `no data for ${instr} in the local PIT source (it holds ${engineKey(symbol)} only)`;
  const qsum = ev.quantitative_summary || {};
  const quantCtx = ev.quant_context || {};

  const upperSym = String(symbol).toUpperCase();
  const instMeta = {
    key: engineKey(symbol),
    name: ev.name || symbol,
    currency: 'CNY',
    venue: (upperSym.includes(':SH:') || upperSym.endsWith('.SH'))
      ? 'SSE'
      : ((upperSym.includes(':SZ:') || upperSym.endsWith('.SZ')) ? 'SZSE' : 'CN'),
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
        // A missing volume stays missing (null), never a zero the model would read as a real figure.
        volume: last.volume == null ? null : Number(last.volume),
      },
    };
  };

  // Capabilities this source holds no data for: empty results. Those keyed by an instrument refuse
  // any other instrument (no describing this one's record for another).
  const noop = (capName, byInstrument = true) => new Proxy({}, {
    get(_t, prop) {
      return async (...args) => {
        toolAudit.push({ capability: capName, method: String(prop), argsCount: args.length });
        if (byInstrument && !serves(args[0])) throw new Error(notServed(args[0]));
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
          if (!serves(instr)) throw new Error(notServed(instr));
          return sourced(makeQuote());
        },
        async many(instrs) {
          toolAudit.push({ capability: 'quotes', method: 'many', count: instrs?.length || 0 });
          const quotes = [];
          const errors = [];
          for (const instr of instrs || []) {
            if (serves(instr)) quotes.push({ instrument: engineKey(symbol), quote: makeQuote(), source: 'quantai-local-pit' });
            else errors.push({ instrument: String(instr), message: notServed(instr) });
          }
          return sourced({ quotes, errors });
        },
      },
      priceHistory: {
        async daily(instr) {
          toolAudit.push({ capability: 'priceHistory', method: 'daily', instrument: instr, rows: bars.length });
          if (!serves(instr)) throw new Error(notServed(instr));
          return sourced({
            instrument: instMeta,
            price_basis: 'pit_verified',
            bars: bars.map(b => ({
              date: String(b.date || b.trade_date || '').slice(0, 10),
              open: Number(b.open ?? b.close),
              high: Number(b.high ?? b.close),
              low: Number(b.low ?? b.close),
              close: Number(b.close),
              volume: b.volume == null ? null : Number(b.volume),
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
          if (!serves(instr)) throw new Error(notServed(instr));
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
          if (!serves(instr)) throw new Error(notServed(instr));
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
      syntheses: noop('syntheses', false),
      crossSections: noop('crossSections', false),
      macroSeries: noop('macroSeries', false),
      markets: noop('markets', false),
      instruments: {
        // find_instrument: returns a match only when the query names this instrument (by code or name);
        // a query for anything else (gold, EURUSD, ...) matches nothing, as the source holds no such listing.
        async search(query, kind) {
          toolAudit.push({ capability: 'instruments', method: 'search', query: String(query || ''), kind: kind || null });
          const q = String(query || '').trim().toUpperCase();
          const haystack = [engineKey(symbol), String(symbol), targetCode, String(ev.name || '')].join(' ').toUpperCase();
          const named = q.length > 0 && haystack.includes(q) && (!kind || kind === 'security');
          return sourced(named ? [{
            key: engineKey(symbol),
            name: ev.name || symbol,
            type: 'equity',
            listing_state: 'listed',
            serves: ['quotes', 'priceHistory', 'technicals', 'statements'],
          }] : []);
        },
      },
    },
  };
}

function flattenToolHistory(messages) {
  return messages.map(m => {
    if (m.role === 'tool') {
      return { role: 'user', content: `[tool result]\n${m.content ?? ''}` };
    }
    if (m.role === 'assistant' && Array.isArray(m.tool_calls) && m.tool_calls.length) {
      const requested = m.tool_calls.map(c => `${c.function?.name}(${c.function?.arguments ?? ''})`).join('\n');
      return { role: 'assistant', content: [m.content, `[requested tool calls]\n${requested}`].filter(Boolean).join('\n') };
    }
    return { role: m.role, content: m.content };
  });
}

function deepseekMultiTransport() {
  const calls = { count: 0 };
  return {
    calls,
    async fetch(input, init) {
      assert.equal(String(input), endpoint + '/chat/completions');
      // All delegates share the reserved call limit.
      assert.ok(calls.count < maxCalls, 'Multi-agent live request limit reached');
      assert.ok(process.env.DEEPSEEK_API_KEY, 'DEEPSEEK_API_KEY missing');
      const request = JSON.parse(init.body);
      calls.count++;
      // DeepSeek-chat emits DSML tool-call markup as plain text whenever the request history contains
      // structured tool_calls/tool messages but the call does not offer tools (and it ignores
      // tool_choice:'none'). The final call therefore carries no tools and no structured tool history:
      // prior tool exchanges are flattened to plain text, and the model is told to answer in prose.
      const finalCall = calls.count >= maxCalls;
      const hasTools = Array.isArray(request.tools) && request.tools.length > 0;
      const messages = finalCall ? [
        ...flattenToolHistory(request.messages),
        { role: 'user', content: 'Tool use is now closed. Using only the tool results above, write the final answer in plain prose. Do not request or write any tool call.' },
      ] : request.messages;
      if (process.env.QUANTAI_DISPATCH_MARKER) writeFileSync(process.env.QUANTAI_DISPATCH_MARKER, '1');
      return nativeFetch(input, {
        method: 'POST',
        redirect: 'error',
        signal: init.signal,
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + process.env.DEEPSEEK_API_KEY },
        body: JSON.stringify({
          model: 'deepseek-chat',
          messages,
          ...(hasTools && !finalCall ? { tools: request.tools, tool_choice: 'auto' } : {}),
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
const transport = deepseekMultiTransport();

const limits = {
  ...DEFAULT_LIMITS,
  question: { ...DEFAULT_LIMITS.question, steps: Math.min(maxCalls, 8) },
};

const engine = createEngine({
  model: {
    provider: 'openai-compatible',
    baseURL: endpoint,
    model: 'deepseek-chat',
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
  (evidence.peer_comparison ? 'Compare ALL peer codes using these audited price summaries (returns as fractions): ' +
    JSON.stringify(evidence.peer_comparison) +
    '. Cite the shared dates. Delegate comparison and risk review where possible. Tools cover the primary security only. Never infer peer fundamentals. ' : '') +
  `Focus: ${evidence.focus || 'general'}. Reply in ${evidence.language === 'zh' ? 'Chinese' : 'English'}. Include counterevidence, invalidation conditions and follow-up indicators. ` +
  `Conduct a multi-agent investment research analysis for ${engineKey(evidence.instrument) || 'the target security'} ` +
  `as of ${evidence.as_of || 'latest available date'}. Use the local PIT data tools (quote, price_history, statements, technicals, news). ` +
  `Pass this instrument to the price tools exactly as written (${engineKey(evidence.instrument) || 'the key above'}); if unsure of a key, call find_instrument first. ` +
  `and delegate to specialist agents (quant, equity, risk) where helpful. Cite exact YYYY-MM-DD dates from tool outputs. ` +
  `Distinguish observations, interpretations, risks, and uncertainties. Do not invent numbers or recommend trades. End with a separate final JSON line {"stance":"unknown"}. Use bullish, bearish or neutral only for an explicit overall assessment supported by evidence, otherwise unknown.`;

const watchdog = setTimeout(() => process.exit(2), 55000);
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
    .filter(e => ['agent.started', 'tool.started', 'tool.called'].includes(e.event.type))
    .map(e => ({ seq: e.seq, type: e.event.type, agent: e.event.agent, tool: e.event.tool || e.event.name }));
  const activeAgents = [...new Set(events
    .filter(e => e.event.type === 'agent.started' && e.event.agent)
    .map(e => String(e.event.agent)))];
  const activeSkills = [...new Set(events
    .filter(e => e.event.type === 'skill.started' && e.event.skill)
    .map(e => String(e.event.skill)))];
  const clip = (value, limit) => {
    const text = String(value ?? '').replace(/\s+/g, ' ').trim();
    return text.length > limit ? `${text.slice(0, limit)}…` : text;
  };
  const mainRun = events.find(e => e.event.type === 'agent.started' && e.event.agent === 'main')?.run || null;
  const agentOrder = [];
  const agentByRun = new Map();
  const toolOrder = [];
  const toolByCall = new Map();
  const eventTrace = [];
  for (const envelope of events) {
    const ev = envelope.event || {};
    if (ev.type === 'model.text.delta' || ev.type === 'model.reasoning.delta') continue;
    const summary = { seq: envelope.seq, type: ev.type };
    if (ev.type === 'agent.started' && ev.agent) summary.agent = String(ev.agent);
    if (ev.type === 'agent.started' && ev.label) summary.label = String(ev.label);
    if (ev.type === 'tool.called') {
      if (ev.name) summary.tool = String(ev.name);
      if (ev.call) summary.call = String(ev.call);
    }
    if (ev.type === 'agent.completed') summary.status = 'completed';
    else if (ev.type === 'agent.capped') summary.status = 'capped';
    else if (ev.type === 'agent.failed') summary.status = 'failed';
    else if (ev.type === 'tool.completed') summary.tool_status = 'completed';
    else if (ev.type === 'tool.failed') summary.tool_status = 'failed';
    if (ev.type === 'usage.updated' && ev.usage) summary.usage = ev.usage;
    eventTrace.push(summary);

    if (ev.type === 'agent.started') {
      const run = String(envelope.run || `seq:${envelope.seq}`);
      if (!agentByRun.has(run)) {
        const entry = {
          seq: envelope.seq, run, agent: String(ev.agent || ''),
          label: ev.label ? String(ev.label) : null,
          tier: ev.tier ? String(ev.tier) : null, status: 'started',
        };
        agentByRun.set(run, entry);
        agentOrder.push(entry);
      }
    } else if (['agent.completed', 'agent.capped', 'agent.failed'].includes(ev.type)) {
      const run = String(envelope.run || '');
      const entry = agentByRun.get(run);
      if (entry) {
        entry.status = ev.type === 'agent.completed' ? 'completed'
          : ev.type === 'agent.capped' ? 'capped' : 'failed';
        entry.last_seq = envelope.seq;
        if (ev.type === 'agent.completed' && run !== mainRun && ev.report) {
          entry.report_excerpt = clip(ev.report, 400);
        }
        if (ev.type === 'agent.capped' && ev.report) {
          entry.report_excerpt = clip(ev.report, 400);
        }
        if (ev.type === 'agent.failed' && ev.error) {
          entry.error = clip(ev.error.message || ev.error.kind || 'failed', 160);
        }
      }
    } else if (ev.type === 'tool.called') {
      const key = String(ev.call || `seq:${envelope.seq}`);
      if (!toolByCall.has(key)) {
        const entry = {
          seq: envelope.seq, call: key, name: String(ev.name || ''),
          label: ev.label ? String(ev.label) : null,
          kind: ev.kind ? String(ev.kind) : null,
          run: envelope.run ? String(envelope.run) : null,
          status: 'called',
        };
        toolByCall.set(key, entry);
        toolOrder.push(entry);
      }
    } else if (ev.type === 'tool.completed' || ev.type === 'tool.failed') {
      const key = String(ev.call || '');
      let entry = toolByCall.get(key);
      if (!entry) {
        entry = {
          seq: envelope.seq, call: key || `seq:${envelope.seq}`, name: '',
          label: null, kind: null,
          run: envelope.run ? String(envelope.run) : null,
          status: 'called',
        };
        toolByCall.set(entry.call, entry);
        toolOrder.push(entry);
      }
      if (ev.type === 'tool.completed') {
        entry.status = 'completed';
        if (ev.evidence) entry.evidence = String(ev.evidence);
        if (ev.asOf) entry.as_of = String(ev.asOf);
        if (ev.source) entry.source = String(ev.source);
        if (ev.summary) entry.summary = clip(ev.summary, 200);
        if (ev.chars != null) entry.chars = Number(ev.chars);
        if (ev.call) entry.call = String(ev.call);
      } else {
        entry.status = 'failed';
        entry.error = clip(ev.error?.message || ev.error?.kind || 'failed', 160);
      }
    }
  }
  if (eventTrace.length > 200) {
    const last = eventTrace[eventTrace.length - 1];
    eventTrace.splice(199, eventTrace.length - 199, last);
  }
  const agentTrace = agentOrder.slice(0, 25);
  const evidenceTrace = toolOrder.slice(0, 40);
  const availableCapabilities = ['quotes', 'priceHistory', 'technicals'];
  if (disclosures.length) availableCapabilities.push('statements');
  if (newsItems.length) availableCapabilities.push('news');
  const supportedButUnavailable = ['statements', 'news'].filter(name => !availableCapabilities.includes(name));
  const unsupportedCapabilities = [
    'profiles', 'filings', 'ownership', 'corporateActions', 'syntheses',
    'crossSections', 'macroSeries', 'markets',
  ];

  process.stdout.write(JSON.stringify({
    engine: 'TradingAgents',
    commit: COMMIT,
    mode,
    node_version: process.versions.node,
    active_agents: activeAgents,
    active_skills: activeSkills,
    active_skills_count: activeSkills.length,
    capabilities: {
      available: availableCapabilities,
      unsupported: [...unsupportedCapabilities, ...supportedButUnavailable],
      data_domains: [
        'point_in_time_price_history',
        ...(disclosures.length ? ['point_in_time_financials'] : []),
        ...(newsItems.length ? ['news'] : []),
      ],
    },
    tool_calls: toolAudit,
    delegation_trace: delegated,
    agent_trace: agentTrace,
    evidence_trace: evidenceTrace,
    answer: outcome.answer,
    usage: outcome.usage,
    transport_calls: transport.calls.count,
    external_calls: transport.calls.count,
    events: eventTrace,
  }) + '\n');
} catch (err) {
  process.stderr.write(`MULTI_AGENT_CONTRACT_FAILED: ${err?.message || err}\n`);
  process.exitCode = 1;
} finally {
  clearTimeout(watchdog);
}
