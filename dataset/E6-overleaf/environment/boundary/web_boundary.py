"""Trusted UI/API boundary. No eval, CDP, shell, arbitrary fetch or filesystem API."""
import asyncio
import base64
import ipaddress
import os
import re
import socket
from urllib.parse import unquote, urlsplit
from aiohttp import web, ClientSession, ClientTimeout, DummyCookieJar, WSMsgType
from multidict import CIMultiDict
from playwright.async_api import async_playwright

TASK = os.environ['BOUNDARY_TASK']
LIMIT = 32 * 1024 * 1024
HOP = {'connection','keep-alive','proxy-authenticate','proxy-authorization','te','trailer','transfer-encoding','upgrade','host','content-length','accept-encoding','forwarded','x-forwarded-for','x-forwarded-host','x-forwarded-proto'}
SOURCE = re.compile(r'(?:^|/)(?:\.git|node_modules|vendor|__debug__)(?:/|$)|\.(?:map|vue|tsx?|coffee)(?:/|$)', re.I)
STATIC = re.compile(r'^/(?:assets|dist|static|js|css|core|3rdparty)(?:/|$)|\.(?:m?js|css|map|vue|tsx?|coffee)(?:/|$)', re.I)

def path_of(raw, *, allow_literal_percent=False):
    path = urlsplit(raw).path
    for _ in range(5):
        if re.search(r'%(?:2f|5c)', path, re.I):
            raise ValueError('encoded path separator')
        decoded = unquote(path, errors='strict')
        if decoded == path: break
        path = decoded
    # WebDAV filenames can contain a literal percent (sent as %25). A percent
    # followed by hex digits remains ambiguous after canonicalization and is
    # still rejected, as are encoded traversal and control characters.
    if (('%' in path and (not allow_literal_percent or re.search(r'%[0-9a-fA-F]{2}', path)))
            or '\\' in path or any(x in ('.','..') for x in path.split('/'))
            or any(ord(c)<32 for c in path)):
        raise ValueError('ambiguous path')
    return path

def api_path(raw):
    return path_of(raw)

def user_data(path):
    # User-authored files are observations, not the reference implementation.
    return bool(re.match(r'^/project/[a-f0-9]+/(?:file|output|download)(?:/|$)', path))

def allowed_api(method, raw):
    try: path = api_path(raw)
    except ValueError: return False
    if SOURCE.search(path) and not user_data(path): return False
    return path.startswith(('/project/', '/socket.io/', '/tag/', '/tags/', '/user/')) or path in ('/tag', '/tags') or (path == '/login' and method == 'POST')

def browser_url(raw, navigation=False):
    try:
        u = urlsplit(raw)
        if u.scheme not in ('http','ws') or u.hostname != 'reference' or u.port not in (None,80) or u.username or u.password: return False
        p = api_path(raw)
        return not SOURCE.search(p) and not (navigation and (STATIC.search(p) or user_data(p) or '/-/raw/' in p))
    except ValueError: return False

