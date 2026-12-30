"""Loopback DeepSeek-compatible test double for the automated suites only.

Product code has a single model path (DeepSeek). Tests point `QUANTAI_DEEPSEEK_BASE_URL` at this
server, which `model_catalog` accepts only on a loopback address. Replies are derived from the
request so evidence-bound contracts (joint labels, cited dates, tool-calling) are exercised
end to end. `POST /__double/behavior` switches failure modes for the next requests.

    python deepseek_test_double.py <port>
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import sys
import threading
import time

_state = dict(stall=False, status=None, calls=0)
_lock = threading.Lock()
SYMBOL = re.compile(r'\b(XSHG|XSHE|XBSE|BJSE):(\d{6})\b')
DATE = re.compile(r'\b(\d{4}-\d{2}-\d{2})\b')


def _text(message):
    content = message.get('content')
    if isinstance(content, list):
        return ''.join(part.get('text', '') for part in content if isinstance(part, dict))
    return content or ''


def _joint_answer(prompt):
    head, _, raw_evidence = prompt.rpartition('\nEvidence: ')
    evidence = json.loads(raw_evidence)
    template = json.loads(head[head.index('{"schema_version"'):])
    last = evidence['bars'][-1]
    label = 'up_session' if last['close'] > last['open'] else 'down_session' if last['close'] < last['open'] else 'flat_session'
    stance = {'up_session': 'bullish', 'down_session': 'bearish', 'flat_session': 'neutral'}[label]
    return json.dumps(dict(
        schema_version=template['schema_version'], instrument=template['instrument'], as_of=template['as_of'],
        evidence_sha256=template['evidence_sha256'], citations=template['citations'], label=label,
        ai_stance=stance, ai_score=60, confidence='medium', key_risks=['Four sessions are a short sample.'],
        assessment=f"Final session {last['date']} closed at {last['close']} against an open of {last['open']}."),
        separators=(',', ':'))


def _json_answer(system, payload):
    if '因子候选' in system:
        return dict(ideas=[dict(family='momentum',window=5),dict(family='pressure',window=3)])
    if 'DSL 生成器' in system:
        return dict(name='Test double draft', params=dict(
            entry_logic='all', entry_rules=[dict(indicator='return_5', op='gt', value=0.01)], exit_rules=[],
            rank_by='return_5', rank_order='desc', top_n=3, hold_days=5, stop_loss_pct=0.08,
            take_profit_pct=None, max_position_weight=0.3), rationale=['Derived from the request.'], warnings=[])
    if '回测复盘' in system:
        return dict(params=payload.get('rule_tuned_dsl') or {}, diagnosis_note='Metrics reviewed as supplied.')
    if '滚动研究诊断' in system:
        return dict(suggested_config=payload.get('current_config') or {}, diagnosis_note='Metrics reviewed as supplied.')
    if 'summary' in system and 'action_note' in system:
        return dict(summary='Signals reviewed.', action_note='No change.', risk_note='Not investment advice.')
    if 'headline' in system:
        return dict(headline='Week reviewed.', highlights=['Ledger reviewed.', 'Risk reviewed.'],
                    next_week_focus=['Keep discipline.'])
    return dict(verdict='Compared as supplied.', leader_code=None, risk_alerts=[])


def _plain_answer(prompt):
    dates = DATE.findall(prompt)
    cited = f' Latest cited session: {max(dates)}.' if dates else ''
    return 'Observation: the supplied evidence was reviewed without outside context.' + cited


def _history_rows(text):
    lines = text.splitlines()
    for at, line in enumerate(lines):
        if line.startswith('dates,'):
            close = line.split(',').index('closes')
            for row in lines[at + 1:]:
                cells = row.split(',')
                if DATE.fullmatch(cells[0]) and len(cells) > close and cells[close]:
                    yield cells[0], float(cells[close])


def _latest_bar(messages):
    """Latest (date, close) seen in tool results (history, quote, specialist reply); never invented."""
    seen = []
    for message in messages:
        if message.get('role') != 'tool':
            continue
        text = _text(message)
        seen.extend(_history_rows(text))
        seen.extend((d, float(c)) for c, d in re.findall(r'\bprice ([0-9.]+);.*?session_date \w+ (\d{4}-\d{2}-\d{2})', text))
        seen.extend((d, float(c)) for c, d in re.findall(r'latest close ([0-9.]+) on (\d{4}-\d{2}-\d{2})', text))
    return max(seen) if seen else (None, None)


def _multi_agent_step(request):
    """Scripted tool use for the multi-agent bridge: quote, delegate, specialist history, synthesis."""
    offered = [t.get('function', {}).get('name') for t in request.get('tools') or []]
    called = [c.get('function', {}).get('name') for m in request['messages'] if m.get('role') == 'assistant'
              for c in m.get('tool_calls') or []]
    transcript = ' '.join(_text(m) for m in request['messages'])
    found = SYMBOL.search(transcript)
    symbol = f'{found.group(1)}:{found.group(2)}' if found else 'XSHE:000001'
    dates = DATE.findall(transcript)
    day = max(dates) if dates else ''
    bar_date, close = _latest_bar(request['messages'])
    observed = f'latest close {close} on {bar_date}' if close is not None else 'no verified close'

    def call(name, arguments):
        return dict(role='assistant', tool_calls=[dict(index=0, id=f'call-{name}', type='function',
                    function=dict(name=name, arguments=json.dumps(arguments)))]), 'tool_calls'

    if 'run_agent' in offered:
        if 'quote' not in called and 'quote' in offered:
            return call('quote', dict(symbols=[symbol]))
        if 'run_agent' not in called:
            return call('run_agent', dict(agent='quant', title=f'Quant review for {symbol}',
                                          brief=f'Review daily price history for {symbol} through {day}.'))
    elif offered and 'price_history' in offered:
        if 'price_history' not in called:
            return call('price_history', dict(symbol=symbol, interval='daily', period='3mo'))
        return dict(role='assistant', content=f'[Quant Specialist] Local PIT history for {symbol}: {observed}. '
                    f'Historical patterns are not predictive.'), 'stop'
    return dict(role='assistant', content=f'Multi-agent research report ({symbol}, as of {day}):\n'
                f'- Observations: {observed} via the local PIT tools.\n'
                f'- Risks: historical observations do not guarantee future returns; not investment advice.'), 'stop'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _send(self, status, body, content_type='application/json'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self):
        header = self.headers.get('Authorization', '')
        return header.startswith('Bearer ') and len(header) > len('Bearer ')

    def do_GET(self):
        if self.path == '/__double/calls':
            return self._send(200, dict(calls=_state['calls']))
        if self.path != '/models':
            return self._send(404, dict(error='not found'))
        if not self._authorized():
            return self._send(401, dict(error='unauthorized'))
        return self._send(200, dict(object='list', data=[dict(id='deepseek-flash', object='model')]))

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        if self.path == '/__double/behavior':
            with _lock:
                _state.update(stall=bool(body.get('stall')), status=body.get('status'))
            return self._send(200, dict(_state))
        if self.path != '/chat/completions':
            return self._send(404, dict(error='not found'))
        if not self._authorized():
            return self._send(401, dict(error='unauthorized'))
        with _lock:
            _state['calls'] += 1
            stall, status = _state['stall'], _state['status']
        if status:
            return self._send(int(status), dict(error=dict(message='Test double failure.')))
        if stall:
            time.sleep(60)
            return
        messages = body.get('messages') or []
        system = next((_text(m) for m in messages if m.get('role') == 'system'), '')
        prompt = next((_text(m) for m in reversed(messages) if m.get('role') == 'user'), '')
        if body.get('tools') or any(m.get('role') == 'tool' for m in messages):
            delta, finish = _multi_agent_step(body)
        elif '\nEvidence: ' in prompt and '"evidence_sha256"' in prompt:
            delta, finish = dict(role='assistant', content=_joint_answer(prompt)), 'stop'
        elif (body.get('response_format') or {}).get('type') == 'json_object':
            try:
                payload = json.loads(prompt)
            except ValueError:
                payload = {}
            delta, finish = dict(role='assistant', content=json.dumps(_json_answer(system, payload), ensure_ascii=False)), 'stop'
        else:
            delta, finish = dict(role='assistant', content=_plain_answer(prompt)), 'stop'
        limit = int(body.get('max_tokens') or 512)
        completion = max(1, min(limit, len(json.dumps(delta)) // 4 + 1))
        usage = dict(prompt_tokens=max(1, len(json.dumps(messages)) // 4), completion_tokens=completion)
        usage['total_tokens'] = usage['prompt_tokens'] + usage['completion_tokens']
        model = body.get('model') or 'deepseek-flash'
        if not body.get('stream'):
            message = {k: v for k, v in delta.items() if k != 'tool_calls'}
            return self._send(200, dict(id='double', object='chat.completion', model=model, usage=usage,
                                        choices=[dict(index=0, message=message, finish_reason=finish)]))

        def chunk(choices, extra=None):
            return 'data: ' + json.dumps(dict(id='double', object='chat.completion.chunk', created=0, model=model,
                                              choices=choices, **(extra or {}))) + '\n\n'
        stream = (chunk([dict(index=0, delta=delta, finish_reason=None)])
                  + chunk([dict(index=0, delta={}, finish_reason=finish)])
                  + chunk([], dict(usage=usage)) + 'data: [DONE]\n\n')
        self._send(200, stream.encode(), 'text/event-stream')


def serve(port=0):
    """Start on a loopback port in a daemon thread; returns the server (`server.server_port`)."""
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def behave(stall=False, status=None):
    """Set the failure mode of the running double (shared with worker processes)."""
    import os
    import httpx
    httpx.post(os.environ['QUANTAI_DEEPSEEK_BASE_URL'] + '/__double/behavior',
               json=dict(stall=stall, status=status), timeout=5, trust_env=False).raise_for_status()


def calls():
    import os
    import httpx
    return httpx.get(os.environ['QUANTAI_DEEPSEEK_BASE_URL'] + '/__double/calls', timeout=5, trust_env=False).json()['calls']


if __name__ == '__main__':
    main_server = ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), Handler)
    main_server.daemon_threads = True
    main_server.serve_forever()
