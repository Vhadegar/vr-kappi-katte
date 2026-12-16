"""Permanent hostname via a locally managed Cloudflare Tunnel on the Dell."""
import argparse
from datetime import datetime
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from uuid import UUID
from dotenv import set_key

from kk.db import ROOT
from kk.live import find_cloudflared, forward_logs, preflight, stop

DEFAULT_HOST='kappikatte.example.com'
TUNNEL_NAME='vr-kappi-katte-dell'


def hostname():
    value=os.getenv('VR_PERMANENT_HOST',DEFAULT_HOST).strip().lower()
    if not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',value):
        raise ValueError('VR_PERMANENT_HOST must be a DNS hostname, without https:// or a path.')
    return value


def port_number():
    port=int(os.getenv('VR_PERMANENT_PORT','8096'))
    if not 1024<=port<=65535:
        raise ValueError('Choose VR_PERMANENT_PORT between 1024 and 65535.')
    return port


def config_path():
    return ROOT/'data'/'cloudflare'/'vr-kappi-katte.yml'


def config_text(tunnel_id,credentials,host,port):
    tunnel_id=str(UUID(str(tunnel_id)))
    if not re.fullmatch(r'[a-z0-9.-]+',host):
        raise ValueError('Invalid hostname.')
    return '\n'.join([
        'tunnel: '+tunnel_id,
        'credentials-file: '+json.dumps(str(credentials)),
        'protocol: http2',
        'ingress:',
        '  - hostname: '+json.dumps(host),
        '    service: http://127.0.0.1:'+str(port),
        '  - service: http_status:404',''])


def list_tunnels(executable):
    result=subprocess.run([executable,'tunnel','list','--output','json'],capture_output=True,text=True,check=True)
    return [t for t in json.loads(result.stdout) if t.get('name')==TUNNEL_NAME and not t.get('deleted_at')]


def configure(host_override=None,reauthorize=False):
    executable=find_cloudflared();preflight()
    if host_override is not None:
        os.environ['VR_PERMANENT_HOST']=host_override
    host,port=hostname(),port_number()
    home=Path.home()/'.cloudflared'
    cert=home/'cert.pem'
    backup=None
    if reauthorize and cert.is_file():
        backup=home/('cert-before-vr-kappi-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.pem')
        cert.rename(backup)
        print('Previous Cloudflare authorisation certificate preserved at '+str(backup))
    if not cert.is_file():
        print('A Cloudflare sign-in page will open. Authorise the zone containing '+host+'.')
        try:
            subprocess.run([executable,'tunnel','login'],check=True)
        except BaseException:
            if backup and not cert.exists():backup.rename(cert)
            raise
    matches=list_tunnels(executable)
    if not matches:
        subprocess.run([executable,'tunnel','create',TUNNEL_NAME],check=True)
        matches=list_tunnels(executable)
    if len(matches)!=1:
        raise ValueError('Could not identify the dedicated Kaapi Katte tunnel.')
    tunnel_id=str(UUID(matches[0]['id']))
    credentials=home/(tunnel_id+'.json')
    if not credentials.is_file():
        raise ValueError('This tunnel exists but its credential file is missing on this Dell. Restore its credential file; no existing tunnel was deleted.')
    path=config_path();path.parent.mkdir(parents=True,exist_ok=True)
    pending=path.with_suffix('.pending.yml')
    pending.write_text(config_text(tunnel_id,credentials,host,port),encoding='utf-8')
    subprocess.run([executable,'tunnel','--config',str(pending),'ingress','validate'],check=True)
    # No overwrite flag: a pre-existing DNS record for this hostname is never silently replaced.
    subprocess.run([executable,'tunnel','route','dns',tunnel_id,host],check=True)
    pending.replace(path)
    if host_override is not None:
        set_key(str(ROOT/'.env'),'VR_PERMANENT_HOST',host)
    print('\nConfigured https://'+host+'. Cloudflare must show the domain as Active.')
    print('Start START-FIXED-HTTPS.bat. Configuration and tunnel credentials must stay on this Dell.')


def await_registered(process,messages,timeout=90):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:line=messages.get(timeout=1)
        except queue.Empty:
            if process.poll() is not None:break
            continue
        if line is None:break
        if line:print(line,flush=True)
        if line and 'Registered tunnel connection' in line:return
    raise ValueError('Cloudflare did not confirm a connector connection. Check the messages above.')