async def proxy(request):
    if not allowed_api(request.method, request.raw_path):
        return web.json_response({'error':'Business API only. Use /__browser for UI.'}, status=403)
    target = 'http://original' + request.raw_path
    headers = CIMultiDict((k,v) for k,v in request.headers.items() if k.lower() not in HOP)
    headers['Host'] = 'reference'
    headers['X-Forwarded-Proto'] = 'http'
    if request.headers.get('Upgrade','').lower() == 'websocket':
        if TASK != 'overleaf' or not request.path.startswith('/socket.io/'):
            return web.Response(status=403)
        # Exact upstream only; neither CONNECT nor client-selected destinations exist.
        async with request.app['client'].ws_connect(target, headers=headers, max_msg_size=LIMIT) as upstream:
            downstream = web.WebSocketResponse(max_msg_size=LIMIT)
            await downstream.prepare(request)
            async def copy(src, dst):
                async for msg in src:
                    if msg.type == WSMsgType.TEXT: await dst.send_str(msg.data)
                    elif msg.type == WSMsgType.BINARY: await dst.send_bytes(msg.data)
                    else: break
                await dst.close()
            await asyncio.gather(copy(upstream,downstream),copy(downstream,upstream))
            return downstream
    async with request.app['client'].request(request.method, target, data=await request.read(), headers=headers, allow_redirects=False) as response:
        # HTML and implementation assets never cross into the Agent container.
        content_type = response.headers.get('Content-Type','').lower().split(';')[0]
        if content_type in ('text/html','application/xhtml+xml','text/javascript','application/javascript','text/css') and not user_data(api_path(request.raw_path)):
            return web.json_response({'error':'Use remote UI for this response.'}, status=403)
        chunks = []; size = 0
        async for chunk in response.content.iter_chunked(65536):
            size += len(chunk)
            if size>LIMIT: return web.Response(status=413)
            chunks.append(chunk)
        body = b''.join(chunks)
        out = CIMultiDict((k,v) for k,v in response.headers.items() if k.lower() not in HOP | {'content-encoding','sourcemap','x-sourcemap'})
        return web.Response(status=response.status, headers=out, body=body)

async def route_browser(route):
    if browser_url(route.request.url, route.request.is_navigation_request()):
        await route.continue_()
    else: await route.abort('blockedbyclient')

async def route_ws(route):
    if browser_url(route.url): route.connect_to_server()
    else: await route.close()

async def new_context(app):
    context = await app['browser'].new_context(locale='en-US', timezone_id='UTC', viewport={'width':1280,'height':900}, accept_downloads=False, service_workers='block')
    try:
        await context.route('**/*', route_browser)
        await context.route_web_socket('**/*', route_ws)
        page = await context.new_page()
        page.set_default_timeout(10000)
        return context, page
    except Exception:
        await context.close()
        raise

async def recover_browser(app, failed_browser):
    # Chromium may exit while the HTTP gateway remains healthy. Only one
    # request relaunches it; sessions tied to the old process are invalid.
    async with app['browser_restart_lock']:
        if app['browser'] is not failed_browser: return
        app['sessions'].clear()
        try: await asyncio.wait_for(failed_browser.close(), timeout=5)
        except Exception: pass
        app['browser'] = await app['playwright'].chromium.launch(args=app['browser_args'])

