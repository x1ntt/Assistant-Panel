"""Offline Sina parsing/transport checks; no real third-party requests."""
from datetime import datetime, timezone
import json
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'node'))
from collectors.gold import (GOLD_API_URL, LEGACY_GOLD_API_URL, MINUTE_BASE_URL, SINA_REFERER,
                             FX_API_URL, GoldCollector, enrich_with_fx, normalize_gold_url, parse_sina_fx, parse_sina_minutes, parse_sina_quotes)


def line(symbol, price='854.80', date='2026-11-12', time='11:00:00', high='871.40', low='853.30', opened='869.00'):
    # Deliberately different bid/ask fields: the legacy display field must carry latest, not ask.
    return f'var hq_str_{symbol}="{price},0,850.00,860.00,{high},{low},{time},872.98,{opened},0,0,0,{date},中文名称";'


def fixture():
    return '\n'.join([line('gds_AU9999'), line('hf_XAU', '3981.40'), line('hf_XAG', '51.48')])


def minute_fixture(price='3966.640', stamp='2026-11-12 14:52:00'):
    payload = {'minLine_1d': [
        ['2026-11-12', '3987.690', 'LIFFE', '', '07:00', '3993.900', '0', '0', '3991.737', '2026-11-12 07:00:00'],
        [stamp[11:16], price, '0', '0', '3980.866', stamp],
    ]}
    return '/*<script>location.href=\'//sina.com\';</script>*/\nvar _gold=(' + json.dumps(payload) + ');'


def minute_response(symbol='XAU'):
    return httpx.Response(200, content=minute_fixture('51.42' if symbol == 'XAG' else '3966.640').encode('ascii'),
                          request=httpx.Request('GET', MINUTE_BASE_URL + symbol))


def fx_fixture(rate='7.1', stamp='2026-11-12 14:51:00'):
    return 'var _fx=(' + json.dumps([{'d': stamp, 'c': rate, 'o': '1', 'h': '9', 'l': '1'}]) + ');'


def fx_response():
    return httpx.Response(200, content=fx_fixture().encode('ascii'), request=httpx.Request('GET', FX_API_URL))


def failed_response(status=503):
    return httpx.Response(status, request=httpx.Request('GET', GOLD_API_URL))


