"""Install official Typecho into a disposable local site; exercise real admin/HTTP.

No existing config.inc.php is copied. The HTTP server only binds to 127.0.0.1.
"""
from __future__ import annotations

import argparse
import concurrent.futures
from contextlib import closing
import datetime
import html
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--php", required=True, type=Path)
    parser.add_argument("--php-ini", type=Path)
    parser.add_argument("--typecho", required=True, type=Path)
    parser.add_argument("--adapter", default="Pdo_SQLite", choices=["SQLite", "Pdo_SQLite"])
    args = parser.parse_args()
    source = args.typecho.resolve()
    php = [str(args.php.resolve())]
    if args.php_ini:
        php += ["-c", str(args.php_ini.resolve())]
    php += ["-d", "display_errors=0", "-d", "log_errors=1"]
    if not (source / "install.php").is_file():
        raise RuntimeError("Use official Typecho 1.3 source")
    work_parent = ROOT / ".tools"
    work_parent.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="integration-", dir=work_parent)).resolve()
    site = work / "blog"
    site.mkdir()
    for name in ["var", "admin", "install"]:
        shutil.copytree(source / name, site / name)
    for name in ["index.php", "install.php"]:
        shutil.copyfile(source / name, site / name)
    shutil.copytree(source / "usr" / "themes", site / "usr" / "themes")
    shutil.copytree(ROOT / "PersonalApiV2", site / "usr" / "plugins" / "PersonalApiV2")
    # Coexistence is tested using a copy of the untouched original plugin.
    shutil.copytree(ROOT.parent / "PersonalApi", site / "usr" / "plugins" / "PersonalApi")
    dbfile = site / "usr" / "site.db"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base = f"http://127.0.0.1:{port}/blog"
    password = "LocalIntegrationPassword42"
    env = dict(os.environ)
    env.update({"TYPECHO_SITE_URL": base, "TYPECHO_DB_ADAPTER": args.adapter,
                "TYPECHO_DB_FILE": str(dbfile), "TYPECHO_DB_PREFIX": "test_",
                "TYPECHO_USER_NAME": "admin", "TYPECHO_USER_PASSWORD": password,
                "TYPECHO_USER_MAIL": "admin@example.test", "TYPECHO_LANG": "en_US"})
    install = subprocess.run(php + [str(site / "install.php")], env=env, capture_output=True, timeout=40)
    if install.returncode:
        raise RuntimeError("Installer failed: " + install.stdout.decode(errors="replace") + install.stderr.decode(errors="replace"))
    with closing(sqlite3.connect(dbfile)) as db, db:
        db.execute("UPDATE test_users SET logged = ?, activated = ?", (int(time.time()), int(time.time())))
    log = (work / "http.log").open("wb")
    server = subprocess.Popen(php + ["-S", f"127.0.0.1:{port}", "-t", str(work)], stdout=log, stderr=log,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    checks = 0
    success = False

    def check(condition, name):
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(name)

    def find_link(text, parameter, plugin):
        for target in re.findall(r'href="([^"]+)"', text):
            target = html.unescape(target)
            if f"{parameter}={plugin}&" in target or target.endswith(f"{parameter}={plugin}"):
                return target
        (work / 'last-response.html').write_text(text, encoding='utf-8')
        raise AssertionError(f"Missing {parameter} link for {plugin}; HTML retained")

    def csrf_of(text):
        found = re.search(r'name="csrf" value="([^"]+)"', text)
        check(found is not None, "admin csrf field exists")
        return html.unescape(found[1])

    try:
        with httpx.Client(timeout=15, follow_redirects=False) as client, httpx.Client(timeout=15, follow_redirects=False) as api_client:
            for attempt in range(40):
                try:
                    if client.get(base + "/admin/login.php").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            page = client.get(base + "/admin/login.php")
            action = html.unescape(re.search(r'<form[^>]+action="([^"]+)"', page.text)[1])
            login = client.post(action, data={"name": "admin", "password": password}, headers={"Referer": str(page.url)})
            check(login.status_code in [302, 303], "real administrator login")
            for plugin in ["PersonalApi", "PersonalApiV2"]:
                page = client.get(base + "/admin/plugins.php")
                check(page.status_code == 200, 'authenticated plugins page: ' + str(page.headers))
                activation = client.get(find_link(page.text, "activate", plugin), headers={"Referer": str(page.url)})
                check(activation.status_code in [302, 303], "activate " + plugin)
            legacy_key = '7' * 64
            legacy_settings = client.get(base + '/admin/options-plugin.php?config=PersonalApi')
            legacy_action = next(html.unescape(item) for item in re.findall(r'<form[^>]+action="([^"]+)"', legacy_settings.text)
                                 if 'plugins-edit' in item)
            saved = client.post(legacy_action, data={'apiKey': legacy_key}, headers={'Referer': str(legacy_settings.url)})
            check(saved.status_code in [302, 303], 'configure original plugin independently')
            legacy_api = base + '/index.php/action/personal-api'
            legacy_punch = client.get(legacy_api, params={'group': 'attendance', 'endpoint': 'punch', 'type': 'in', 'timestamp': '1792717200', 'key': legacy_key})
            check(legacy_punch.status_code == 200 and legacy_punch.json()['ok'], 'original plugin still works while new plugin is enabled')
            page = client.get(base + "/admin/options-plugin.php?config=PersonalApiV2")
            check(page.status_code == 200 and "打开 PersonalApiV2 控制面板" in page.text, "plugin settings entry")
            panel = base + "/admin/extending.php?panel=PersonalApiV2/Admin/panel.php"
            page = client.get(panel)
            check(page.status_code == 200 and "用户管理" in page.text, "real Typecho panel")
            token = csrf_of(page.text)
            invalid = client.post(panel, data={"operation": "create", "label": "forbidden", "csrf": "bad"})
            check("安全校验失败" in invalid.text, "CSRF rejected")
            credentials = []
            for label in ["测试 A", "测试 B"]:
                response = client.post(panel, data={"operation": "create", "label": label, "csrf": token})
                key = re.search(r'请复制保存新 Key：</strong><pre>([a-f0-9]{64})</pre>', response.text)
                check(key is not None, "create user via panel")
                with closing(sqlite3.connect(dbfile)) as db, db:
                    uid = db.execute("SELECT id FROM test_personal_api_v2_users WHERE label=?", (label,)).fetchone()[0]
                credentials.append((uid, key[1]))
            (uid_a, key_a), (uid_b, key_b) = credentials
            api_url = base + "/index.php/action/personal-api-v2"

            def api(method, group, kind, key=key_a, **kwargs):
                params = {"group": group, "type": kind}
                params.update(kwargs.pop("params", {}))
                return api_client.request(method, api_url, params=params, headers={"X-API-Key": key}, **kwargs)

            unauth = api_client.get(api_url, params={"group": "node", "type": "list"})
            check(unauth.status_code == 401 and unauth.json()["ok"] is False, "header required over real HTTP")
            check(api("GET", "node", "list", params={"key": key_a}).status_code == 400, "URL key rejected")
            empty = api("GET", "node", "list")
            check(empty.json()["data"] == {}, "empty object through real response")
            check("no-store" in empty.headers["cache-control"], "no cache header")
            check(api("HEAD", "node", "list").content == b"", "HEAD has no body")
            now = int(time.time())
            registration = {"node_id": "test-node", "node_name": "测试电脑", "version": "1.0.0", "collectors": {"system": {"interval": 2}}}
            registration['collectors']['gold'] = {'interval': 30}
            check(api("POST", "node", "register", json=registration).status_code == 200, "node register HTTP")
            collision = dict(registration, node_id="another-node")
            check(api("POST", "node", "register", json=collision).status_code == 409, "name conflict HTTP")
            check(api("POST", "node", "register", key_b, json=collision).status_code == 200, "other user may reuse node name")
            with closing(sqlite3.connect(dbfile)) as db, db:
                db.execute('DELETE FROM test_personal_api_v2_demands WHERE user_id=?', (uid_a,))
            overview = api('GET', 'node', 'list', params={'subscribe': '0'})
            check(overview.status_code == 200 and set(overview.json()['data']) == {'test-node'}, 'read-only overview is scoped to authenticated user')
            overview_node = overview.json()['data']['test-node']
            check(overview_node['capabilities'] == {'system': {'interval': 2}, 'gold': {'interval': 30}}, 'all node capabilities before first report')
            check(overview_node['collectors']['gold']['status'] == 'pending' and overview_node['last_report_at'] is None, 'unreported capabilities stay visible')
            check(api('POST', 'node', 'poll', json={'node_id': 'test-node'}).json()['data']['collectors'] == {}, 'overview does not start collection over HTTP')
            with closing(sqlite3.connect(dbfile)) as db:
                check(db.execute('SELECT count(*) FROM test_personal_api_v2_demands WHERE user_id=?', (uid_a,)).fetchone()[0] == 0, 'overview creates no subscription row')
            api('GET', 'node', 'list', params={'collectors': 'gold', 'client_id': 'overview-keep'})
            api('GET', 'node', 'list', params={'subscribe': '0', 'collectors': '', 'client_id': 'overview-keep'})
            check(set(api('POST', 'node', 'poll', json={'node_id': 'test-node'}).json()['data']['collectors']) == {'gold'}, 'read-only empty filter never cancels an existing subscription')
            api('GET', 'node', 'list', params={'collectors': '', 'client_id': 'overview-keep'})
            report = {"node_id": "test-node", "collectors": {"system": {"status": "ok", "data": {"label": "<script>alert(1)</script>", "value": 42}, "error": None, "collected_at": now}}}
            check(api("POST", "node", "report", json=report).status_code == 200, "node report HTTP")
            check(api("GET", "node", "detail", params={"node_id": "test-node"}).json()["data"]["collectors"]["system"]["data"]["value"] == 42, "detail result HTTP")
            check(api("GET", "node", "detail", key_b, params={"node_id": "test-node"}).status_code == 404, "HTTP cross-user detail hidden")
            market = {'metals': {'黄金_9999': {'sell_price': 905.47, 'estimated': True, 'price_type': 'derived',
                       'unit': '元/克', 'high_price': None, 'quoted_at': now-60, 'gold_quoted_at': now-30, 'fx_quoted_at': now-60},
                       '伦敦金(现货黄金)': {'sell_price': 3966.64, 'unit': '美元/盎司', 'quoted_at': now-30}},
                      'exchange_rates': {'USD_CNY': {'status': 'ok', 'base': 'USD', 'quote': 'CNY', 'rate': 7.1, 'quoted_at': now-60}},
                      'calculated_at': now}
            gold_report = {'status': 'ok', 'error': None, 'collected_at': now, 'data': market}
            check(api('POST', 'node', 'report', json={'node_id': 'test-node', 'collectors': {'gold': gold_report}}).status_code == 200,
                  'derived reference London and FX report through real HTTP')
            market_read = api('GET', 'node', 'detail', params={'node_id': 'test-node', 'collectors': 'gold', 'subscribe': '0'}).json()['data']
            check(market_read['collectors']['gold']['data'] == market, 'gold FX nested values preserved over HTTP and SQLite')
            check(market_read['collectors']['gold']['raw'] == gold_report, 'raw gold FX report round trip including null bool units timestamps')
            check(set(market_read['collectors']) == {'gold'}, 'gold filter includes its nested FX without extra subscription')
            check(api('GET', 'node', 'detail', params={'node_id':'test-node'}) .json()['data']['ip'] == '127.0.0.1', 'real remote IP recorded')
            api('GET', 'node', 'list', params={'collectors':''})
            api('GET', 'node', 'detail', params={'node_id':'test-node', 'collectors':''})
            selective = {'node_id':'test-node', 'collectors':'system', 'client_id':'desktop'}
            filtered = api('GET', 'node', 'detail', params=selective)
            check(set(filtered.json()['data']['collectors']) == {'system'}, 'HTTP collector filter')
            plan = api('POST', 'node', 'poll', json={'node_id':'test-node'}).json()['data']['collectors']
            check(set(plan) == {'system'}, 'HTTP query starts only selected collector')
            api('GET', 'node', 'detail', params={'node_id':'test-node', 'collectors':'gold', 'client_id':'mobile'})
            check(set(api('POST', 'node', 'poll', json={'node_id':'test-node'}).json()['data']['collectors']) == {'system','gold'}, 'HTTP subscriptions union')
            api('GET', 'node', 'detail', params=dict(selective, collectors=''))
            check(set(api('POST', 'node', 'poll', json={'node_id':'test-node'}).json()['data']['collectors']) == {'gold'}, 'HTTP release preserves other client')
            todo = api("GET", "todo", "snapshot").json()["data"]
            task = dict(id="_local", parentId=None, completed=False, position=0, text="离线记录",
                        createdAt=1, updatedAt=1, deletedAt=None)
            batch = dict(listId=todo["listId"], version=0, token="t_http", items=[task])
            check(api("POST", "todo", "commit", json=batch).json()["data"]["version"] == 1, "Todo CAS")
            check(api("POST", "todo", "commit", json=batch).status_code == 409, "Todo stale commit")
            stored = api("GET", "todo", "snapshot", params={"token":"t_http"}).json()["data"]
            check(stored["accepted"] == 1 and stored["items"] == [task], "Todo persisted and acknowledged")
            check(api("GET", "todo", "snapshot", key_b).json()["data"]["items"] == [], "Todo isolation")
            in_stamp = int(datetime.datetime(2026, 10, 23, 9, tzinfo=datetime.timezone(datetime.timedelta(hours=8))).timestamp())
            out_stamp = in_stamp + 9 * 3600
            check(api("POST", "sign", "in", params={"timestamp": str(in_stamp)}).status_code == 200, "sign in HTTP")
            check(api("POST", "sign", "out", params={"timestamp": str(out_stamp)}).json()["data"]["seconds"] == 28800, "sign out HTTP")
            month_params = {"year": "2026", "month": "10"}
            check(api("GET", "sign", "report", key_b, params=month_params).json()["data"]["valid_days"] == 0, "HTTP sign isolation")
            check(api("GET", "sign", "report", params=dict(month_params, format="text")).headers["content-type"].startswith("text/plain"), "text report HTTP")
            check(api("GET", "sign", "export", params=month_params).content.startswith(b"\xef\xbb\xbf"), "CSV HTTP")
            collapsed = client.get(panel + f'&user_id={uid_a}')
            check('aria-label="签到时间"' not in collapsed.text, 'sign rows hidden until query')
            check('<th>来源</th>' in collapsed.text and '<h3>节点列表</h3>' in collapsed.text and '<th>来源 IP</th>' in collapsed.text, 'feature-first and node-summary tables')
            node_table = collapsed.text.split('<h3>节点列表</h3>', 1)[1].split('</table>', 1)[0]
            check('<th>可提供的信息 / 采集间隔</th>' in node_table and '<code>system</code> · 2 秒' in node_table
                  and '<code>gold</code> · 30 秒' in node_table, 'admin node list shows all enabled capabilities and intervals')
            scope = panel + f"&user_id={uid_a}&year=2026&month=10&show_sign=1"
            # Diary APIs and the real administrator panel use the same user scope.
            today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d')
            diary = {'id': 'http-diary', 'date': today, 'content': '<script>日记纯文本</script>'}
            created_diary = api('POST', 'diary', 'create', json=diary)
            check(created_diary.status_code == 200 and created_diary.json()['data']['total_count'] == 1, 'diary HTTP create')
            check(api('POST', 'diary', 'create', json=diary).json()['data']['total_count'] == 1, 'diary duplicate create safe')
            check(api('GET', 'diary', 'day', key_b, params={'date': today}).json()['data']['items'] == [], 'diary HTTP user isolation')
            check(api('POST', 'diary', 'update', key_b, json={'id': 'http-diary', 'version': 1, 'content': 'x'}).status_code == 404, 'diary cross-user write hidden')
            check(api('GET', 'diary', 'month', params={'year': today[:4], 'month': today[5:7]}).json()['data']['days'][0]['count'] == 1, 'diary calendar preview HTTP')
            check(api('POST', 'diary', 'update', json={'id': 'http-diary', 'version': 1, 'content': '已修改'}).json()['data']['item']['version'] == 2, 'diary HTTP edit')
            check(api('POST', 'diary', 'update', json={'id': 'http-diary', 'version': 1, 'content': '旧客户端覆盖'}).status_code == 409, 'diary conflict HTTP')
            check(api('POST', 'diary', 'create', json=dict(diary, id='backfill', date='2000-01-01')).status_code == 403, 'diary cannot backfill')
            # Seed a historical row only inside this disposable test DB to verify read-only/API vs admin deletion.
            with closing(sqlite3.connect(dbfile)) as db, db:
                db.execute("INSERT INTO test_personal_api_v2_diary (user_id,entry_id,day,content,create_hash,created_at,updated_at,version) VALUES (?,?,?,?,?,?,?,?)",
                           (uid_a, 'history-diary', '2024-02-29', '<script>历史小事</script>', 'test-only', now, now, 1))
            check(api('POST', 'diary', 'delete', json={'id': 'history-diary', 'version': 1}).status_code == 403, 'history delete denied to API key')
            collapsed_diary = client.get(panel + f'&user_id={uid_a}')
            check('id="diary-total-count">2</strong>' in collapsed_diary.text and 'data-diary-id=' not in collapsed_diary.text, 'admin total visible while list collapsed')
            for kind, value in [('day', '2024-02-29'), ('month', '2024-02'), ('year', '2024')]:
                query = panel + f'&user_id={uid_a}&show_diary=1&diary_scope={kind}&diary_period={value}'
                found = client.get(query)
                check('data-diary-id="history-diary"' in found.text and '&lt;script&gt;历史小事&lt;/script&gt;' in found.text,
                      'admin diary ' + kind + ' query and escaped content')
            deletion = {'csrf': token, 'operation': 'diary_delete', 'user_id': uid_a, 'entry_id': 'history-diary', 'version': 1, 'confirm': 'yes'}
            blocked = client.post(query, data=dict(deletion, csrf='bad'))
            check('安全校验失败' in blocked.text and 'data-diary-id="history-diary"' in blocked.text, 'diary delete CSRF enforced')
            mismatched = client.post(query, data=dict(deletion, user_id=uid_b))
            check('用户选择已变化' in mismatched.text, 'admin diary selected user enforced')
            removed = client.post(query, data=deletion)
            check('日记条目已删除' in removed.text and 'id="diary-total-count">1</strong>' in removed.text, 'admin deletes history and updates total')
            check(api('GET', 'diary', 'day', params={'date': '2024-02-29'}).json()['data']['items'] == [], 'admin deleted history hidden from API')
            check(api('POST', 'diary', 'delete', json={'id': 'http-diary', 'version': 2}).json()['data']['total_count'] == 0, 'diary delete today HTTP')
            api('POST', 'diary', 'create', json=dict(diary, id='keep-until-user-deletion'))
            stats_page = client.get(panel + f'&user_id={uid_a}')
            check(all('diary/' + endpoint in stats_page.text for endpoint in ['day','month','create','update','delete']), 'all diary endpoints appear in IP statistics')
            page = client.get(scope)
            check('aria-label="签到时间"' in page.text, 'explicit sign query shows correction rows')
            check('<h2>API 请求统计</h2>' in page.text and 'POST node/report' in page.text and 'POST node/poll' in page.text,
                  'statistics panel includes reporters and pollers')
            with closing(sqlite3.connect(dbfile)) as db:
                before_usage = db.execute('SELECT sum(request_count) FROM test_personal_api_v2_usage WHERE user_id=?', (uid_a,)).fetchone()[0]
            client.get(scope)
            with closing(sqlite3.connect(dbfile)) as db:
                check(db.execute('SELECT sum(request_count) FROM test_personal_api_v2_usage WHERE user_id=?', (uid_a,)).fetchone()[0] == before_usage,
                      'viewing admin statistics does not count as an API request')
                check(db.execute("SELECT request_count FROM test_personal_api_v2_usage WHERE user_id=? AND method='HEAD' AND endpoint='node/list'", (uid_a,)).fetchone()[0] == 1,
                      'HEAD counted exactly once')
                check(db.execute('SELECT sum(request_count) FROM test_personal_api_v2_usage WHERE user_id=0').fetchone()[0] >= 2,
                      'unauthenticated requests counted')
            check("测试电脑" in page.text and "&lt;script&gt;" in page.text and "<script>alert(1)</script>" not in page.text, "raw JSON escaped in panel")
            bad_edit = client.post(scope, data={'csrf': token, 'operation': 'correct', 'user_id': uid_a,
                                              'day': '2026-10-23', 'first_in': '25:00', 'last_out': ''})
            check('日期或时间无效' in bad_edit.text and '测试电脑' in bad_edit.text and '测试 A' in bad_edit.text,
                  'invalid edit keeps selector and unrelated node data')
            check("<details><summary>签到 API" in page.text and "<details open" not in page.text, "API documentation collapsed by default")
            correction = client.post(scope, data={"csrf": token, "operation": "correct", "user_id": uid_a, "day": "2026-10-23", "first_in": "10:00", "last_out": "17:00"})
            check("签到记录已修正" in correction.text, "correction via real panel")
            check(api("GET", "sign", "report", params=month_params).json()["data"]["total_seconds"] == 21600, "corrected calculation HTTP")
            check(client.post(scope, data={"csrf": token, "operation": "export", "user_id": uid_a}).content.startswith(b"\xef\xbb\xbf"), "admin export session without API key")
            with closing(sqlite3.connect(dbfile, timeout=1)) as locked, locked:
                locked.execute("BEGIN IMMEDIATE")
                busy = api("POST", "sign", "in", params={"timestamp": str(in_stamp)})
                check(busy.status_code == 503 and busy.json()["error"]["code"] == "database_busy", "SQLite lock returns safe JSON 503")
                readable = api('GET', 'sign', 'report', params=month_params)
                check(readable.status_code == 200, 'statistics write failure does not fail a successful read')
                locked.rollback()

            # Four independent PHP processes contend on the real database.
            def worker(index):
                command = php + [str(ROOT / "tests" / "worker.php"), str(source), args.adapter, str(dbfile)]
                payload = json.dumps({"key": key_a, "in": in_stamp + index, "out": out_stamp - index, 'count_usage': True})
                result = subprocess.run(command, input=payload.encode(), capture_output=True, timeout=40)
                if result.returncode:
                    raise RuntimeError(result.stderr.decode(errors="replace"))
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(worker, range(4)))
            check(api("GET", "sign", "report", params=month_params).json()["data"]["days"][22]["seconds"] == 28800, "concurrent extrema preserved")
            with closing(sqlite3.connect(dbfile)) as db:
                check(db.execute("SELECT request_count FROM test_personal_api_v2_usage WHERE user_id=? AND ip='203.0.113.123' AND endpoint='sign/report'", (uid_a,)).fetchone()[0] == 80,
                      'four concurrent processes preserve all 80 increments')

            # Run the shipping Python Node against the real Typecho endpoint.
            import sys
            sys.path.insert(0, str(ROOT / "node"))
            from node import NodeClient
            node_client = NodeClient({"server": api_url, "key": key_a, "node_id": "python-node", "node_name": "Python 实测节点", "collectors": {"system": {"enabled": True, "interval": 2}}})
            node_client.register()
            node_client.report("system", {"status": "ok", "data": {"source": "python"}, "error": None, "collected_at": int(time.time())})
            node_client.close()
            check(api("GET", "node", "detail", params={"node_id": "python-node"}).json()["data"]["collectors"]["system"]["data"]["source"] == "python", "Python to Typecho end to end")

            # Exercise the real CLI, JSON loading, scheduling and system collector.
            process_config = json.loads((ROOT / 'node' / 'config.example.json').read_text(encoding='utf-8'))
            process_config.update(server=api_url, key=key_a, node_id='real-node-process', node_name='CLI 采集实测')
            process_config['poll_interval'] = 1
            for cid, settings in process_config['collectors'].items():
                settings['enabled'] = cid == 'system'
            process_path = work / 'node-config.json'
            process_path.write_text(json.dumps(process_config), encoding='utf-8')
            with closing(sqlite3.connect(dbfile)) as db, db:
                db.execute('DELETE FROM test_personal_api_v2_demands WHERE user_id=?', (uid_a,))
            with (work / 'node.log').open('wb') as node_log:
                process = subprocess.Popen([sys.executable, str(ROOT / 'node' / 'node.py'), '--config', str(process_path)],
                                           stdout=node_log, stderr=node_log,
                                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                try:
                    registered = False
                    for _ in range(60):
                        response = api('GET', 'node', 'detail', params={'node_id': 'real-node-process', 'collectors':'', 'client_id':'observer'})
                        if response.status_code == 200:
                            registered = True
                            break
                        if process.poll() is not None:
                            break
                        time.sleep(0.1)
                    check(registered, 'standalone Node registers while idle')
                    time.sleep(1.2)
                    with closing(sqlite3.connect(dbfile)) as db:
                        check(db.execute("SELECT count(*) FROM test_personal_api_v2_snapshots WHERE node_id='real-node-process'").fetchone()[0] == 0, 'idle Node does not collect')
                    params = {'node_id':'real-node-process', 'collectors':'system', 'client_id':'real-client'}
                    api('GET', 'node', 'detail', params=params)
                    real_sample = None
                    for _ in range(60):
                        with closing(sqlite3.connect(dbfile)) as db:
                            row = db.execute("SELECT entry_json FROM test_personal_api_v2_snapshots WHERE node_id='real-node-process'").fetchone()
                        if row:
                            real_sample = json.loads(row[0])['data']
                            break
                        time.sleep(0.1)
                    check(isinstance(real_sample, dict) and 'cpu_percent' in real_sample, 'query activates standalone real system collection')
                    api('GET', 'node', 'detail', params=dict(params, collectors=''))
                    time.sleep(1.4)
                    with closing(sqlite3.connect(dbfile)) as db:
                        stopped_at = db.execute("SELECT last_report_at FROM test_personal_api_v2_nodes WHERE node_id='real-node-process'").fetchone()[0]
                    time.sleep(2.2)
                    with closing(sqlite3.connect(dbfile)) as db:
                        check(db.execute("SELECT last_report_at FROM test_personal_api_v2_nodes WHERE node_id='real-node-process'").fetchone()[0] == stopped_at, 'release stops real Node reports')
                    check(api('GET', 'node', 'detail', params={'node_id':'real-node-process','collectors':'','client_id':'observer'}).json()['data']['activity'] == 'active', 'idle demand polling keeps node contact visible')
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)

            rotated = client.post(scope, data={"csrf": token, "operation": "rotate", "user_id": uid_a, "confirm": "yes"})
            key_a_new = re.search(r'请复制保存新 Key：</strong><pre>([a-f0-9]{64})</pre>', rotated.text)[1]
            check(api("GET", "node", "list").status_code == 401, "old key revoked over HTTP")
            check(api("GET", "node", "list", key_a_new).status_code == 200, "new key valid")
            deleted = client.post(scope, data={"csrf": token, "operation": "delete", "user_id": uid_a, "confirm": "yes"})
            check("采集数据已删除" in deleted.text, "delete via panel")
            check(api("POST", "node", "report", key_a_new, json=report).status_code == 401, "deleted key cannot report")
            with closing(sqlite3.connect(dbfile)) as db, db:
                for table in ["users", "sign", "nodes", "snapshots", "demands", 'usage', 'diary', 'todo', 'todo_receipts']:
                    column = "id" if table == "users" else "user_id"
                    check(db.execute(f"SELECT count(*) FROM test_personal_api_v2_{table} WHERE {column}=?", (uid_a,)).fetchone()[0] == 0, "delete clears " + table)
                check(db.execute("SELECT count(*) FROM test_personal_api_v2_users WHERE id=?", (uid_b,)).fetchone()[0] == 1, "other user survives")
                check(db.execute("SELECT count(*) FROM sqlite_master WHERE name='test_personal_api_attendance'").fetchone()[0] == 1, "old plugin table retained")
                check(db.execute("SELECT count(*) FROM test_personal_api_attendance").fetchone()[0] == 1, 'original plugin records retained after new user deletion')
            with httpx.Client(timeout=10, follow_redirects=False) as stranger:
                response = stranger.post(panel, data={"csrf": token, "operation": "create", "label": "intruder"})
                check(response.status_code in [302, 303, 403], "anonymous panel access rejected")
            page = client.get(base + "/admin/plugins.php")
            disabled = client.get(find_link(page.text, "deactivate", "PersonalApiV2"), headers={"Referer": str(page.url)})
            check(disabled.status_code in [302, 303], "disable plugin")
            check(api("GET", "node", "list", key_b).status_code != 200, "disabled API unavailable")
            page = client.get(base + "/admin/plugins.php")
            client.get(find_link(page.text, "activate", "PersonalApiV2"), headers={"Referer": str(page.url)})
            check(api("GET", "node", "list", key_b).status_code == 200, "reenable preserves users and nodes")
        success = True
        print(f"PASS {checks} HTTP/admin/concurrency checks ({args.adapter}, Typecho 1.3)")
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)
        log.close()
        if success:
            # Verify the disposable target stays inside our explicitly named test directory.
            if work.parent == work_parent.resolve() and work.name.startswith("integration-"):
                shutil.rmtree(work)
        else:
            print("Diagnostics retained:", work)
            print((work / "http.log").read_text(encoding="utf-8", errors="replace")[-5000:])


if __name__ == "__main__":
    main()
