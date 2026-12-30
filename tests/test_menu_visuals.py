from pathlib import Path
from fastapi.testclient import TestClient
from kk.api import app


def test_local_product_assets_are_served_and_cached_without_caching_private_pages():
    client=TestClient(app)
    for name in ['coffee','tea','cold-coffee','lemon','bun','maggi','egg-maggi','combo']:
        r=client.get('/menu-images/'+name+'.png?v=1')
        assert r.status_code==200 and r.content.startswith(b'\x89PNG')
        assert r.headers['cache-control'].startswith('public, max-age=')
    for path in ['/menu-visuals.js','/menu-visuals.css','/customer','/api/customer/config']:
        r=client.get(path)
        assert r.status_code==200 and r.headers['cache-control']=='no-store'
    assert client.get('/menu-images/unknown.png').status_code==404
    assert client.get('/menu-images/shop-logo.png').status_code==404


def test_staff_customer_and_receipt_share_the_updated_local_logo():
    root=Path(__file__).resolve().parents[1]
    for name in ['static/index.html','static/customer.html','static/app.js']:
        assert '/icons/shop-logo.png' in (root/name).read_text(encoding='utf-8')
    assert (root/'static/icons/shop-logo.png').read_bytes().startswith(b'\x89PNG')