class GoldCollectorTests(unittest.TestCase):
    def test_existing_panel_contract_names_prices_units_and_quote_times(self):
        result = parse_sina_quotes(fixture())
        self.assertEqual(result['status'], 'ok')
        self.assertIsNone(result['error'])
        data = result['data']
        self.assertEqual(data['source'], 'sina.com.cn')
        self.assertEqual(data['date'], '2026-11-12')
        self.assertEqual(set(data['metals']), {'黄金_9999', '伦敦金(现货黄金)', '白银价格'})
        au = data['metals']['黄金_9999']
        self.assertEqual(au['sell_price'], 854.8)
        self.assertEqual(au['last_price'], au['sell_price'])
        self.assertEqual(au['price_type'], 'latest')
        self.assertEqual(au['today_price'], 869)
        self.assertEqual((au['high_price'], au['low_price'], au['unit']), (871.4, 853.3, '元/克'))
        self.assertEqual(data['metals']['伦敦金(现货黄金)']['unit'], '美元/盎司')
        self.assertEqual(data['metals']['白银价格']['symbol'], 'hf_XAG')
        self.assertEqual(datetime.fromtimestamp(au['quoted_at'], timezone.utc).hour, 3)
        self.assertEqual(au['updated'], '2026-11-12T11:00:00+08:00')
        json.dumps(result, allow_nan=False)

    def test_partial_failure_preserves_other_gold_quote(self):
        result = parse_sina_quotes(line('hf_XAU', '3981.40'))
        self.assertEqual(result['status'], 'ok')
        self.assertIn('error', result['data']['metals']['黄金_9999'])
        self.assertEqual(result['data']['metals']['伦敦金(现货黄金)']['sell_price'], 3981.4)

    def test_silver_only_empty_or_html_responses_are_not_gold_success(self):
        for text in [line('hf_XAG', '51.48'), '', '<html>upstream unavailable</html>', 'var hq_str_hf_XAU="";']:
            with self.subTest(text=text):
                result = parse_sina_quotes(text)
                self.assertEqual(result['status'], 'error')
                self.assertTrue(result['error'])

    def test_invalid_price_or_date_is_not_published_as_fresh_data(self):
        for text in [line('hf_XAU', value) for value in ['NaN', 'Infinity', '-1', '0', 'invalid']] + [line('hf_XAU', date='2026-02-30')]:
            result = parse_sina_quotes(text)
            self.assertEqual(result['status'], 'error')
            self.assertNotIn('sell_price', result['data']['metals']['伦敦金(现货黄金)'])

    def test_optional_zero_high_low_open_are_null_not_fake_prices(self):
        metal = parse_sina_quotes(line('hf_XAU', high='0', low='', opened='0'))['data']['metals']['伦敦金(现货黄金)']
        self.assertIsNone(metal['high_price'])
        self.assertIsNone(metal['low_price'])
        self.assertIsNone(metal['today_price'])

    def test_legacy_url_is_upgraded_and_custom_sina_compatible_url_is_preserved(self):
        for value in [None, LEGACY_GOLD_API_URL, LEGACY_GOLD_API_URL + '/']:
            self.assertEqual(normalize_gold_url(value), GOLD_API_URL)
        self.assertEqual(normalize_gold_url('https://example.test/sina-proxy'), 'https://example.test/sina-proxy')
        self.assertEqual(GoldCollector({'api_url': LEGACY_GOLD_API_URL}).api_url, GOLD_API_URL)

    def test_minute_parser_preserves_names_units_and_actual_timestamp_without_daily_ohlc(self):
        metal = parse_sina_minutes(minute_fixture(), 'XAU')
        self.assertEqual(metal['sell_price'], 3966.64)
        self.assertEqual(metal['last_price'], metal['sell_price'])
        self.assertEqual(metal['symbol'], 'hf_XAU')
        self.assertEqual(metal['unit'], '美元/盎司')
        self.assertEqual(metal['updated'], '2026-11-12T14:52:00+08:00')
        self.assertEqual(datetime.fromtimestamp(metal['quoted_at'], timezone.utc).hour, 6)
        self.assertEqual((metal['price_type'], metal['resolution_seconds']), ('minute', 60))
        self.assertIsNone(metal['high_price'])
        self.assertIsNone(metal['low_price'])
        self.assertIsNone(metal['today_price'])

    def test_minute_parser_uses_full_timestamp_across_midnight_and_handles_first_metadata_row(self):
        metal = parse_sina_minutes(minute_fixture('4000', '2026-11-13 00:01:00'), 'XAU')
        self.assertEqual(metal['updated'], '2026-11-13T00:01:00+08:00')
        first = {'minLine_1d': [['2026-11-12', '3987.69', 'LIFFE', '', '07:00', '3993.9', '0', '0', '3991.7', '2026-11-12 07:00:00']]}
        self.assertEqual(parse_sina_minutes('var _gold=(' + json.dumps(first) + ');', 'XAU')['sell_price'], 3993.9)

    def test_minute_parser_rejects_error_objects_html_invalid_prices_times_and_scripts(self):
        invalid = ['<html>blocked</html>', 'var _gold=({"__ERROR":3});', 'var _gold=({"minLine_1d":[]});',
                   minute_fixture() + 'alert(1);', 'var _gold=({"minLine_1d":[["14:52"]]});',
                   minute_fixture().replace('"14:52"', '"14:51"'), minute_fixture(stamp='2026-02-30 14:52:00')]
        invalid.extend(minute_fixture(value) for value in ['NaN', 'Infinity', '-1', '0', True])
        for text in invalid:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_sina_minutes(text, 'XAU')
        with self.assertRaises(ValueError):
            parse_sina_minutes(minute_fixture(), 'AU9999')

    def test_fx_parser_uses_close_rate_and_beijing_timestamp(self):
        fx = parse_sina_fx(fx_fixture())
        self.assertEqual((fx['base'], fx['quote'], fx['rate']), ('USD', 'CNY', 7.1))
        self.assertEqual(fx['updated'], '2026-11-12T14:51:00+08:00')
        self.assertEqual(datetime.fromtimestamp(fx['quoted_at'], timezone.utc).hour, 6)
        self.assertEqual(fx['resolution_seconds'], 60)
        rows = [{'d': '2026-11-12 23:59:00', 'c': '7.2'}, {'d': '2026-11-13 00:01:00', 'c': '7.1'}]
        self.assertEqual(parse_sina_fx('var _fx=(' + json.dumps(rows) + ');')['rate'], 7.1)

    def test_fx_parser_rejects_scripts_empty_invalid_rates_and_dates(self):
        invalid = ['', '<html>403</html>', 'var _fx=([]);', fx_fixture() + 'alert(1);', 'var _fx=({"error":3});',
                   fx_fixture(stamp='2026-02-30 14:51:00')]
        invalid += [fx_fixture(value) for value in ['NaN', 'Infinity', '0', '-1', True, None, {}]]
        for text in invalid:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_sina_fx(text)

    def test_default_minute_uploads_coherent_reference_london_silver_and_fx_with_tls(self):
        with patch('collectors.gold.httpx.get', side_effect=[minute_response(), minute_response('XAG'), fx_response()]) as get:
            result = GoldCollector({'use_env_proxy': False}).safe_collect()
        self.assertEqual([call.args[0] for call in get.call_args_list], [MINUTE_BASE_URL + 'XAU', MINUTE_BASE_URL + 'XAG', FX_API_URL])
        self.assertEqual(result['status'], 'ok')
        data = result['data']
        derived = data['metals']['黄金_9999']
        self.assertEqual(derived['sell_price'], 905.47)
        self.assertTrue(derived['estimated'])
        self.assertEqual((derived['price_type'], derived['unit']), ('derived', '元/克'))
        self.assertEqual(derived['fx_rate'], data['exchange_rates']['USD_CNY']['rate'])
        self.assertEqual(derived['quoted_at'], min(derived['gold_quoted_at'], derived['fx_quoted_at']))
        self.assertEqual(derived['gold_quoted_at'], data['metals']['伦敦金(现货黄金)']['quoted_at'])
        self.assertEqual(derived['fx_quoted_at'], data['exchange_rates']['USD_CNY']['quoted_at'])
        self.assertEqual(derived['troy_ounce_grams'], '31.1034768')
        for field in ['high_price', 'low_price', 'today_price']:
            self.assertIsNone(derived[field])
        self.assertFalse(data['partial'])
        json.dumps(result, allow_nan=False)
        for call in get.call_args_list:
            options = call.kwargs
            self.assertEqual(options['headers']['Referer'], SINA_REFERER)
            self.assertIn('AppleWebKit', options['headers']['User-Agent'])
            self.assertNotIn('X-API-Key', options['headers'])
            self.assertTrue(options['verify'].check_hostname)
            self.assertEqual(options['verify'].verify_mode, ssl.CERT_REQUIRED)
            self.assertFalse(options['trust_env'])
            self.assertFalse(options['follow_redirects'])

    def test_quote_mode_decodes_gb18030_but_also_replaces_domestic_price_with_reference(self):
        accepted = httpx.Response(200, content=fixture().encode('gb18030'), request=httpx.Request('GET', GOLD_API_URL))
        with patch('collectors.gold.httpx.get', side_effect=[accepted, fx_response()]):
            result = GoldCollector({'source': 'quote'}).safe_collect()
        self.assertEqual(result['status'], 'ok')
        au = result['data']['metals']['黄金_9999']
        self.assertNotEqual(au['sell_price'], 854.8)
        self.assertTrue(au['estimated'])
        self.assertEqual(result['data']['metals']['伦敦金(现货黄金)']['sell_price'], 3981.4)

    def test_source_age_future_and_independent_timestamps_are_preserved(self):
        result = {'data': {'metals': {'伦敦金(现货黄金)': parse_sina_minutes(minute_fixture(), 'XAU')}}}
        fx = parse_sina_fx(fx_fixture())
        now = result['data']['metals']['伦敦金(现货黄金)']['quoted_at'] + 60
        for fx_time in [now - 901, now + 301]:
            sample = json.loads(json.dumps(result))
            rate = dict(fx, quoted_at=fx_time)
            enriched = enrich_with_fx(sample, rate, now)['data']
            self.assertFalse(enriched['metals']['伦敦金(现货黄金)']['stale'])
            self.assertTrue(enriched['exchange_rates']['USD_CNY']['stale'])
            self.assertTrue(enriched['metals']['黄金_9999']['stale'])
            self.assertEqual(enriched['metals']['黄金_9999']['fx_quoted_at'], fx_time)
            self.assertEqual(enriched['calculated_at'], now)

    def test_fx_failure_keeps_london_without_fake_reference_or_cached_rate(self):
        with patch('collectors.gold.httpx.get', side_effect=[minute_response(), minute_response('XAG'), failed_response()]):
            result = GoldCollector().safe_collect()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['data']['metals']['伦敦金(现货黄金)']['sell_price'], 3966.64)
        self.assertNotIn('sell_price', result['data']['metals']['黄金_9999'])
        self.assertTrue(result['data']['metals']['黄金_9999']['estimated'])
        self.assertIsNone(result['data']['exchange_rates']['USD_CNY']['rate'])
        self.assertIn('503', result['data']['exchange_rates']['USD_CNY']['error'])
        self.assertTrue(result['data']['partial'])

    def test_london_failure_keeps_fx_but_neither_fx_nor_silver_invent_gold(self):
        for rate_response, expected in [(fx_response(), 'ok'), (failed_response(), 'error')]:
            with patch('collectors.gold.httpx.get', side_effect=[failed_response(), minute_response('XAG'), rate_response]):
                result = GoldCollector().safe_collect()
            self.assertEqual(result['status'], expected)
            self.assertNotIn('sell_price', result['data']['metals']['黄金_9999'])
            self.assertNotIn('sell_price', result['data']['metals']['伦敦金(现货黄金)'])
            self.assertEqual(result['data']['metals']['白银价格']['sell_price'], 51.42)

    def test_invalid_derivation_does_not_discard_other_available_values(self):
        result = {'data': {'metals': {'伦敦金(现货黄金)': parse_sina_minutes(minute_fixture('1e308'), 'XAU')}}}
        enriched = enrich_with_fx(result, parse_sina_fx(fx_fixture('1e308')), 1)
        self.assertEqual(enriched['status'], 'ok')
        self.assertNotIn('sell_price', enriched['data']['metals']['黄金_9999'])
        json.dumps(enriched, allow_nan=False)

    def test_quote_403_retry_is_bounded_and_still_fetches_fx(self):
        accepted = httpx.Response(200, content=fixture().encode('gb18030'), request=httpx.Request('GET', GOLD_API_URL))
        with patch('collectors.gold.httpx.get', side_effect=[failed_response(403), accepted, fx_response()]) as get:
            result = GoldCollector({'source': 'quote'}).safe_collect()
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(get.call_count, 3)
        retry = urlsplit(get.call_args_list[1].args[0])
        self.assertEqual((retry.scheme, retry.hostname, retry.path), ('https', 'hq.sinajs.cn', '/'))
        self.assertEqual(parse_qs(retry.query)['list'], ['hf_XAU,gds_AU9999,hf_XAG'])
        self.assertTrue(parse_qs(retry.query)['rn'][0].isdigit())
        with patch('collectors.gold.httpx.get', return_value=failed_response(403)) as get:
            result = GoldCollector({'source': 'quote'}).safe_collect()
        self.assertEqual(get.call_count, 3)
        self.assertEqual(result['status'], 'error')
        self.assertIn('403', result['data']['metals']['伦敦金(现货黄金)']['error'])
        self.assertIn('--diagnose-gold', result['error'])

    def test_custom_url_is_not_rewritten_and_private_token_not_in_error(self):
        url = 'https://example.test/sina-proxy?token=local-test'
        with patch('collectors.gold.httpx.get', return_value=failed_response(403)) as get:
            result = GoldCollector({'api_url': url}).safe_collect()
        self.assertEqual([call.args[0] for call in get.call_args_list], [url, FX_API_URL])
        self.assertNotIn('local-test', json.dumps(result))

    def test_auto_403_cooldown_skips_host_then_recovers_after_five_minutes(self):
        accepted = httpx.Response(200, content=fixture().encode('gb18030'), request=httpx.Request('GET', GOLD_API_URL))
        collector = GoldCollector({'source': 'auto'})
        responses = [failed_response(403), minute_response(), minute_response('XAG'), fx_response(),
                     minute_response(), minute_response('XAG'), fx_response(), accepted, fx_response()]
        with patch('collectors.gold.time.monotonic', return_value=100) as clock, patch('collectors.gold.httpx.get', side_effect=responses) as get:
            self.assertEqual(collector.safe_collect()['data']['transport'], 'minute')
            clock.return_value = 101
            self.assertEqual(collector.safe_collect()['data']['transport'], 'minute')
            self.assertEqual(get.call_count, 7)
            clock.return_value = 401
            result = collector.safe_collect()
            self.assertEqual(result['data']['transport'], 'quote')
            self.assertTrue(result['data']['metals']['黄金_9999']['estimated'])


if __name__ == '__main__':
    unittest.main()

