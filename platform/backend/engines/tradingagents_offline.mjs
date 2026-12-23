import { execFileSync } from 'node:child_process';
/** Exercise the actual TradingAgents program and JSONL APIs with an offline model transport. */
import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { existsSync } from 'node:fs';
import { resolveTradingAgentsDir } from './tradingagents_paths.mjs';

const commit = '1441337941cfca71085719daa1997cb3a4335694';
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
const version = JSON.parse(await readFile(join(upstream, 'package.json'), 'utf8')).version;
const evidence = process.argv[4] ? JSON.parse(await readFile(process.argv[4],'utf8')) : null;
const workflowPrompt = evidence?.kind === 'workflow_prompt' ? evidence.prompt : null;
const jointEvidence = evidence && evidence.kind !== 'single_stock' && workflowPrompt === null;
let answer='Synthetic contract fixture.';
const live = process.argv[3] === 'deepseek';
if(jointEvidence){
  assert.equal(evidence.schema_version,1);
  assert.match(evidence.instrument,/^(SYNTH_\d+|CN:(SH|SZ|BJ):\d{6})$/);
  assert.ok(evidence.bars.length>=1 && evidence.bars.length<=4);
  assert.ok(evidence.bars.every(b=>b.instrument_id===evidence.instrument && b.date<=evidence.as_of));
  const last=evidence.bars.at(-1);
  assert.equal(last.date,evidence.as_of);
  const label=last.close>last.open?'up_session':last.close<last.open?'down_session':'flat_session';
  // This is an explicitly deterministic response fixture, not model inference.
  const evidenceHash=createHash('sha256').update(await readFile(process.argv[4])).digest('hex');
  answer=JSON.stringify({schema_version:1,instrument:evidence.instrument,as_of:evidence.as_of,label,evidence_sha256:evidenceHash,
    citations:[{snapshot_version:evidence.snapshot_version,instrument:evidence.instrument,date:evidence.as_of,fields:['open','close'],evidence_sha256:evidenceHash}]});
}
const liveQuestion = jointEvidence
  ? 'Analyze the supplied daily bars and read-only quant_context (never alter quant numbers) and return ONLY valid compact JSON in this exact schema. Verify label using the final bar open and close. Copy schema_version, instrument, as_of, evidence_sha256, and citations verbatim without altering a single character. Independently score ai_score (0-100 number), set ai_stance ("bullish", "bearish", or "neutral"), confidence ("low", "medium", or "high"), key_risks (1-3 brief strings), and write a concise assessment (under 100 words) explaining agreement or divergence with quant_context based strictly on the supplied evidence. ' + JSON.stringify({...JSON.parse(answer), label: 'up_session | down_session | flat_session', ai_stance: 'bullish | bearish | neutral', ai_score: 65, confidence: 'medium', key_risks: ['<brief risk>'], assessment: '<concise evidence-based observation under 100 words>'}) + '\nEvidence: ' + JSON.stringify(evidence)
  : 'Analyze only the supplied daily bars, quantitative_summary, and point-in-time fundamental_disclosures (if present). Distinguish observations, interpretations, risks, and uncertainties. Cite the exact YYYY-MM-DD dates you use from the evidence. Do not invent market context or recommend trades. Reply in the requested language. ' + JSON.stringify(evidence);
if (workflowPrompt !== null) {
  assert.ok(typeof workflowPrompt === 'string' && Buffer.byteLength(workflowPrompt) <= 16000);
  answer = 'Offline model fixture. Prompt SHA-256: ' + createHash('sha256').update(workflowPrompt).digest('hex');
}
const question=workflowPrompt ?? (live?liveQuestion:evidence?'Return the evidence-bound synthetic session label: '+JSON.stringify(evidence):'Return the fixed offline contract fixture.');
const endpoint = live ? 'https://api.deepseek.com' : 'https://offline-model.invalid/v1';
const nativeFetch = globalThis.fetch;
const fixedTime = new Date('2024-01-02T00:00:00Z');
const terminalTypes = new Set(['turn.completed', 'turn.failed', 'turn.cancelled']);

let unexpectedNetwork = 0;
globalThis.fetch = async () => {
  unexpectedNetwork++;
  throw new Error('Unexpected global fetch in offline experiment');
};

const load = path => import(pathToFileURL(join(upstream, 'dist', path)));
const [{ createEngine }, { runHeadless, EXIT }, { parseEnvelope }, { DEFAULT_LIMITS }] = await Promise.all([
  load('engine/factory.js'), load('headless/run.js'), load('contracts/events.js'), load('contracts/limits.js'),
]);

