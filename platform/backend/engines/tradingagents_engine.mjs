import { execFileSync } from 'node:child_process';
/** Run the pinned TradingAgents program against DeepSeek for one evidence-bound question. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { existsSync, writeFileSync } from 'node:fs';
import { resolveTradingAgentsDir } from './tradingagents_paths.mjs';
import { deepseekBaseURL } from './model_endpoint.mjs';

const commit = '1441337941cfca71085719daa1997cb3a4335694';
const MODEL = 'deepseek-flash';
const upstream = resolveTradingAgentsDir();
const reference=resolve(dirname(fileURLToPath(import.meta.url)), '../../../references/TradingAgents');
const treePath=join(upstream,'pinned-source-tree.json');
const pinned=existsSync(treePath)?JSON.parse(await readFile(treePath,'utf8')):null;
if(pinned)assert.equal(pinned.commit,commit);
const tree=pinned?pinned.tree:execFileSync('git',['ls-tree','-r',commit,'src'],{cwd:reference,encoding:'utf8'}).trim().split('\n');
assert.ok(Array.isArray(tree)&&tree.length>0);
for(const entry of tree){
  const [metadata,path]=entry.split('\t');
  const bytes=Buffer.from((await readFile(join(upstream,path),'utf8')).replace(/\r\n/g,'\n'));
  const blob=createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex');
  assert.equal(blob,metadata.split(' ')[2],'Pinned engine source mismatch: '+path);
}
const outputLimit=Number(process.argv[2] || 512);
assert.ok(Number.isInteger(outputLimit) && outputLimit>=64 && outputLimit<=4096);
assert.ok(process.argv[3], 'Evidence file is required');
const requestedLanguage = process.argv[4] === 'en' ? 'en' : process.argv[4] === 'zh' ? 'zh' : null;
const blindEval = process.argv[5] === 'blind';
const version = JSON.parse(await readFile(join(upstream, 'package.json'), 'utf8')).version;
const evidence = JSON.parse(await readFile(process.argv[3],'utf8'));
const workflowPrompt = evidence?.kind === 'workflow_prompt' ? evidence.prompt : null;
const jointEvidence = evidence.kind !== 'single_stock' && workflowPrompt === null;
let jointTemplate=null;
if(jointEvidence){
  assert.equal(evidence.schema_version,1);
  assert.match(evidence.instrument,/^CN:(SH|SZ|BJ):\d{6}$/);
  assert.ok(evidence.bars.length>=1 && evidence.bars.length<=4);
  assert.ok(evidence.bars.every(b=>b.instrument_id===evidence.instrument && b.date<=evidence.as_of));
  assert.equal(evidence.bars.at(-1).date,evidence.as_of);
  // Identity fields the model must copy verbatim; the label and assessment are the model's own.
  const evidenceHash=createHash('sha256').update(await readFile(process.argv[3])).digest('hex');
  jointTemplate={schema_version:1,instrument:evidence.instrument,as_of:evidence.as_of,evidence_sha256:evidenceHash,
    citations:[{snapshot_version:evidence.snapshot_version,instrument:evidence.instrument,date:evidence.as_of,fields:['open','close'],evidence_sha256:evidenceHash}]};
}
if (workflowPrompt !== null) {
  assert.ok(typeof workflowPrompt === 'string' && Buffer.byteLength(workflowPrompt) <= 16000);
}
const languageInstruction = requestedLanguage === 'en'
  ? ' Write key_risks and assessment in English.'
  : requestedLanguage === 'zh'
    ? ' Write key_risks and assessment in Simplified Chinese.'
    : '';
const promptEvidence = jointEvidence && blindEval
  ? (() => {
      const cloned = { ...evidence };
      // 双盲去锚定：剥离量化排名、分数与立场，避免 LLM 迎合量化结论；哈希仍基于原始 evidence.json
      delete cloned.quant_context;
      return cloned;
    })()
  : evidence;
const question = workflowPrompt ?? (jointEvidence
  ? (blindEval
      ? 'Independently evaluate this stock strictly using the supplied daily bars and PIT evidence_bundle (technical summary, valuation, quarterly fundamentals, anomaly flags, industry, and recent news if present). No quant score or rank is provided — form an unbiased independent view. Return ONLY valid compact JSON in this exact schema. Verify label using the final bar open and close. Copy schema_version, instrument, as_of, evidence_sha256, and citations verbatim without altering a single character. Score ai_score (0-100 number; focus on risk flags, earnings quality, cash flow, valuation, and trend), set ai_stance ("bullish", "bearish", or "neutral"), confidence ("low", "medium", or "high"), key_risks (1-3 brief evidence-backed risk strings), and write a concise assessment (under 100 words) strictly citing supplied facts.'
      : 'Analyze the supplied daily bars, optional PIT evidence_bundle, and read-only quant_context (never alter quant numbers) and return ONLY valid compact JSON in this exact schema. Verify label using the final bar open and close. Copy schema_version, instrument, as_of, evidence_sha256, and citations verbatim without altering a single character. Independently score ai_score (0-100 number), set ai_stance ("bullish", "bearish", or "neutral"), confidence ("low", "medium", or "high"), key_risks (1-3 brief strings), and write a concise assessment (under 100 words) explaining agreement or divergence with quant_context based strictly on the supplied evidence.')
    + languageInstruction + ' ' + JSON.stringify({...jointTemplate, label: 'up_session | down_session | flat_session', ai_stance: 'bullish | bearish | neutral', ai_score: 65, confidence: 'medium', key_risks: ['<brief risk>'], assessment: '<concise evidence-based observation under 100 words>'}) + '\nEvidence: ' + JSON.stringify(promptEvidence)
  : (evidence.peer_comparison ? 'Compare every code in peer_comparison with the primary security. Compare relative performance and drawdown, discuss counterevidence and limitations. All returns are fractions. Do not attribute primary bars to peers. Do not recommend trades. Cite the common dates. Respond in the requested language. ' : 'Analyze only the supplied daily bars, quantitative_summary, and point-in-time fundamental_disclosures (if present). Distinguish observations, interpretations, risks, and uncertainties. Cite the exact YYYY-MM-DD dates you use from the evidence. Do not invent market context or recommend trades. Prioritize the supplied focus. Include counterevidence, invalidation conditions and follow-up indicators. Reply in the requested language. End with a separate final JSON line {"stance":"unknown"}. Use bullish, bearish or neutral only for an explicit overall assessment supported by evidence, otherwise unknown. ') + JSON.stringify(evidence));
const endpoint = deepseekBaseURL();
const nativeFetch = globalThis.fetch;
const fixedTime = new Date('2024-01-02T00:00:00Z');
const terminalTypes = new Set(['turn.completed', 'turn.failed', 'turn.cancelled']);

let unexpectedNetwork = 0;
globalThis.fetch = async () => {
  unexpectedNetwork++;
  throw new Error('Unexpected global fetch in engine bridge');
};

const load = path => import(pathToFileURL(join(upstream, 'dist', path)));
const [{ createEngine }, { parseEnvelope }, { DEFAULT_LIMITS }] = await Promise.all([
  load('engine/factory.js'), load('contracts/events.js'), load('contracts/limits.js'),
]);

function deepseekTransport() {
  const calls = { count: 0 };
  return { calls, async fetch(input, init) {
    assert.equal(String(input), endpoint + '/chat/completions');
    assert.equal(init?.method, 'POST');
    assert.equal(calls.count, 0, 'Live request limit reached');
    assert.ok(process.env.DEEPSEEK_API_KEY);
    const request = JSON.parse(init.body);
    if (workflowPrompt !== null) {
      const userMessage = request.messages.findLast(message => message.role === 'user');
      const submittedPrompt = typeof userMessage?.content === 'string' ? userMessage.content :
        userMessage?.content?.map(part => part.text ?? '').join('');
      calls.promptSha256 = createHash('sha256').update(submittedPrompt).digest('hex');
    }
    calls.count++;
    if (process.env.QUANTAI_DISPATCH_MARKER) writeFileSync(process.env.QUANTAI_DISPATCH_MARKER, '1');
    return nativeFetch(input, {
      method: 'POST',
      redirect: 'error',
      signal: init.signal,
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + process.env.DEEPSEEK_API_KEY },
      body: JSON.stringify({ model: MODEL, messages: request.messages,
        stream: true, stream_options: { include_usage: true }, max_tokens: outputLimit,
        thinking: { type: 'disabled' },
        ...(jointEvidence ? { response_format: { type: 'json_object' } } : {}) }),
    });
  } };
}

function engineWith(transport, limits = DEFAULT_LIMITS) {
  return createEngine({
    model: { provider: 'openai-compatible', baseURL: endpoint, model: MODEL, thinking: 'none',
      sampling: { thinking: {}, plain: {} } },
    version, limits, today: fixedTime, contextWindow: 65536, modelLimits: { output: outputLimit },
    fetch: transport.fetch, providers: {}, catalog: { agents: [], skills: [] },
  });
}

async function consume(turn) {
  const events = [];
  for await (const envelope of turn.events) events.push(envelope);
  return { events, outcome: await turn.outcome };
}

// Each streamed token is its own event; runs keep stdout under the adapter's 64KB cap at 4096 output tokens.
function eventRuns(events) {
  const runs = [];
  for (const e of events) {
    const last = runs.at(-1);
    if (last && last.type === e.event.type) last.count += 1;
    else runs.push({ seq: e.seq, type: e.event.type, count: 1 });
  }
  return runs;
}

function checkCompleted(result) {
  const { events, outcome } = result;
  assert.equal(outcome.status, 'completed', 'turn ' + outcome.status + ': ' + JSON.stringify(outcome.error ?? outcome.reason ?? null));
  assert.ok(events.length > 0);
  const first = events[0];
  for (const [index, envelope] of events.entries()) {
    const parsed = parseEnvelope(envelope);
    assert.ok(parsed.ok && parsed.value !== null, `Invalid engine envelope at ${index}`);
    assert.equal(envelope.session, first.session);
    assert.equal(envelope.turn, first.turn);
    assert.equal(envelope.seq, first.seq + index);
  }
  const terminals = events.filter(item => terminalTypes.has(item.event.type));
  assert.equal(terminals.length, 1);
  assert.equal(terminals[0].event.type, 'turn.completed');
  assert.equal(events.at(-1), terminals[0]);
  assert.ok(outcome.answer?.trim());
}

const watchdog = setTimeout(() => {
  process.stderr.write('ENGINE_CONTRACT_FAILED watchdog timeout\n');
  process.exit(2);
}, (20 + Math.floor(outputLimit / 32)) * 1000);
try {
  const transport = deepseekTransport();
  const result = await consume(engineWith(transport).ask(question));
  checkCompleted(result);
  assert.equal(transport.calls.count, 1);
  assert.equal(unexpectedNetwork, 0);
  process.stdout.write(JSON.stringify({engine:'TradingAgents',commit,mode:'deepseek_live',
    node_version:process.versions.node, provider: 'DeepSeek', model: MODEL,
    ...(workflowPrompt !== null ? { prompt_sha256: transport.calls.promptSha256 } : {}),
    answer:result.outcome.answer,usage:result.outcome.usage,
    transport_calls:transport.calls.count,external_calls:transport.calls.count,
    events:eventRuns(result.events)})+'\n');
} catch (error) {
  const reason=String(error?.message ?? error).replaceAll(process.env.DEEPSEEK_API_KEY || '\0', '[redacted]').slice(0, 300);
  process.stderr.write('ENGINE_CONTRACT_FAILED ' + reason + '\n'); process.exitCode=1;
}
finally { clearTimeout(watchdog); }
