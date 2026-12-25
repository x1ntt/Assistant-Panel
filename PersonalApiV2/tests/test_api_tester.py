import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import api_tester


class TesterTests(unittest.TestCase):
    def test_node_overview_menu_is_read_only_without_prompts(self):
        with patch('builtins.input') as prompt:
            method, params, body = api_tester.action('18', 'desktop')
        prompt.assert_not_called()
        self.assertEqual((method, params, body), ('GET', {'group': 'node', 'type': 'list', 'subscribe': '0'}, None))

    def test_node_overview_displays_all_capabilities_without_samples(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            api_tester.print_node_overview({
                'node-a': {'node_name': '我的电脑', 'activity': 'active', 'ip': '127.0.0.1', 'last_seen': 0,
                           'last_report_at': None, 'capabilities': {'system': {'interval': 2}, 'weather': {'interval': 60}}, 'collectors': {}},
                'node-b': {'node_name': '空闲电脑', 'activity': 'disabled', 'capabilities': {}},
            })
        text = output.getvalue()
        for expected in ['共 2 个节点', '我的电脑 [node-a]', '近期活跃', '127.0.0.1', '1970-01-01 08:00:00', 'system（2 秒）', 'weather（60 秒）', '未启用采集功能']:
            self.assertIn(expected, text)

    def test_diary_write_and_read_menu(self):
        with patch('builtins.input', side_effect=['2026', '10']):
            method, params, body = api_tester.action('13', 'desktop')
        self.assertEqual((method, params['group'], params['type']), ('GET', 'diary', 'month'))
        with patch('builtins.input', side_effect=['fixed-id', '2026-10-29', '今天的小事']):
            method, params, body = api_tester.action('15', 'desktop')
        self.assertEqual(body, {'id': 'fixed-id', 'date': '2026-10-29', 'content': '今天的小事'})
        with patch('builtins.input', side_effect=['fixed-id', '2']):
            method, params, body = api_tester.action('17', 'desktop')
        self.assertEqual(body, {'id': 'fixed-id', 'version': 2})

    def test_prepared_url_and_actual_headers_displayed(self):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(200, json={'ok': True, 'data': {}})
        output = io.StringIO()
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, contextlib.redirect_stdout(output):
            api_tester.execute(client, 'https://example.test/index.php/action/personal-api-v2', 'a' * 64,
                               'GET', {'group':'node', 'type':'list', 'collectors':'system,gold'})
        self.assertIn(str(calls[0].url), output.getvalue())
        self.assertIn('x-api-key: ' + 'a' * 64, output.getvalue())
        self.assertNotIn('a' * 64, str(calls[0].url))

    def test_release_and_multi_report_menu(self):
        with patch('builtins.input', side_effect=['', 'desktop']):
            method, params, body = api_tester.action('9', 'desktop')
        self.assertEqual(params['collectors'], '')
        with patch('builtins.input', side_effect=['node-a', 'system,gold', 'ok', '{}', '', 'error', 'null', 'fail', '']):
            method, params, body = api_tester.action('8', 'desktop')
        self.assertEqual(set(body['collectors']), {'system', 'gold'})


if __name__ == '__main__':
    unittest.main()
