#!/usr/bin/env python3
"""Interactive real-HTTP tester for PersonalApiV2. Shows the full URL and headers."""
import argparse
from datetime import datetime, timezone, timedelta
from getpass import getpass
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
import uuid

import httpx


def ask(label, default=''):
    value = input(f'{label}' + (f' [{default}]' if default != '' else '') + ': ').strip()
    return value or default


def number(label, default, minimum, maximum):
    value = int(ask(label, str(default)))
    if not minimum <= value <= maximum:
        raise ValueError(f'{label} 范围必须为 {minimum}—{maximum}')
    return value


def execute(client, server, key, method, params, body=None):
    request = client.build_request(method, server, params=params, headers={'X-API-Key': key},
                                   **({'json': body} if body is not None else {}))
    print('\n--- 实际请求 ---')
    print(request.method, request.url)
    for name, value in request.headers.items():
        print(f'{name}: {value}')
    if request.content:
        print('\n' + request.content.decode('utf-8'))
    response = client.send(request, follow_redirects=False)
    print('\n--- 响应 ---')
    print(f'HTTP {response.status_code}')
    for name, value in response.headers.items():
        print(f'{name}: {value}')
    try:
        print(json.dumps(response.json(), ensure_ascii=False, indent=2))
    except ValueError:
        print(response.content.decode('utf-8-sig', errors='replace'))
    return response


def selection(client_id, detail=False):
    params = {'group': 'node', 'type': 'detail' if detail else 'list'}
    if detail:
        params['node_id'] = ask('节点 ID')
        if not params['node_id']:
            raise ValueError('节点 ID 不能为空')
    ids = ask('功能 ID，逗号分隔；输入 * 表示全部', 'system,gold')
    if ids != '*':
        params['collectors'] = ids
    params['client_id'] = ask('客户端 ID（持续复用同一个；不同客户端请区分）', client_id)
    params['ttl'] = str(number('订阅有效期/秒', 60, 5, 300))
    return params