async def browser(request):
    data = await request.json()
    if not isinstance(data,dict): raise ValueError('object required')
    action = data.get('action')
    sessions = request.app['sessions']
    if action == 'new':
        if len(sessions)>=8: return web.json_response({'error':'Close an existing session first.'},status=429)
        failed_browser = request.app['browser']
        try: context, page = await new_context(request.app)
        except Exception:
            await recover_browser(request.app, failed_browser)
            context, page = await new_context(request.app)
        sid = os.urandom(16).hex()
        sessions[sid] = (context,page,asyncio.Lock())
        return web.json_response({'session':sid})
    context,page,lock = sessions[data['session']]
    async with lock:
        if action == 'close':
            await context.close(); del sessions[data['session']]
            return web.json_response({'closed':True})
        if action == 'goto':
            url = data['url']
            if not browser_url(url,True): raise ValueError('only application pages on http://reference')
            await page.goto(url,wait_until='domcontentloaded',timeout=30000)
        elif action in ('click','fill','select','upload'):
            # Locators are selectors, never JavaScript or expressions.
            if 'role' in data:
                loc = page.get_by_role(data['role'],name=data.get('name'),exact=True)
            elif 'label' in data: loc = page.get_by_label(data['label'],exact=True)
            elif 'text' in data: loc = page.get_by_text(data['text'],exact=True)
            else: loc = page.locator(data['selector'])
            loc = loc.nth(int(data.get('index',0)))
            if action == 'click': await loc.click()
            elif action == 'fill': await loc.fill(data['value'])
            elif action == 'select': await loc.select_option(data['value'])
            else:
                name = data['filename']
                if '/' in name or '\\' in name or name in ('.','..'): raise ValueError('basename required')
                buf = base64.b64decode(data['base64'],validate=True)
                if len(buf)>8*1024*1024: raise ValueError('upload too large')
                await loc.set_input_files({'name':name,'mimeType':data.get('mime','application/octet-stream'),'buffer':buf})
        elif action == 'mouse':
            x,y = float(data['x']),float(data['y'])
            if not (0<=x<1280 and 0<=y<900): raise ValueError('viewport coordinates required')
            await page.mouse.click(x,y)
        elif action == 'type':
            value = data['value']
            if not isinstance(value,str) or len(value)>65536: raise ValueError('text too large')
            await page.keyboard.insert_text(value)
        elif action == 'press':
            key = data['key']
            if key not in ('Enter','Tab','Escape','Backspace','Delete','ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Home','End','Control+a'): raise ValueError('unsupported key')
            await page.keyboard.press(key)
        elif action == 'scroll':
            delta = int(data['y'])
            if abs(delta)>3000: raise ValueError('scroll out of range')
            await page.mouse.wheel(0,delta)
        elif action == 'wait': await page.wait_for_timeout(min(max(int(data.get('ms',500)),0),2000))
        elif action == 'auth':
            # Fixed auth metadata only, not arbitrary DOM attributes, HTML or JS values.
            tokens = {}
            for key,selector,attr in [('csrf','meta[name="csrf-token"]','content'),('ol_csrf','meta[name="ol-csrfToken"]','content'),('form_csrf','input[name="_csrf"]','value'),('requesttoken','head[data-requesttoken]','data-requesttoken')]:
                loc = page.locator(selector)
                if await loc.count(): tokens[key] = (await loc.first.get_attribute(attr) or '')[:4096]
            return web.json_response({'cookies':await context.cookies('http://reference'), 'tokens':tokens})
        elif action not in ('snapshot','screenshot'): raise ValueError('unsupported action')
        if action == 'screenshot': return web.Response(body=await page.screenshot(),content_type='image/png')
        # Visible rendered text only: no page source, script contents, response bodies or evaluate API.
        return web.json_response({'url':page.url,'title':await page.title(),'text':(await page.locator('body').inner_text())[:24000]})

@web.middleware
async def errors(request, handler):
    try: return await handler(request)
    except (KeyError, ValueError, TypeError): return web.json_response({'error':'invalid request'},status=400)
    except web.HTTPException: raise
    except Exception:
        # Never return upstream stack traces or local paths.
        return web.json_response({'error':'operation failed or timed out'},status=502)

async def lifecycle(app):
    app['client'] = ClientSession(timeout=ClientTimeout(total=180), trust_env=False, cookie_jar=DummyCookieJar())
    async with async_playwright() as p:
        original = socket.gethostbyname('original')
        ipaddress.ip_address(original)
        app['playwright'] = p
        app['browser_args'] = [f'--host-resolver-rules=MAP reference {original}', '--disable-dev-shm-usage','--disable-background-networking','--dns-prefetch-disable']
        app['browser_restart_lock'] = asyncio.Lock()
        app['browser'] = await p.chromium.launch(args=app['browser_args'])
        app['sessions'] = {}
        yield
        await app['browser'].close()
    await app['client'].close()

def app():
    result = web.Application(client_max_size=LIMIT, middlewares=[errors])
    result.cleanup_ctx.append(lifecycle)
    result.router.add_get('/__boundary_health', lambda r: web.json_response({'ready':True,'mode':'remote-ui-controlled-api'}))
    result.router.add_post('/__browser', browser)
    result.router.add_route('*','/{path:.*}',proxy)
    return result
if __name__=='__main__': web.run_app(app(),host='0.0.0.0',port=80,print=None)
