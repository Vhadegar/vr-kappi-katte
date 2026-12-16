import json
import queue
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest
from dotenv import dotenv_values
from kk import fixed_https

TUNNEL='11111111-2222-3333-4444-555555555555'


def test_hostname_defaults_to_restaurant(monkeypatch):
    monkeypatch.delenv('VR_PERMANENT_HOST',raising=False)
    assert fixed_https.hostname()=='kappikatte.example.com'


@pytest.mark.parametrize('value',['https://kappikatte.example.com','host/path','bad host.in','-bad.example.in','example.in:8096'])
def test_invalid_hostname_rejected(value,monkeypatch):
    monkeypatch.setenv('VR_PERMANENT_HOST',value)
    with pytest.raises(ValueError):fixed_https.hostname()


def test_config_contains_only_named_host_and_catch_all():
    result=fixed_https.config_text(TUNNEL,Path('C:/Users/Dell User/.cloudflared')/(TUNNEL+'.json'),'kappikatte.example.com',8096)
    assert 'service: http://127.0.0.1:8096' in result
    assert result.count('hostname:')==1 and 'http_status:404' in result
    assert json.dumps(str(Path('C:/Users/Dell User/.cloudflared')/(TUNNEL+'.json'))) in result
    with pytest.raises(ValueError):fixed_https.config_text('invalid-id','file','kappikatte.example.com',8096)


def test_only_dedicated_tunnel_selected(monkeypatch):
    result=Mock(stdout=json.dumps([{'name':'other-project','id':'do-not-use'},{'name':'vr-kappi-katte-dell','id':TUNNEL},{'name':'vr-kappi-katte-dell','id':'deleted','deleted_at':'2026-01-01'}]))
    run=Mock(return_value=result);monkeypatch.setattr(fixed_https.subprocess,'run',run)
    assert fixed_https.list_tunnels('cloudflared')==[{'name':'vr-kappi-katte-dell','id':TUNNEL}]


def test_startup_does_not_report_registered_without_connection():
    messages=queue.Queue();messages.put('connector failed');messages.put(None)
    with pytest.raises(ValueError):fixed_https.await_registered(Mock(),messages)
    messages.put('Registered tunnel connection connIndex=0')
    fixed_https.await_registered(Mock(),messages)


def test_public_verification_distinguishes_unreachable_and_wrong_app(monkeypatch):
    monkeypatch.setattr(fixed_https.urllib.request,'urlopen',Mock(side_effect=OSError('DNS pending')))
    assert not fixed_https.public_ready('https://kappikatte.example.com')
    response=Mock(status=200);response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
    response.read=Mock(return_value=b'{"name":"Other app"}')
    monkeypatch.setattr(fixed_https.urllib.request,'urlopen',Mock(return_value=response))
    assert not fixed_https.public_ready('https://kappikatte.example.com')
    response.read=Mock(return_value=json.dumps({'name':'Kaapi Katte · ಕಾಫಿ ಕಟ್ಟೆ'}).encode('utf-8'))
    assert fixed_https.public_ready('https://kappikatte.example.com')


def prepare_configuration(monkeypatch,tmp_path):
    home=tmp_path/'home';certdir=home/'.cloudflared';certdir.mkdir(parents=True)
    (certdir/'cert.pem').write_text('test old certificate')
    (certdir/(TUNNEL+'.json')).write_text('{}')
    monkeypatch.setattr(fixed_https.Path,'home',lambda:home)
    monkeypatch.setattr(fixed_https,'ROOT',tmp_path)
    monkeypatch.setattr(fixed_https,'preflight',lambda:None)
    monkeypatch.setattr(fixed_https,'find_cloudflared',lambda:'cloudflared')
    monkeypatch.setattr(fixed_https,'list_tunnels',lambda exe:[{'id':TUNNEL}])
    monkeypatch.setenv('VR_PERMANENT_HOST','billing.kkdhabamdg.in')
    monkeypatch.setenv('VR_PERMANENT_PORT','8096')
    (tmp_path/'.env').write_text('VR_SERVER=DELL\\SQL\nVR_PERMANENT_HOST=billing.kkdhabamdg.in\n')
    path=fixed_https.config_path();path.parent.mkdir(parents=True);path.write_text('previous configuration')
    return certdir,path


def test_explicit_hostname_updates_old_env_and_only_routes_new_host(monkeypatch,tmp_path):
    certdir,path=prepare_configuration(monkeypatch,tmp_path)
    run=Mock();monkeypatch.setattr(fixed_https.subprocess,'run',run)
    fixed_https.configure('kappikatte.example.com')
    saved=dotenv_values(tmp_path/'.env')
    assert saved['VR_PERMANENT_HOST']=='kappikatte.example.com' and saved['VR_SERVER']=='DELL\\SQL'
    assert 'kappikatte.example.com' in path.read_text()
    assert run.call_args_list[-1].args[0][-1]=='kappikatte.example.com'


def test_failed_route_preserves_previous_configuration_and_env(monkeypatch,tmp_path):
    certdir,path=prepare_configuration(monkeypatch,tmp_path)
    def run(args,**kwargs):
        if 'dns' in args:raise RuntimeError('DNS route failed')
    monkeypatch.setattr(fixed_https.subprocess,'run',run)
    with pytest.raises(RuntimeError):fixed_https.configure('kappikatte.example.com')
    assert path.read_text()=='previous configuration'
    assert dotenv_values(tmp_path/'.env')['VR_PERMANENT_HOST']=='billing.kkdhabamdg.in'


def test_failed_reauthorization_restores_old_certificate(monkeypatch,tmp_path):
    certdir,path=prepare_configuration(monkeypatch,tmp_path)
    monkeypatch.setattr(fixed_https.subprocess,'run',Mock(side_effect=RuntimeError('Sign-in stopped')))
    with pytest.raises(RuntimeError):fixed_https.configure('kappikatte.example.com',reauthorize=True)
    assert (certdir/'cert.pem').read_text()=='test old certificate'
    assert path.read_text()=='previous configuration'


def test_existing_tunnel_mode_runs_only_app_with_correct_https_origin(monkeypatch):
    monkeypatch.setattr('sys.argv',['fixed_https','--app-only','--hostname','kappikatte.example.com'])
    monkeypatch.setenv('VR_PERMANENT_HOST','billing.kkdhabamdg.in')
    monkeypatch.setenv('VR_PERMANENT_PORT','8096')
    run=Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr(fixed_https.subprocess,'run',run)
    monkeypatch.setattr(fixed_https,'find_cloudflared',Mock(side_effect=AssertionError('Must not start another tunnel')))
    fixed_https.main()
    assert run.call_count==1
    args=run.call_args
    assert args.kwargs['env']['VR_PUBLIC_ORIGIN']=='https://kappikatte.example.com'
    assert args.kwargs['env']['VR_COOKIE_SECURE']=='yes'
    assert args.args[0][-4:]==['--host','127.0.0.1','--port','8096']
