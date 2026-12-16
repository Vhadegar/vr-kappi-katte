"""Temporary HTTPS access on the Dell, using an installed Cloudflare Tunnel client."""
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from kk.db import ROOT, connect, one, check_schema

URL_PATTERN = re.compile(r'https://[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com\b')


def find_cloudflared():
    found = shutil.which('cloudflared')
    if found:
        return found
    for parent in (os.getenv('ProgramFiles'), os.getenv('ProgramFiles(x86)')):
        if parent:
            path = Path(parent) / 'cloudflared' / 'cloudflared.exe'
            if path.is_file():
                return str(path)
    local = os.getenv('LOCALAPPDATA')
    if local:
        path = Path(local) / 'Microsoft' / 'WinGet' / 'Links' / 'cloudflared.exe'
        if path.is_file():
            return str(path)
    raise ValueError('Cloudflare Tunnel is not installed. In PowerShell run:\n'
                     'winget install --id Cloudflare.cloudflared --exact\n'
                     'Then close and reopen PowerShell, and run START-LIVE.bat again.')


def preflight():
    with connect() as c:
        check_schema(c)
        if not one(c, "SELECT OBJECT_ID('dbo.AppSessions') AS n")['n']:
            raise ValueError('SQL setup is incomplete. Apply scripts 01,02,03,06 and the Dell permissions script first.')
        if not one(c, 'SELECT COUNT(*) AS n FROM dbo.AppUsers WHERE IsActive=1')['n']:
            raise ValueError('No active users. Run app.py --setup-accounts first.')


def forward_logs(pipe, messages):
    try:
        for line in pipe:
            messages.put(line.rstrip())
    finally:
        messages.put(None)


def await_url(process, messages, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            line = messages.get(timeout=1)
        except queue.Empty:
            if process.poll() is not None:
                break
            continue
        if line is None:
            break
        match = URL_PATTERN.search(line)
        if match:
            return match.group(0)
        print(line, flush=True)
    raise ValueError('Could not create an HTTPS link. Check the tunnel messages above and the Dell internet connection.')


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def main():
    tunnel = server = None
    try:
        executable = find_cloudflared()
        preflight()  # Fail before publishing a tunnel if SQL access or accounts are broken.
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        print('Creating a temporary HTTPS link. Keep this window open.', flush=True)
        print('This makes the app login page reachable over the internet. App passwords remain required.', flush=True)
        messages = queue.Queue()
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
        tunnel = subprocess.Popen([executable, 'tunnel', '--url', f'http://127.0.0.1:{port}', '--protocol', 'http2'],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding='utf-8', errors='replace', creationflags=flags)
        threading.Thread(target=forward_logs, args=(tunnel.stdout, messages), daemon=True).start()
        url = await_url(tunnel, messages)
        environment = os.environ.copy()
        environment.update(VR_PUBLIC_ORIGIN=url, VR_COOKIE_SECURE='yes')
        server = subprocess.Popen([sys.executable, str(ROOT / 'app.py'), '--host', '127.0.0.1', '--port', str(port)],
                                  cwd=ROOT, env=environment, creationflags=flags)
        # Check our local listener without contacting an external visitor or disclosing app data.
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(60):
            if server.poll() is not None:
                raise ValueError('The billing server stopped. Read its error above.')
            try:
                with local.open(f'http://127.0.0.1:{port}/', timeout=1) as response:
                    if response.status == 200:
                        break
            except (urllib.error.URLError, OSError):
                time.sleep(0.5)
        else:
            raise ValueError('The billing server did not start in time.')
        print('\nOPEN THIS ADDRESS ON THE LAPTOP AND PHONES:\n\n' + url + '\n', flush=True)
        print('Use vr_owner / vr_staff and the passwords you created. SQL Server stays private.', flush=True)
        print('The URL is temporary and changes after restart. Ctrl+C stops this link.', flush=True)
        webbrowser.open(url)
        while server.poll() is None and tunnel.poll() is None:
            try:
                line = messages.get(timeout=1)
                if line:
                    print(line, flush=True)
            except queue.Empty:
                pass
        raise ValueError('The app or tunnel stopped. Restart START-LIVE.bat and use its new link.')
    except KeyboardInterrupt:
        print('\nStopping temporary HTTPS access.')
    except Exception as exc:
        print(f'Live startup failed: {exc}', flush=True)
        raise SystemExit(1)
    finally:
        stop(server)
        stop(tunnel)


if __name__ == '__main__':
    main()
