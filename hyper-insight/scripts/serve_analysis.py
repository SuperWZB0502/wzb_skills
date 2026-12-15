"""Serve trusted Skill reports to the current Linux account."""
import argparse
import html as markup
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from typing import Any

from analysis_report import decode_report, digest, embed, payload
from assemble_report import OFFLINE_POLICY


def local_owner(transport):
    peer = transport.get_extra_info('peername')
    local = transport.get_extra_info('sockname')
    if not peer or not local or peer[0] != '127.0.0.1' or local[0] != '127.0.0.1':
        return False
    try:
        with open('/proc/net/tcp') as sockets:
            for line in sockets:
                fields = line.split()
                if fields[1:4] == [f'0100007F:{peer[1]:04X}', f'0100007F:{local[1]:04X}', '01']:
                    return int(fields[7]) == os.getuid()
    except (OSError, ValueError, IndexError):
        return False
    return False


def application(paths, directory, port, wake=None, cli=None, source=None, skills=None):
    from aiohttp import web
    from analysis_queue import Questions, event_index

    reports: dict[str, str] = {}
    links = []
    address = f'127.0.0.1:{port}'
    origin = f'http://{address}'
    queue = Questions(directory, reports, wake, cli=cli)
    gateway = cli if hasattr(cli, 'configure') else None
    if getattr(cli, 'codex', False):
        cli.evidence = {}
    from render_parallel import chat_bundle
    chat = chat_bundle()
    settings = Path(__file__).with_name('model_settings.js').read_text(encoding='utf-8') if gateway else ''
    for path in paths:
        html = path.read_text(encoding='utf-8')
        key = digest(payload(html, 'pp-schedule-data'))
        info = json.loads(payload(html, 'pp-analysis-data'))
        if key in reports or info.get('report', key) != key or info.get('history') or 'name="pp-live"' in html:
            raise ValueError('请选择不重复、版本一致、未嵌入历史的可信报告')
        if html.count('const liveReport = ') != 1 or html.count('\ninitializeChat();') != 1:
            raise ValueError('当前 HTML 不支持在线模型设置，请重新渲染时间轴报告')
        start = html.index('const liveReport = ')
        end = html.index('\ninitializeChat();', start)
        reports[key] = (html[:start] + chat + html[end:]).replace(OFFLINE_POLICY, '', 1)
        if getattr(cli, 'codex', False):
            from analysis_evidence import Evidence
            report = decode_report(payload(html, 'pp-schedule-data'))
            queue.index[key] = event_index(html, report)
            cli.evidence[key] = Evidence(html, report, queue.index[key], source, skills or {})
            del report
        else:
            queue.index[key] = event_index(html)
        links.append(f'<li><a href="/report/{key}">{markup.escape(path.name)}</a></li>')

    @web.middleware
    async def restrict(request, handler):
        if request.host != address or request.headers.get('Origin', origin) != origin or not local_owner(request.transport):
            raise web.HTTPForbidden()
        site = request.headers.get('Sec-Fetch-Site', 'none')
        if site not in ('none', 'same-origin') or (request.path.startswith('/api/') and site != 'same-origin'):
            raise web.HTTPForbidden()
        if request.method == 'POST' and (request.headers.get('Origin') != origin or request.content_type != 'application/json'):
            raise web.HTTPForbidden()
        if request.match_info.get('report') is not None and request.match_info['report'] not in reports:
            raise web.HTTPNotFound()
        try:
            response = await handler(request)
        except (ValueError, KeyError, AttributeError, TypeError, OverflowError):
            raise web.HTTPBadRequest() from None
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = (
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        return response

    async def home(request):
        if len(reports) == 1:
            raise web.HTTPFound('/report/' + next(iter(reports)))
        return web.Response(text='<meta charset="utf-8"><title>HyperInsight</title><h2>HyperInsight</h2><ul>' +
                                 ''.join(links) + '</ul>', content_type='text/html')

    async def report_page(request):
        key = request.match_info['report']
        html = reports[key].replace('</head>', f'<meta name="pp-live" content="{key}"></head>', 1)
        if gateway:
            html = html.replace('\ninitializeChat();', '\n' + settings + '\ninitializeChat();', 1)
        return web.Response(text=html, content_type='text/html')

    async def state(request):
        key = request.match_info['report']
        result = dict(agent=queue.state, revision=queue.revision[key])
        if cli:
            result['backend'] = cli.name
            result['skills'] = sorted(skills or {})
        if gateway:
            result['settings'] = gateway.public()
        if request.query.get('revision') != queue.revision[key]:
            result['turns'] = queue.history(key)
        return web.json_response(result)

    async def ask(request):
        body = await request.json()
        if gateway and request.headers.get('X-Model-Version') != gateway.version:
            raise web.HTTPConflict()
        if not isinstance(body, dict) or set(body) != {'text','parent'}:
            raise web.HTTPBadRequest()
        return web.json_response(queue.submit(request.match_info['report'], body['text'], body['parent']), status=202)

    async def configure(request):
        from analysis_gateway import SettingsError
        assert gateway is not None
        try:
            return web.json_response(await gateway.configure(await request.json(), queue))
        except SettingsError as error:
            return web.json_response({'error':str(error)}, status=400)
        except OSError:
            return web.json_response({'error':'无法访问私有配置目录，请检查服务账号权限。'}, status=500)

    async def cancel(request):
        queue.cancel(request.match_info['report'], (await request.json())['id'])
        return web.json_response({'cancelled':True})

    async def archive(request):
        key = request.match_info['report']
        if request.query.get('revision') != queue.revision[key]:
            raise web.HTTPConflict(text='历史已更新，请刷新后重新导出')
        info = json.loads(payload(reports[key], 'pp-analysis-data'))
        info.update(report=key, history=[row for row in queue.history(key) if row['status'] == 'done'])
        offline = embed(reports[key], info).replace('<head>', '<head>' + OFFLINE_POLICY, 1)
        return web.Response(text=offline, content_type='text/html',
                            headers={'Content-Disposition':'attachment; filename="analysis.html"'})

    app = web.Application(middlewares=[restrict], client_max_size=131072)
    if gateway:
        app.router.add_post('/api/{report}/settings', configure)
    app.cleanup_ctx.append(queue.listen)
    app.add_routes([web.get('/',home),web.get('/report/{report}',report_page),
                    web.get('/api/{report}/state',state),web.get('/api/{report}/archive',archive),
                    web.post('/api/{report}/ask',ask),web.post('/api/{report}/cancel',cancel)])
    return app


def start_background(arguments):
    process = subprocess.Popen([sys.executable, '-Bu', str(Path(__file__).resolve()), *arguments],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               start_new_session=True, text=True)
    assert process.stdout is not None
    with process.stdout as stream:
        ready = select.select([stream], [], [], 180)[0]
        message = stream.readline() if ready else ''
    if not message.startswith('HyperInsight '):
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise ValueError('服务未就绪，请检查报告、端口及私有目录，去掉 --background 查看详情')
    print(message.strip(), f'PID={process.pid}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reports', type=Path, nargs='*')
    parser.add_argument('--state-dir', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--agent', action='store_true')
    mode.add_argument('--agent-cli', metavar='web|auto|codex|PATH', help='网页认证、已授权的本机 CLI 或指定适配器')
    mode.add_argument('--wake-socket', type=Path)
    parser.add_argument('--source-root', type=Path, help='显式授权检索的训练源码目录')
    parser.add_argument('--analysis-skill', action='append', default=[], metavar='NAME=SKILL.md')
    parser.add_argument('--background', action='store_true', help='独立运行服务，就绪后输出地址与 PID')
    parser.add_argument('--port', type=int, default=8771)
    args = parser.parse_args()
    if not sys.platform.startswith('linux') or not 1 <= args.port <= 65535:
        parser.error('在线服务要求 Linux 和有效本地端口')
    if (args.source_root or args.analysis_skill) and args.agent_cli not in ('auto','codex','web'):
        parser.error('源码和 Skill 授权仅适用于 Codex Agent')
    skills = {}
    for entry in args.analysis_skill:
        name, _, filename = entry.partition('=')
        path = Path(filename)
        if not name.replace('-', '_').isidentifier() or name in skills or path.name != 'SKILL.md' or not path.is_file() or path.is_symlink():
            parser.error('请为每个 Skill 指定唯一名称和有效的 SKILL.md')
        skills[name] = path.resolve()
    if args.source_root:
        args.source_root = args.source_root.resolve()
        if not args.source_root.is_dir() or args.source_root in (Path('/'), Path.home()):
            parser.error('请指定单独的训练源码目录')
    os.umask(0o077)
    if args.agent:
        if args.background:
            parser.error('交互接收端不能在后台运行')
        from analysis_queue import attend
        attend(args.state_dir)
        return
    if not args.reports:
        parser.error('请指定本技能生成的可信 HTML')
    if args.agent_cli in ('auto','codex','web'):
        from agent_setup import preflight
        errors = preflight(args.agent_cli == 'web')
        if errors:
            parser.error('；'.join(errors))
    try:
        from aiohttp import web
    except ImportError:
        parser.error('在线服务需要 aiohttp，离线报告不依赖此包')
    from analysis_cli import AgentCLI
    cli: Any
    try:
        if args.agent_cli == 'web':
            try:
                from analysis_gateway import WebGateway
            except ImportError:
                parser.error('网页认证需要 aiohttp 和 cryptography')
            cli = WebGateway(args.state_dir)
        else:
            cli = AgentCLI(args.agent_cli) if args.agent_cli is not None else None
        if args.background:
            start_background([arg for arg in sys.argv[1:] if arg != '--background'])
            return
        app = application(args.reports, args.state_dir, args.port, args.wake_socket, cli, args.source_root, skills)
    except ValueError as error:
        parser.error(str(error))
    def started(message):
        print(f'HyperInsight http://127.0.0.1:{args.port}/', flush=True)
    web.run_app(app, host='127.0.0.1', port=args.port, access_log=None, handler_cancellation=False, print=started)


if __name__ == '__main__':
    main()
