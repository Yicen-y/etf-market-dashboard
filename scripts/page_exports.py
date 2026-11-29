"""Local, isolated report rendering. Never reload business pages or market data."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

PAGES = {name+'.html' for name in ('overview','index','anchor','fund-flow','industry-rotation','industry-strength','dividend','dividend-research','nasdaq-premium','bond-value','data-center','job-detail','settings')}
MAX_INPUT_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 64_000_000
CACHE_ROOT = Path(tempfile.gettempdir()) / 'etf-dashboard-exports'
TTL_SECONDS = 30 * 60
_lock = threading.Lock()
_jobs = {}
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='report-export')
_janitor_started = False


def start_cleanup_worker():
    """Keep expiry effective even after the final download, without per-job threads."""
    global _janitor_started
    with _lock:
        if _janitor_started:
            return
        _janitor_started = True
    def sweep():
        while True:
            time.sleep(60)
            try:
                cleanup()
            except OSError:
                # A simultaneous file download/delete can race the filesystem scan.
                import logging
                logging.getLogger(__name__).warning('导出临时文件清理失败，将在下次重试', exc_info=True)
    threading.Thread(target=sweep, name='report-export-cleanup', daemon=True).start()


def local_only(request: Request):
    if request.client is None or request.client.host not in {'127.0.0.1','::1','testclient'} or request.url.hostname not in {'127.0.0.1','localhost','::1','testserver'}:
        raise HTTPException(403, '导出接口仅允许本机访问')


router = APIRouter(prefix='/api/exports', tags=['exports'], dependencies=[Depends(local_only)])


def validate_document(value):
    if not value.strip(): raise ValueError('报告内容为空')
    if len(value.encode('utf-8')) > MAX_INPUT_BYTES: raise ValueError('报告内容过大，请减少明细后重试')
    return value


class ExportRequest(BaseModel):
    page_id: str
    title: str = Field(min_length=1, max_length=160)
    format: Literal['png','pdf']
    html: str = Field(max_length=MAX_INPUT_BYTES)

    @field_validator('page_id')
    @classmethod
    def registered_page(cls, value):
        if value not in PAGES: raise ValueError('不支持的报告页面')
        return value

    @field_validator('html')
    @classmethod
    def document_size(cls, value): return validate_document(value)


class ReportSanitizer(HTMLParser):
    # Keep static HTML/SVG only. CSP and offline browser routing independently
    # prevent CSS URLs or data-image contents from loading external resources.
    allowed = set('main section article header footer div span p h1 h2 h3 h4 h5 h6 strong b em i small sub sup br hr ul ol li dl dt dd table thead tbody tfoot tr th td caption colgroup col blockquote pre code time figure figcaption img svg g path line polyline polygon rect circle ellipse text tspan defs clippath lineargradient radialgradient stop use symbol title desc marker mask pattern style a'.split())
    blocked = set('script iframe object embed foreignobject input textarea select button video audio canvas template noscript'.split())
    void = {'br','hr','img','col'}
    cases = {'viewbox':'viewBox','preserveaspectratio':'preserveAspectRatio','clippath':'clipPath','lineargradient':'linearGradient','radialgradient':'radialGradient','gradientunits':'gradientUnits','gradienttransform':'gradientTransform','patternunits':'patternUnits','patterntransform':'patternTransform','markerwidth':'markerWidth','markerheight':'markerHeight','refx':'refX','refy':'refY','textlength':'textLength','lengthadjust':'lengthAdjust'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output=[]; self.suppressed=[]; self.in_style=False

    def handle_starttag(self, tag, attrs):
        if self.suppressed:
            if tag in self.blocked: self.suppressed.append(tag)
            return
        if tag in self.blocked:
            if tag not in {'input','embed'}: self.suppressed.append(tag)
            return
        if tag not in self.allowed: return
        if tag == 'style': self.in_style=True
        result=[]
        for name,value in attrs:
            if value is None or name.startswith('on') or name in {'srcset','formaction','action','target','download','contenteditable','autofocus'}: continue
            if name in {'src','href','xlink:href'}:
                if name == 'src':
                    if tag != 'img' or not re.match(r'^data:image/(?:png|jpeg|gif|webp|svg\+xml)[;,]',value,re.I): continue
                elif not value.startswith('#'): continue
            result.append(f'{self.cases.get(name,name)}="{escape(value,quote=True)}"')
        self.output.append('<'+self.cases.get(tag,tag)+(' '+' '.join(result) if result else '')+'>')

    def handle_endtag(self,tag):
        if self.suppressed:
            if tag == self.suppressed[-1]: self.suppressed.pop()
            return
        if tag == 'style': self.in_style=False
        if tag in self.allowed and tag not in self.void: self.output.append('</'+self.cases.get(tag,tag)+'>')

    def handle_data(self,data):
        if not self.suppressed: self.output.append(data if self.in_style else escape(data,quote=False))


def sanitize_html(value):
    parser=ReportSanitizer();parser.feed(value);parser.close()
    return ''.join(parser.output)


def safe_filename(title):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title).strip(' ._')[:100] or '报告'


REPORT_CSS = '''
*{box-sizing:border-box}html,body{margin:0;padding:0;background:white;color:#0f172a}
body{width:1200px!important;max-width:1200px!important;font-family:"Microsoft YaHei","Noto Sans CJK SC",sans-serif;font-size:14px;line-height:1.5}
body>main{width:1200px!important;padding:24px!important;margin:0!important;max-width:none!important}
img,svg{max-width:100%}section,figure,svg,tr,h1,h2,h3{break-inside:avoid}h1,h2,h3{break-after:avoid}
thead{display:table-header-group}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
@media print{
html,body{width:auto!important;max-width:none!important}
body>main{width:auto!important;max-width:none!important;padding:0!important}
section,article,header{break-inside:auto!important;page-break-inside:auto!important}
img,svg,figure,tr,.report-chart,.export-chart,[data-report-chart],[data-report-chart-panel]{break-inside:avoid!important;page-break-inside:avoid!important}
img{max-height:150mm!important;width:auto!important;object-fit:contain}
body>main>header{break-inside:avoid!important;page-break-inside:avoid!important}
h1,h2,h3{break-inside:avoid!important;break-after:avoid!important;page-break-after:avoid!important}
a{text-decoration:none}
}
'''


def report_document(html):
    csp="default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:; script-src 'none'; frame-src 'none'; connect-src 'none'; base-uri 'none'; form-action 'none'"
    return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="'+csp+'"><style>'+REPORT_CSS+'</style></head><body>'+html+'</body></html>'


def launch_browser(playwright):
    try:
        return playwright.chromium.launch(channel='chrome',headless=True)
    except Exception:
        try:
            return playwright.chromium.launch(headless=True)
        except Exception as error:
            raise RuntimeError('导出浏览器不可用：请安装 Chrome，或运行 python -m playwright install chromium 后重试。') from error


def render_report(html, output, format):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise RuntimeError('缺少导出组件：请安装 requirements.txt 中的 playwright 后重试。') from error
    with sync_playwright() as playwright:
        browser=launch_browser(playwright)
        try:
            context=browser.new_context(viewport={'width':1200,'height':900},device_scale_factor=2,java_script_enabled=False,service_workers='block',offline=True)
            context.route('**/*',lambda route: route.abort())
            page=context.new_page();page.set_default_timeout(30000)
            page.set_content(report_document(html),wait_until='load')
            # JS is disabled for report scripts; evaluate is only our trusted measurement.
            page.evaluate('document.fonts.ready')
            if format=='png':
                size=page.evaluate('({width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight})')
                if size['width']*size['height']*4 > MAX_PIXELS:
                    raise ValueError('报告图片过长，请改用 PDF 保存；内容不会被截断。')
                page.screenshot(path=str(output),full_page=True,animations='disabled',timeout=30000)
            else:
                page.pdf(path=str(output),format='A4',landscape=True,print_background=True,margin={key:'10mm' for key in ('top','bottom','left','right')})
        finally:
            browser.close()


def _remove_export_folder(folder):
    folder=Path(folder)
    root=CACHE_ROOT.resolve()
    resolved=folder.resolve()
    if resolved == root or root not in resolved.parents or folder.is_symlink(): return
    shutil.rmtree(folder,ignore_errors=True)


def cleanup():
    now=time.time()
    with _lock:
        for job_id,job in list(_jobs.items()):
            if job['state'] != 'RUNNING' and now-job.get('finished',job['created']) > TTL_SECONDS:
                _remove_export_folder(job['folder']);del _jobs[job_id]
    # Also remove expired files left by a prior server process.
    if CACHE_ROOT.exists():
        with _lock: active={str(job['folder']) for job in _jobs.values()}
        for folder in CACHE_ROOT.iterdir():
            if folder.is_dir() and str(folder) not in active and now-folder.stat().st_mtime > TTL_SECONDS:
                _remove_export_folder(folder)


def _run(job_id, html, format):
    with _lock:
        job=_jobs.get(job_id)
        if not job: return
        job.update(state='RUNNING',stage='生成图片' if format=='png' else '生成 PDF')
        output=job['folder']/job['filename']
    try:
        render_report(html,output,format)
        if not output.is_file() or output.stat().st_size==0: raise RuntimeError('未生成有效文件，请重试。')
        with _lock: job.update(state='SUCCEEDED',stage='导出完成',finished=time.time())
    except Exception as error:
        output.unlink(missing_ok=True)
        with _lock: job.update(state='FAILED',stage='导出失败',error=str(error)[:500],finished=time.time())
    finally:
        cleanup()


def status(job_id):
    cleanup()
    with _lock:
        job=_jobs.get(job_id)
        if not job: raise HTTPException(404,'导出任务不存在或已过期，请重新导出。')
        return {key:job[key] for key in ('id','state','stage','filename','error') if key in job}


@router.post('')
def submit(body: ExportRequest):
    start_cleanup_worker()
    cleanup()
    html=sanitize_html(body.html)
    if not html.strip(): raise HTTPException(422,'没有可导出的报告内容')
    job_id=uuid4().hex
    folder=CACHE_ROOT/job_id;folder.mkdir(parents=True,exist_ok=False)
    timestamp=datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d-%H%M%S')
    filename=f'{safe_filename(body.title)}_{timestamp}.{body.format}'
    with _lock:
        _jobs[job_id]=dict(id=job_id,state='QUEUED',stage='等待生成',filename=filename,folder=folder,created=time.time())
    _executor.submit(_run,job_id,html,body.format)
    return {'id':job_id,'state':'QUEUED'}


@router.get('/{job_id}')
def get_status(job_id: str): return status(job_id)


@router.get('/{job_id}/download')
def download(job_id: str):
    info=status(job_id)
    if info['state'] != 'SUCCEEDED': raise HTTPException(409,'文件尚未生成，请等待完成后下载。')
    with _lock: path=_jobs[job_id]['folder']/_jobs[job_id]['filename']
    return FileResponse(path,media_type='application/pdf' if path.suffix=='.pdf' else 'image/png',filename=info['filename'],headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})


def check_runtime():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser=launch_browser(playwright)
        try: return {'state':'READY','browser':browser.version}
        finally: browser.close()


if __name__ == '__main__':
    import argparse
    import json
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    if args.check:
        try: print(json.dumps(check_runtime(),ensure_ascii=False))
        except Exception as error: parser.exit(1,str(error)+'\n')
