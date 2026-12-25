"""Offline tests: no real gold/weather/port requests, no production server."""
import copy
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx

NODE_DIR = Path(__file__).resolve().parents[1] / "node"
sys.path.insert(0, str(NODE_DIR))
spec = importlib.util.spec_from_file_location("pav2_node", NODE_DIR / "node.py")
node = importlib.util.module_from_spec(spec)
spec.loader.exec_module(node)


class NodeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "config.json"
        node.initialize(self.path)
        self.config = json.loads(self.path.read_text(encoding="utf-8"))
        self.config["key"] = "a" * 64
        self.config["server"] = "http://127.0.0.1:8000/index.php/action/personal-api-v2"

    def tearDown(self):
        self.temp.cleanup()

    def validate(self, config=None):
        self.path.write_text(json.dumps(config or self.config), encoding="utf-8")
        return node.load_config(self.path)

    def test_init_never_overwrites(self):
        with self.assertRaises(FileExistsError):
            node.initialize(self.path)
        self.assertTrue(self.validate()["node_id"])

    def test_invalid_configs(self):
        cases = [("key", ""), ("node_id", "../file"), ("node_name", " x"),
                 ("node_name", "x\ny"), ("server", "https://example.test/path?key=secret"),
                 ("server", "https://user:password@example.test/path"),
                 ("server", "http://public.example/path"), ("config_version", True),
                 ("collectors", {"missing": {}})]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                config = copy.deepcopy(self.config)
                config[field] = value
                with self.assertRaises(node.ConfigurationError):
                    self.validate(config)
        for value in [0, -1, True, 1.5, 86401]:
            config = copy.deepcopy(self.config)
            config["collectors"]["system"]["interval"] = value
            with self.assertRaises(node.ConfigurationError):
                self.validate(config)
        config = copy.deepcopy(self.config)
        config['collectors']['gold']['api_url'] = 'https://[invalid'
        with self.assertRaises(node.ConfigurationError):
            self.validate(config)

    def test_registration_excludes_disabled_and_secrets(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={"ok": True, "data": {"registered": True}})
        client = node.NodeClient(self.validate(), httpx.Client(transport=httpx.MockTransport(handler)))
        client.register()
        self.assertEqual(requests[0].headers["X-API-Key"], self.config["key"])
        self.assertNotIn(self.config["key"], str(requests[0].url))
        self.assertNotIn(self.config["key"], requests[0].content.decode())
        expected = {cid for cid, settings in self.config['collectors'].items() if settings['enabled']}
        self.assertEqual(set(json.loads(requests[0].content)["collectors"]), expected)
        client.close()

    def test_unknown_node_reregisters_and_retries(self):
        calls = []
        def handler(request):
            calls.append(request.url.params["type"])
            if len(calls) == 1:
                return httpx.Response(404, json={"ok": False, "error": {"code": "node_not_registered"}})
            return httpx.Response(200, json={"ok": True, "data": {}})
        client = node.NodeClient(self.validate(), httpx.Client(transport=httpx.MockTransport(handler)))
        client.report("system", {})
        self.assertEqual(calls, ["report", "register", "report"])
        client.close()

    def test_bad_key_conflict_and_redirect_are_fatal(self):
        for status in [301, 400, 401, 403, 409, 413, 415]:
            client = node.NodeClient(self.validate(), httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status))))
            with self.assertRaises(node.FatalApiError):
                client.register()
            client.close()

    def test_serialization_errors_become_error_reports(self):
        class Fake:
            def safe_collect(self):
                return {"data": {"number": float("nan")}}
        self.assertEqual(node.sample(Fake(), self.config["key"])["status"], "error")

    def test_legacy_gold_configuration_upgrades_in_memory_without_rewriting_file(self):
        from collectors.gold import GOLD_API_URL, LEGACY_GOLD_API_URL
        config = copy.deepcopy(self.config)
        config['collectors']['gold']['api_url'] = LEGACY_GOLD_API_URL
        checked = self.validate(config)
        self.assertEqual(checked['collectors']['gold']['api_url'], GOLD_API_URL)
        self.assertEqual(checked['key'], self.config['key'])
        self.assertEqual(checked['node_id'], self.config['node_id'])
        self.assertEqual(checked['collectors']['gold']['enabled'], self.config['collectors']['gold']['enabled'])
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['collectors']['gold']['api_url'], LEGACY_GOLD_API_URL)

    def test_duplicate_json_keys_rejected(self):
        self.path.write_text('{"key":"a","key":"b"}', encoding="utf-8")
        with self.assertRaises(node.ConfigurationError):
            node.load_config(self.path)

    def test_gold_proxy_setting_requires_boolean(self):
        for value in ['false', 0, None]:
            config = copy.deepcopy(self.config)
            config['collectors']['gold']['use_env_proxy'] = value
            with self.assertRaises(node.ConfigurationError):
                self.validate(config)
        config['collectors']['gold']['use_env_proxy'] = False
        self.assertFalse(self.validate(config)['collectors']['gold']['use_env_proxy'])

    def test_gold_source_setting_accepts_only_supported_modes(self):
        for value in [None, True, 1, [], {}, 'unknown']:
            config = copy.deepcopy(self.config)
            config['collectors']['gold']['source'] = value
            with self.assertRaises(node.ConfigurationError):
                self.validate(config)
        for value in ['auto', 'quote', 'minute']:
            config['collectors']['gold']['source'] = value
            self.assertEqual(self.validate(config)['collectors']['gold']['source'], value)

    def test_missing_source_defaults_to_minute_except_custom_quote_url(self):
        config = copy.deepcopy(self.config)
        config['collectors']['gold'].pop('source', None)
        self.assertEqual(self.validate(config)['collectors']['gold']['source'], 'minute')
        config['collectors']['gold']['api_url'] = 'https://example.test/sina-proxy'
        self.assertEqual(self.validate(config)['collectors']['gold']['source'], 'quote')

    def test_gold_diagnostic_never_loads_config_or_calls_personal_api(self):
        fixture = 'var hq_str_hf_XAU="3981.4,0,0,0,4000,3900,11:00:00,0,3990,0,0,0,2026-11-12,Gold";'
        fx = b'var _fx=([{"d":"2026-11-12 11:00:00","c":"7.1"}]);'
        output = io.StringIO()
        with patch.object(sys, 'argv', ['node.py', '--config', 'missing.json', '--diagnose-gold', '--gold-source', 'quote', '--direct']), \
             patch.object(node, 'load_config', side_effect=AssertionError('must not read config')) as load, \
             patch.object(node.NodeClient, 'request', side_effect=AssertionError('must not contact server')), \
             patch('collectors.gold.httpx.get', side_effect=lambda url, **_: httpx.Response(200, content=fx if 'fx_susdcny' in url else fixture.encode('ascii'), request=httpx.Request('GET', url))) as get, \
             contextlib.redirect_stdout(output):
            self.assertEqual(node.main(), 0)
        load.assert_not_called()
        self.assertFalse(get.call_args.kwargs['trust_env'])
        self.assertIn('Referer:', output.getvalue())
        self.assertIn('HTTP 200', output.getvalue())
        self.assertIn('Node ' + node.VERSION, output.getvalue())
        self.assertIn('USD_CNY 7.1', output.getvalue())
        self.assertNotIn(self.config['key'], output.getvalue())

    def test_direct_flag_cannot_silently_change_normal_node_transport(self):
        for flags in [['--direct'], ['--gold-source', 'minute']]:
            with patch.object(sys, 'argv', ['node.py'] + flags), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    node.main()
            self.assertEqual(error.exception.code, 2)

    def test_diagnostic_defaults_to_minute_and_fx_without_config_or_server(self):
        payload = {'minLine_1d': [['14:52', '3966.64', '0', '0', '3980.866', '2026-11-12 14:52:00']]}
        response = httpx.Response(200, content=('var _gold=(' + json.dumps(payload) + ');').encode('ascii'),
                                  request=httpx.Request('GET', 'https://stock.finance.sina.com.cn/'))
        output = io.StringIO()
        fx = httpx.Response(200, content=b'var _fx=([{"d":"2026-11-12 14:51:00","c":"7.1"}]);', request=response.request)
        with patch.object(sys, 'argv', ['node.py', '--diagnose-gold']), \
             patch.object(node, 'load_config', side_effect=AssertionError('must not read config')), \
             patch.object(node.NodeClient, 'request', side_effect=AssertionError('must not contact server')), \
             patch('collectors.gold.httpx.get', side_effect=lambda url, **_: fx if 'fx_susdcny' in url else response) as get, contextlib.redirect_stdout(output):
            self.assertEqual(node.main(), 0)
        self.assertEqual(get.call_count, 3)
        self.assertTrue(all('stock.finance.sina.com.cn' in call.args[0] for call in get.call_args_list[:2]))
        self.assertIn('fx_susdcny', get.call_args_list[2].args[0])
        self.assertIn('Gold source mode: minute', output.getvalue())
        self.assertIn('USD_CNY 7.1', output.getvalue())
        self.assertIn('905.47', output.getvalue())
        self.assertNotIn(self.config['key'], output.getvalue())


if __name__ == "__main__":
    unittest.main()