function modelTransport(mode) {
  const calls = { count: 0, aborted: 0 };
  function chunk(choices, usage) {
    return `data: ${JSON.stringify({ id: 'fixture', object: 'chat.completion.chunk', created: 0,
      model: 'offline-fixture', choices, ...(usage ? { usage } : {}) })}\n\n`;
  }
  const choice = (delta, finish_reason = null) => ({ index: 0, delta, finish_reason });
  const textBytes = new TextEncoder();
  return {
    calls,
    async fetch(input, init) {
      assert.equal(String(input), `${endpoint}/chat/completions`);
      assert.equal(init?.method, 'POST');
      const body = JSON.parse(init.body);
      assert.equal(body.model, 'offline-fixture');
      assert.equal(body.stream, true);
      if (workflowPrompt !== null) {
        const userMessage = body.messages.findLast(message => message.role === 'user');
        const submittedPrompt = typeof userMessage?.content === 'string' ? userMessage.content :
          userMessage?.content?.map(part => part.text ?? '').join('');
        assert.equal(submittedPrompt, workflowPrompt);
        calls.promptSha256 = createHash('sha256').update(submittedPrompt).digest('hex');
      }
      calls.count++;
      if (mode === 'fail') {
        return Response.json({ error: { message: 'Fixture rejected the request.', type: 'fixture_error' } },
          { status: 400 });
      }
      const signal = init.signal;
      assert.ok(signal instanceof AbortSignal);
      let abort;
      const stream = new ReadableStream({
        start(controller) {
          const isToolStep = mode === 'calc' && calls.count === 1;
          const delta = isToolStep ? { role: 'assistant', tool_calls: [{ index: 0, id: 'fixture-calc',
            type: 'function', function: { name: 'calc', arguments: '{"expression":"a+b","values":{"a":2,"b":3}}' } }] }
            : { role: 'assistant', content: answer };
          controller.enqueue(textBytes.encode(chunk([choice(delta)])));
          if (mode === 'stall') {
            abort = () => {
              calls.aborted++;
              controller.error(signal.reason);
            };
            signal.addEventListener('abort', abort, { once: true });
            if (signal.aborted) abort();
            return;
          }
          controller.enqueue(textBytes.encode(chunk([choice({}, isToolStep ? 'tool_calls' : 'stop')])));
          controller.enqueue(textBytes.encode(chunk([], { prompt_tokens: 12, completion_tokens: 4, total_tokens: 16 })));
          controller.enqueue(textBytes.encode('data: [DONE]\n\n'));
          controller.close();
        },
        cancel() {
          if (abort) signal.removeEventListener('abort', abort);
        },
      });
      return new Response(stream, { headers: { 'content-type': 'text/event-stream' } });
    },
  };
}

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
    return nativeFetch(input, {
      method: 'POST',
      redirect: 'error',
      signal: init.signal,
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + process.env.DEEPSEEK_API_KEY },
      body: JSON.stringify({ model: 'deepseek-flash', messages: request.messages,
        stream: true, stream_options: { include_usage: true }, max_tokens: outputLimit,
        thinking: { type: 'disabled' },
        ...(jointEvidence ? { response_format: { type: 'json_object' } } : {}) }),
    });
  } };
}

function engineWith(transport, limits = DEFAULT_LIMITS) {
  return createEngine({
    model: { provider: 'openai-compatible', baseURL: endpoint, model: live ? 'deepseek-flash' : 'offline-fixture', thinking: 'none',
      sampling: { thinking: {}, plain: {} } },
    version, limits, today: fixedTime, contextWindow: 65536, modelLimits: { output: outputLimit },
    fetch: transport.fetch, providers: {}, catalog: { agents: [], skills: [] },
  });
}

async function consume(turn, onEvent = () => {}) {
  const events = [];
  for await (const envelope of turn.events) {
    events.push(envelope);
    onEvent(envelope);
  }
  return { events, outcome: await turn.outcome };
}

function checkTurn(result, status, expectedTerminal) {
  const { events, outcome } = result;
  assert.equal(outcome.status, status);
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
  assert.equal(terminals[0].event.type, expectedTerminal);
  assert.equal(events.at(-1), terminals[0]);
}

function checkCompleted(result) {
  checkTurn(result, 'completed', 'turn.completed');
  const types = result.events.map(item => item.event.type);
  assert.ok(types.indexOf('turn.started') >= 0);
  assert.ok(types.indexOf('model.text.delta') > types.indexOf('turn.started'));
  assert.ok(types.indexOf('model.step.completed') > types.indexOf('model.text.delta'));
  assert.equal(result.outcome.answer, answer);
  assert.equal(result.outcome.usage.inputTokens, 12);
  assert.equal(result.outcome.usage.outputTokens, 4);
}

function jsonlOutput(events, onEvent = () => {}) {
  return { write(line, done) {
    const envelope = JSON.parse(line);
    events.push(envelope);
    done(onEvent(envelope));
  } };
}

async function headless(engine, signal, onEvent) {
  const events = [];
  const result = await runHeadless(engine, question, { format: 'jsonl', signal,
    out: jsonlOutput(events, onEvent), err: { write(_line, done) { done(); } } });
  return { events, ...result };
}

const watchdog = setTimeout(() => process.exit(2), 20000);
try {
  const transportMode=process.argv[3] || 'success';
  assert.ok(['success','stall','deepseek'].includes(transportMode));
  const transport = live ? deepseekTransport() : modelTransport(transportMode);
  const result = await consume(engineWith(transport).ask(question));
  if (live) {
    checkTurn(result, 'completed', 'turn.completed');
    assert.ok(result.outcome.answer?.trim());
    assert.equal(transport.calls.count, 1);
  } else checkCompleted(result);
  assert.equal(unexpectedNetwork, 0);
  process.stdout.write(JSON.stringify({engine:'TradingAgents',commit,mode:live?'deepseek_live':'offline_contract',
    node_version:process.versions.node,
    ...(live ? { provider: 'DeepSeek', model: 'deepseek-flash' } : {}),
    ...(workflowPrompt !== null ? { prompt_sha256: transport.calls.promptSha256 } : {}),
    answer:result.outcome.answer,usage:result.outcome.usage,
    transport_calls:transport.calls.count,external_calls:live?transport.calls.count:0,
    events:result.events.map(e=>({seq:e.seq,type:e.event.type}))})+'\n');
} catch (_) { process.stderr.write('ENGINE_CONTRACT_FAILED\n'); process.exitCode=1; }
finally { clearTimeout(watchdog); }