def public_ready(url):
    try:
        request=urllib.request.Request(url+'/manifest.webmanifest',headers={'Accept':'application/manifest+json'})
        with urllib.request.urlopen(request,timeout=10) as response:
            return response.status==200 and json.load(response).get('name')=='Kaapi Katte · ಕಾಫಿ ಕಟ್ಟೆ'
    except (OSError,ValueError):
        return False


def main():
    parser=argparse.ArgumentParser(description='Kaapi Katte permanent Cloudflare HTTPS')
    parser.add_argument('--configure',action='store_true')
    parser.add_argument('--app-only',action='store_true',help='Use an already-running Cloudflare connector with a dashboard route')
    parser.add_argument('--hostname',help='Save the new hostname after successful configuration')
    parser.add_argument('--reauthorize',action='store_true',help='Back up the existing authorisation certificate and sign in again')
    args=parser.parse_args();server=tunnel=None
    try:
        if args.configure and args.app_only:
            raise ValueError('Choose --configure or --app-only, not both.')
        if args.configure:
            configure(args.hostname,args.reauthorize);return
        if args.app_only:
            if args.reauthorize:raise ValueError('--reauthorize is only for --configure.')
            if args.hostname is not None:os.environ['VR_PERMANENT_HOST']=args.hostname
            host,port=hostname(),port_number()
            env=os.environ.copy();env.update(VR_PUBLIC_ORIGIN='https://'+host,VR_COOKIE_SECURE='yes')
            print('Using the existing tunnel. Its dashboard route must point '+host+' to http://127.0.0.1:'+str(port),flush=True)
            print('Open https://'+host+' and keep this app window open.',flush=True)
            result=subprocess.run([sys.executable,str(ROOT/'app.py'),'--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env)
            if result.returncode:raise ValueError('The app stopped. Read its setup or port error above.')
            return
        if args.hostname or args.reauthorize:
            raise ValueError('--hostname and --reauthorize require --configure.')
        executable=find_cloudflared();preflight()
        host,port=hostname(),port_number();path=config_path()
        if not path.is_file():raise ValueError('Run CONFIGURE-FIXED-HTTPS.bat once first.')
        # Detect an already-used local port before starting any external connector.
        with socket.socket() as s:s.bind(('127.0.0.1',port))
        url='https://'+host
        env=os.environ.copy();env.update(VR_PUBLIC_ORIGIN=url,VR_COOKIE_SECURE='yes')
        flags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0
        server=subprocess.Popen([sys.executable,str(ROOT/'app.py'),'--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,creationflags=flags)
        local=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(60):
            if server.poll() is not None:raise ValueError('The billing server stopped. Read its error above.')
            try:
                with local.open(f'http://127.0.0.1:{port}/',timeout=1) as response:
                    if response.status==200:break
            except (urllib.error.URLError,OSError):time.sleep(.5)
        else:raise ValueError('The local app did not start.')
        messages=queue.Queue()
        tunnel=subprocess.Popen([executable,'tunnel','--config',str(path),'run',TUNNEL_NAME],cwd=ROOT,
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=flags)
        threading.Thread(target=forward_logs,args=(tunnel.stdout,messages),daemon=True).start()
        await_registered(tunnel,messages)
        print('\nPERMANENT ADDRESS: '+url,flush=True)
        if public_ready(url):print('Public HTTPS verified. Open this address on the laptop and phones.',flush=True)
        else:print('Connector is running; public verification is pending. Check Cloudflare domain Active status, DNS and certificate issuance.',flush=True)
        print('Keep this window open and the Dell awake. This address does not change on restart.',flush=True)
        webbrowser.open(url)
        while server.poll() is None and tunnel.poll() is None:
            try:
                line=messages.get(timeout=1)
                if line:print(line,flush=True)
            except queue.Empty:pass
        raise ValueError('The app or tunnel stopped. Restart the launcher; the configured hostname stays the same.')
    except KeyboardInterrupt:print('\nStopping permanent HTTPS access.')
    except Exception as exc:
        print('Permanent HTTPS setup/start failed: '+str(exc),flush=True)
        raise SystemExit(1)
    finally:stop(tunnel);stop(server)


if __name__=='__main__':main()
