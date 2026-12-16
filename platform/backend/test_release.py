"""Release integrity and HTTP front-door boundary tests, no database needed."""
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time

import pytest

import release_bundle as bundle
import runtime
import runtime_web as web


def miniature(root):
    backend=root/'platform/backend';(backend/'migrations/versions').mkdir(parents=True)
    (backend/'migrations/versions/001.py').write_text("revision='001'\ndown_revision=None\n")
    immutable=['platform/backend'];inventory={'platform/backend/'+k:v for k,v in bundle.files(backend).items()}
    data=dict(schema_version=1,migration_head='001',immutable_roots=immutable,files=inventory)
    data['release_id']=bundle.fingerprint(data);(root/'release.json').write_text(json.dumps(data));return data


def test_release_tamper_and_extra_code(tmp_path):
    miniature(tmp_path);bundle.verify(tmp_path)
    migration=tmp_path/'platform/backend/migrations/versions/001.py'
    original=migration.read_bytes()
    migration.write_bytes(original.replace(b'001',b'999'))
    with pytest.raises(ValueError,match='RELEASE_FILES_CHANGED'): bundle.verify(tmp_path)
    migration.write_bytes(original)
    (tmp_path/'platform/backend/extra.py').write_text('pass')
    with pytest.raises(ValueError,match='RELEASE_FILES_CHANGED'): bundle.verify(tmp_path)


def test_release_manifest_path_escape(tmp_path):
    data=miniature(tmp_path);data['files']['../outside']={}
    data['release_id']=bundle.fingerprint({k:v for k,v in data.items() if k!='release_id'})
    (tmp_path/'release.json').write_text(json.dumps(data))
    with pytest.raises(ValueError): bundle.verify(tmp_path)


def test_changed_manifest_fingerprint(tmp_path):
    data=miniature(tmp_path);data['migration_head']='999';(tmp_path/'release.json').write_text(json.dumps(data))
    with pytest.raises(ValueError): bundle.verify(tmp_path)


def test_install_rejects_incompatible_interpreter_before_creating_venvs(tmp_path, monkeypatch):
    data=miniature(tmp_path)
    data.update(python='3.12.10', system=bundle.platform.system(), machine=bundle.platform.machine())
    data['release_id']=bundle.fingerprint({key:value for key,value in data.items() if key!='release_id'})
    (tmp_path/'release.json').write_text(json.dumps(data))
    monkeypatch.setattr(bundle.subprocess, 'check_output', lambda *args, **kwargs: '3.13.0\n')

    with pytest.raises(ValueError, match='RELEASE_PLATFORM_MISMATCH'):
        bundle.install(tmp_path)

    assert not (tmp_path/'platform/.tmp/m1').exists()
    assert not (tmp_path/'platform/.venv-m0-qlib').exists()


def test_runtime_state_survives_transient_windows_file_lock(tmp_path,monkeypatch):
    state=tmp_path/'state.json'
    runtime.save(state,{'status':'starting'})
    replace=Path.replace
    attempts=0

    def replace_after_unlock(path,target):
        nonlocal attempts
        attempts+=1
        if attempts==1:
            raise PermissionError('state file locked by a reader')
        return replace(path,target)

    monkeypatch.setattr(Path,'replace',replace_after_unlock)
    runtime.save(state,{'status':'running'})

    assert attempts==2
    assert json.loads(state.read_text())=={'status':'running'}
    assert not state.with_suffix('.new').exists()


def test_redaction_keeps_no_dsn_or_password():
    clean=runtime.redactor(dict(QUANTAI_DATABASE_URL='postgresql://a:private@localhost/test',MODEL_API_KEY='model-private'))
    result=clean('failed postgresql://a:private@localhost/test redis://b:other@localhost model-private')
    assert 'private' not in result and 'other' not in result and len(clean('x'*100000))<=16384


@pytest.fixture
def front(tmp_path,monkeypatch):
    (tmp_path/'index.html').write_text('built application');(tmp_path/'asset.js').write_text('asset')
    monkeypatch.setattr(web,'DIST',tmp_path)
    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200);self.send_header('Set-Cookie','one=1; Secure');self.send_header('Set-Cookie','two=2; Secure')
            self.send_header('Content-Type','text/event-stream');self.end_headers()
            self.wfile.write(b'data: first\n\n');self.wfile.flush();time.sleep(.25);self.wfile.write(b'data: last\n\n')
        def do_POST(self):
            body=self.rfile.read(int(self.headers['Content-Length']))
            self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*args): pass
    upstream=ThreadingHTTPServer(('127.0.0.1',0),Upstream)
    monkeypatch.setenv('QA_API_PORT',str(upstream.server_port))
    server=web.Server(('127.0.0.1',0),web.Handler)
    for s in (upstream,server): threading.Thread(target=s.serve_forever,daemon=True).start()
    yield server.server_port
    for s in (server,upstream): s.shutdown();s.server_close()


def request(port,path,method='GET',headers=None,body=None):
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=3)
    conn.request(method,path,headers=headers or {},body=body);response=conn.getresponse()
    status=response.status;data=response.read();conn.close();return status,data


def test_static_and_no_private_files(front):
    assert request(front,'/')==(200,b'built application')
    for path in ('/release.json','/backend/local-env.ps1','/unknown','/%2e%2e/private','/a%5cb'):
        assert request(front,path)[0] in (400,404)
    assert request(front,'/','POST')[0]==405


def test_proxy_stream_flush_and_multiple_cookies(front):
    conn=http.client.HTTPConnection('127.0.0.1',front,timeout=3);start=time.monotonic()
    conn.request('GET','/api/v1/events');response=conn.getresponse()
    assert len([v for k,v in response.getheaders() if k.lower()=='set-cookie'])==2
    assert response.readline()==b'data: first\n'
    assert time.monotonic()-start<.2
    assert b'data: last' in response.read();conn.close()


def test_proxy_body_and_size_limits(front):
    assert request(front,'/api/v1/example','POST',body=b'{"x":1}')==(200,b'{"x":1}')
    assert request(front,'/api/v1/example','POST',headers={'Content-Length':'2097153'})[0]==413
    assert request(front,'/api/v1/example','POST',headers={'Transfer-Encoding':'chunked'},body=b'0\r\n\r\n')[0]==400
