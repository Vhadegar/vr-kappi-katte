import struct
from fastapi.testclient import TestClient
from kk.api import app


def test_install_assets_and_scope():
    c=TestClient(app)
    response=c.get('/manifest.webmanifest');assert response.status_code==200
    manifest=response.json()
    assert manifest['display']=='standalone' and manifest['start_url']=='/' and manifest['scope']=='/'
    for icon in manifest['icons']:
        raw=c.get(icon['src']).content
        assert raw[:8]==b'\x89PNG\r\n\x1a\n'
        width,height=struct.unpack('>II',raw[16:24])
        assert f'{width}x{height}'==icon['sizes']
    assert c.get('/sw.js').headers['service-worker-allowed']=='/'
    assert c.get('/icons/not-an-icon.png').status_code==404
    assert c.get('/api/state').status_code==401
    assert 'no offline payment or order queue' in c.get('/offline.html').text
