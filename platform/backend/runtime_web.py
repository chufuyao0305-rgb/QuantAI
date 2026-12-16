"""Loopback HTTPS front door for a built release; no development server."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
import os
from pathlib import Path
import ssl
import threading
from urllib.parse import unquote,urlsplit

HOP={'connection','keep-alive','proxy-authenticate','proxy-authorization','te','trailer','transfer-encoding','upgrade'}
DIST=Path(__file__).resolve().parents[1]/'frontend/dist'


class Server(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=64
    slots=threading.BoundedSemaphore(64)

    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request);return
        try: super().process_request(request,address)
        except BaseException: self.slots.release();raise

    def process_request_thread(self,request,address):
        try: super().process_request_thread(request,address)
        finally: self.slots.release()

    def handle_error(self,request,client_address): pass


class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    server_version='QuantAI'
    sys_version=''

    def log_message(self,*args): pass

    def setup(self):
        super().setup();self.connection.settimeout(35)

    def empty(self,status):
        self.send_response(status);self.send_header('Content-Length','0');self.send_header('Connection','close');self.end_headers();self.close_connection=True

    def dispatch(self):
        try:
            parsed=urlsplit(self.path)
            path=unquote(parsed.path,errors='strict')
            if parsed.scheme or parsed.netloc or not path.startswith('/') or '\\' in path or '\x00' in path or any(v in ('.','..') for v in path.split('/')): return self.empty(400)
            lengths=self.headers.get_all('Content-Length',[])
            if self.headers.get('Transfer-Encoding') or len(lengths)>1: return self.empty(400)
            length=int(lengths[0]) if lengths else 0
            if length<0 or length>2*1024*1024: return self.empty(413)
            if path=='/api/v1' or path.startswith('/api/v1/'):
                return self.proxy(length)
            if self.command not in ('GET','HEAD'): return self.empty(405)
            if length: return self.empty(400)
            relative='index.html' if path=='/' else path.lstrip('/')
            root=DIST.resolve();target=root/relative
            if any(part.is_symlink() or part.is_junction() for part in (target,*target.parents) if part!=root.parent and root.parent in part.parents): return self.empty(404)
            target=target.resolve()
            if root not in target.parents or not target.is_file(): return self.empty(404)
            self.send_response(200)
            self.send_header('Content-Type',mimetypes.guess_type(target)[0] or 'application/octet-stream')
            self.send_header('Content-Length',str(target.stat().st_size));self.send_header('X-Content-Type-Options','nosniff');self.end_headers()
            if self.command!='HEAD':
                with target.open('rb') as source:
                    for block in iter(lambda:source.read(65536),b''): self.wfile.write(block)
        except (ValueError,UnicodeError): self.empty(400)
        except (OSError,http.client.HTTPException): self.close_connection=True

    def proxy(self,length):
        upstream=http.client.HTTPConnection('127.0.0.1',int(os.environ['QA_API_PORT']),timeout=30)
        try:
            forbidden=HOP|{v.strip().lower() for v in self.headers.get('Connection','').split(',')}|{'host','content-length'}
            headers={k:v for k,v in self.headers.items() if k.lower() not in forbidden}
            headers['Host']='127.0.0.1:'+os.environ['QA_API_PORT']
            headers['Content-Length']=str(length)
            body=self.rfile.read(length) if length else None
            if body is not None and len(body)!=length: return self.empty(400)
            upstream.request(self.command,self.path,body=body,headers=headers)
            response=upstream.getresponse()
            forbidden=HOP|{v.strip().lower() for v in response.getheader('Connection','').split(',')}
            self.send_response(response.status)
            for key,value in response.getheaders():
                if key.lower() not in forbidden: self.send_header(key,value)
            self.send_header('Connection','close');self.end_headers();self.close_connection=True
            if self.command!='HEAD':
                while block:=response.read1(8192): self.wfile.write(block);self.wfile.flush()
        except (OSError,http.client.HTTPException): self.close_connection=True
        finally: upstream.close()

    do_GET=do_HEAD=do_POST=do_PUT=do_DELETE=do_PATCH=do_OPTIONS=dispatch


def main():
    server=Server(('127.0.0.1',int(os.environ['QA_WEB_PORT'])),Handler)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.minimum_version=ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(os.environ['QA_CERT_PATH'],os.environ['QA_KEY_PATH'])
    server.socket=tls.wrap_socket(server.socket,server_side=True)
    try: server.serve_forever()
    finally: server.server_close()


if __name__=='__main__': main()