def print_node_overview(nodes):
    """Display the same node metadata as the admin list, after the raw response."""
    if not isinstance(nodes, dict):
        print('节点概览响应格式不正确，请检查服务端版本。')
        return
    def at(value):
        if value is None:
            return '—'
        try:
            return datetime.fromtimestamp(value, timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
        except (ValueError, TypeError, OverflowError, OSError):
            return '—'
    print(f'\n--- 节点与能力概览（当前 Key，共 {len(nodes)} 个节点）---')
    if not nodes:
        print('暂无已注册节点。')
    for node_id, node in nodes.items():
        if not isinstance(node, dict):
            continue
        activity = node.get('activity', '')
        status = {'active': '近期活跃', 'stale': '联系过期', 'disabled': '未启用采集'}.get(activity, activity)
        print(f"\n{node.get('node_name', node_id)} [{node_id}] · {status} · IP: {node.get('ip') or '—'}")
        print(f"最后回复：{at(node.get('last_seen'))}；最后上报：{at(node.get('last_report_at'))}")
        capabilities = node.get('capabilities')
        if not isinstance(capabilities, dict):
            print('缺少 capabilities 字段，请将服务端更新到 1.3.1 或更高版本。')
        elif not capabilities:
            print('可提供的信息：未启用采集功能')
        else:
            print('可提供的信息：' + '；'.join(f"{cid}（{settings.get('interval', '—')} 秒）" for cid, settings in capabilities.items()))


def action(choice, client_id):
    if choice == '18':
        return 'GET', {'group': 'node', 'type': 'list', 'subscribe': '0'}, None
    if choice in {'13', '14', '15', '16', '17'}:
        now = datetime.now(timezone(timedelta(hours=8)))
        kind = {'13': 'month', '14': 'day', '15': 'create', '16': 'update', '17': 'delete'}[choice]
        params = {'group': 'diary', 'type': kind}
        if kind == 'month':
            params.update(year=str(number('年份', now.year, 1970, 9999)), month=str(number('月份', now.month, 1, 12)))
            return 'GET', params, None
        if kind == 'day':
            params['date'] = ask('日期 YYYY-MM-DD', now.strftime('%Y-%m-%d'))
            return 'GET', params, None
        body = {'id': ask('记录 ID（重试新增须复用同一个 ID）', uuid.uuid4().hex if kind == 'create' else '')}
        if not body['id']:
            raise ValueError('记录 ID 不能为空')
        if kind == 'create':
            body['date'] = ask('记录日期（仅北京时间当天）', now.strftime('%Y-%m-%d'))
        else:
            body['version'] = number('记录版本（从日期查询中获取）', 1, 1, 2147483646)
        if kind != 'delete':
            body['content'] = ask('记录内容')
        return 'POST', params, body
    if choice in {'1', '2'}:
        return 'POST', {'group': 'sign', 'type': 'in' if choice == '1' else 'out',
                        'timestamp': ask('Unix 秒时间戳', str(int(time.time())))}, None
    if choice in {'3', '4'}:
        now = datetime.now(timezone(timedelta(hours=8)))
        params = {'group': 'sign', 'type': 'report' if choice == '3' else 'export',
                  'year': str(number('年份', now.year, 1970, 9999)),
                  'month': str(number('月份', now.month, 1, 12))}
        if choice == '3':
            params['format'] = ask('输出格式 json / text', 'json')
        return 'GET', params, None
    if choice in {'5', '6', '10'}:
        return 'GET', selection(client_id, choice == '6'), None
    if choice == '9':
        params = {'group': 'node', 'type': 'detail' if ask('释放范围 list / detail', 'list') == 'detail' else 'list',
                  'collectors': '', 'client_id': ask('需释放的客户端 ID', client_id)}
        if params['type'] == 'detail':
            params['node_id'] = ask('节点 ID')
        return 'GET', params, None
    if choice in {'7', '8', '11'}:
        node_id = ask('节点 ID', 'test-node')
        if choice == '11':
            return 'POST', {'group': 'node', 'type': 'poll'}, {'node_id': node_id}
        if choice == '7':
            ids = [cid.strip() for cid in ask('启用功能 ID（逗号分隔）', 'system,gold').split(',') if cid.strip()]
            capabilities = {cid: {'interval': number(f'{cid} 采集间隔/秒', 2 if cid == 'system' else 30, 1, 86400)} for cid in ids}
            body = {'node_id': node_id, 'node_name': ask('节点名称', 'API 测试节点'), 'version': '1.1.0',
                    'poll_interval': number('需求轮询间隔/秒', 5, 1, 60), 'collectors': capabilities}
            return 'POST', {'group': 'node', 'type': 'register'}, body
        entries = {}
        for cid in [item.strip() for item in ask('本次合并上报的功能 ID', 'system,gold').split(',') if item.strip()]:
            status = ask(f'{cid} 状态 ok / error', 'ok')
            data = json.loads(ask(f'{cid} 的 data（JSON）', '{"test":true}' if status == 'ok' else 'null'))
            entries[cid] = {'status': status, 'data': data, 'error': None if status == 'ok' else ask('错误说明', '模拟采集失败'),
                            'collected_at': number('采集时间戳', int(time.time()), 0, int(time.time()) + 300)}
        return 'POST', {'group': 'node', 'type': 'report'}, {'node_id': node_id, 'collectors': entries}
    raise ValueError('请选择有效菜单编号')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', default='https://xint.top/index.php/action/personal-api-v2')
    parser.add_argument('--node-config', type=Path, help='从 Node JSON 读取 server/key，仍可交互修改')
    args = parser.parse_args()
    config = json.loads(args.node_config.read_text(encoding='utf-8-sig')) if args.node_config else {}
    server = ask('Server 完整入口', config.get('server', args.server))
    parsed = urlsplit(server)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.query or parsed.fragment or parsed.username:
        raise ValueError('入口需为无查询参数的 HTTP(S) URL')
    key = config.get('key') or getpass('API Key（输入不回显；发送时将按要求完整显示请求头）: ').strip()
    client_id = 'tester-' + uuid.uuid4().hex[:12]
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        while True:
            print('\n1 签到  2 签退  3 月报(JSON/文本)  4 CSV导出\n'
                  '5 节点/功能列表  6 指定节点详情  7 注册节点\n'
                  '8 合并上报(可多功能)  9 释放订阅  10 持续查询/续订\n'
                  '11 查看Node采集计划  12 更换Key\n'
                  '13 日记月历  14 某天日记  15 新增日记  16 修改日记  17 删除当天日记\n'
                  '18 所有节点状态与采集能力（只读，不订阅）  0 退出')
            try:
                choice = ask('选择')
                if choice == '0':
                    return
                if choice == '12':
                    key = getpass('新 Key: ').strip()
                    continue
                method, params, body = action(choice, client_id)
                if choice == '10':
                    interval = number('查询间隔/秒，Ctrl+C 返回菜单', min(5, int(params['ttl']) // 2), 1, int(params['ttl']) - 1)
                    while True:
                        execute(client, server, key, method, params, body)
                        time.sleep(interval)
                response = execute(client, server, key, method, params, body)
                if choice == '18' and response.status_code == 200:
                    payload = response.json()
                    if isinstance(payload, dict) and payload.get('ok') is True:
                        print_node_overview(payload.get('data'))
                if choice == '4' and response.status_code == 200:
                    path = ask('保存 CSV 到文件（输入 - 跳过）', f"sign-{params['year']}-{int(params['month']):02d}.csv")
                    if path != '-':
                        with Path(path).open('xb') as stream:
                            stream.write(response.content)
                        print('已保存:', path)
            except KeyboardInterrupt:
                print('\n已返回菜单；未续订的采集需求会自动过期。')
            except (ValueError, OSError, httpx.HTTPError) as exc:
                print('请求/参数错误:', exc)


if __name__ == '__main__':
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print('\n退出。')
    except (ValueError, OSError) as exc:
        print('配置错误:', exc)
