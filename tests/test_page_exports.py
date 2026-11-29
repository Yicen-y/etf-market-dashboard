import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts import page_exports as exports


def test_sanitizer_removes_active_content_and_remote_references():
    result = exports.sanitize_html('<section onclick="fetch(1)"><script>alert(1)</script><iframe src="file:///etc/passwd"></iframe><img src="https://example.com/x"><img src="data:image/png;base64,AA=="><svg viewBox="0 0 100 20"><text>中文</text></svg></section>')
    assert "script" not in result and "iframe" not in result and "onclick" not in result
    assert "https:" not in result and "file:" not in result
    assert 'viewBox="0 0 100 20"' in result and "中文" in result
    assert "data:image/png" in result
    assert '观察日 2026-11-28' in exports.sanitize_html('<form><label><span>观察日 2026-11-28</span></label></form>')
    assert 'a>b' in exports.sanitize_html('<style>a>b{color:blue}</style>')


def test_export_routes_download_and_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(exports, "CACHE_ROOT", tmp_path)
    def render(html, output, format):
        assert "<script" not in html
        output.write_bytes(b"%PDF-test" if format == "pdf" else b"PNG-test")
    monkeypatch.setattr(exports, "render_report", render)
    app = FastAPI(); app.include_router(exports.router)
    client = TestClient(app)
    response = client.post('/api/exports', json=dict(page_id='overview.html',title='总览/测试',format='pdf',html='<h1>中文</h1><script>x</script>'))
    assert response.status_code == 200
    job_id = response.json()['id']
    for _ in range(100):
        status = client.get('/api/exports/'+job_id).json()
        if status['state'] in ('SUCCEEDED','FAILED'): break
        time.sleep(.01)
    assert status['state'] == 'SUCCEEDED'
    assert '/' not in status['filename']
    download = client.get('/api/exports/'+job_id+'/download')
    assert download.content == b'%PDF-test'
    assert download.headers['content-type'] == 'application/pdf'
    assert client.post('/api/exports',json=dict(page_id='../../server.py',title='x',format='pdf',html='x')).status_code == 422
    assert client.get('/api/exports/not-an-id').status_code == 404
    def fail(*args): raise RuntimeError('浏览器不可用')
    monkeypatch.setattr(exports,'render_report',fail)
    failed_id = client.post('/api/exports',json=dict(page_id='index.html',title='失败',format='png',html='<h1>x</h1>')).json()['id']
    for _ in range(100):
        status=client.get('/api/exports/'+failed_id).json()
        if status['state']=='FAILED': break
        time.sleep(.01)
    assert status['state']=='FAILED' and '浏览器不可用' in status['error']
    assert client.get('/api/exports/'+failed_id+'/download').status_code == 409


def test_only_local_clients_and_expiry(tmp_path, monkeypatch):
    app=FastAPI();app.include_router(exports.router)
    client=TestClient(app,client=('203.0.113.2',123))
    assert client.get('/api/exports/unknown').status_code==403
    monkeypatch.setattr(exports,'CACHE_ROOT',tmp_path)
    folder=tmp_path/'expired';folder.mkdir();(folder/'report.png').write_bytes(b'old')
    with exports._lock:
        exports._jobs['expired']={'id':'expired','state':'SUCCEEDED','created':time.time()-1900,'folder':folder}
    exports.cleanup()
    assert not folder.exists() and 'expired' not in exports._jobs
    outside=tmp_path.parent/'outside-export-safety';outside.mkdir(exist_ok=True)
    marker=outside/'keep.txt';marker.write_text('keep')
    exports._remove_export_folder(outside)
    assert marker.exists()
    marker.unlink();outside.rmdir()


def test_invalid_document_and_filename():
    assert exports.safe_filename('../总览:测试?') == '总览_测试'
    with pytest.raises(ValueError): exports.validate_document(' ')
    with pytest.raises(ValueError): exports.validate_document('中'*(exports.MAX_INPUT_BYTES//3+1))


def test_retention_starts_when_file_finishes(tmp_path, monkeypatch):
    monkeypatch.setattr(exports,'CACHE_ROOT',tmp_path)
    folder=tmp_path/'recent-finish';folder.mkdir()
    with exports._lock:
        exports._jobs['recent-finish']={'state':'SUCCEEDED','created':time.time()-4000,'finished':time.time(),'folder':folder}
    exports.cleanup()
    assert folder.exists()
    with exports._lock: exports._jobs['recent-finish']['finished']=time.time()-1900
    exports.cleanup()
    assert not folder.exists()
