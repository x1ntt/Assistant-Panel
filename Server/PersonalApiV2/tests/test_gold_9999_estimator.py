"""Offline checks for financial conversion and upstream formats; no real HTTP."""
import contextlib
from datetime import datetime, timedelta
from decimal import Decimal
import io
import json
from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gold_9999_estimator as gold


def gold_fixture():
    rows = [['2026-11-12', '3987.690', 'LIFFE', '', '07:00', '3993.900', '0', '0', '3991.737', '2026-11-12 07:00:00'],
            ['15:36', '3957.890', '0', '0', '3980.100', '2026-11-12 15:36:00']]
    return '/*<script>location.href=\'//sina.com\';</script>*/\nvar _gold=(' + json.dumps({'minLine_1d': rows}) + ');'


def fx_fixture():
    return 'var _fx=([{"d":"2026-11-12 15:36:00","o":"6.6000","h":"6.7000","l":"6.5000","c":"6.6694"}]);'


class EstimatorTests(unittest.TestCase):
    def test_decimal_formula_and_rounding_do_not_reverse_exchange_rate(self):
        self.assertEqual(gold.estimate('4000', '7.2'), Decimal('925.94'))
        self.assertEqual(gold.estimate(gold.TROY_OUNCE_GRAMS, '7.2'), Decimal('7.20'))
        self.assertEqual(gold.estimate(gold.TROY_OUNCE_GRAMS, '1.005'), Decimal('1.01'))

    def test_gold_and_fx_units_and_actual_beijing_timestamps(self):
        price, timestamp = gold.parse_gold(gold_fixture())
        rate, fx_timestamp = gold.parse_fx(fx_fixture())
        self.assertEqual(price, Decimal('3957.890'))
        self.assertEqual(rate, Decimal('6.6694'))
        self.assertEqual(timestamp.isoformat(), '2026-11-12T15:36:00+08:00')
        self.assertEqual(fx_timestamp, timestamp)

    def test_full_dates_control_selection_across_midnight(self):
        text = 'var _fx=([{"d":"2026-11-13 00:01:00","c":"7.2"},{"d":"2026-11-12 23:59:00","c":"7.1"}]);'
        self.assertEqual(gold.parse_fx(text)[0], Decimal('7.2'))
        text = gold_fixture().replace('"15:36"', '"00:01"').replace('2026-11-12 15:36:00', '2026-11-13 00:01:00')
        self.assertEqual(gold.parse_gold(text)[1].day, 13)

    def test_invalid_prices_error_payloads_and_javascript_cannot_produce_estimates(self):
        for value in [True, None, 'NaN', 'Infinity', '-1', '0', 'invalid']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                gold.positive_decimal(value)
        for text in ['<html>blocked</html>', 'var _gold=({"minLine_1d":[]});', 'var _gold=({"__ERROR":3});',
                     gold_fixture() + 'alert(1);', gold_fixture().replace('"3957.890"', '"NaN"'),
                     gold_fixture().replace('"15:36"', '"15:35"')]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                gold.parse_gold(text)
        for text in ['var _fx=({"__ERROR":3});', 'var _fx=([]);', fx_fixture().replace('2026-11-12', '2026-02-30'),
                     fx_fixture().replace('"6.6694"', 'false'), fx_fixture() + 'alert(1);']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                gold.parse_fx(text)

    def test_manual_cli_can_run_entirely_offline_and_labels_the_estimate(self):
        output = io.StringIO()
        with patch.object(gold, 'fetch', side_effect=AssertionError('no network')) as fetch, contextlib.redirect_stdout(output):
            self.assertEqual(gold.main(['--gold-price', '4000', '--fx-rate', '7.2', '--json']), 0)
        fetch.assert_not_called()
        result = json.loads(output.getvalue())
        self.assertTrue(result['estimated'])
        self.assertEqual(result['price_cny_per_gram'], '925.94')
        self.assertEqual(result['fx']['pair'], 'USD/CNY')
        self.assertIsNone(result['gold']['quoted_at'])
        self.assertIsNone(result['fx']['quoted_at'])
        self.assertEqual(len(result['warnings']), 2)

    def test_default_cli_fetches_both_sources_but_manual_rate_skips_fx_network(self):
        for flags, bodies, expected in [([], [gold_fixture(), fx_fixture()], [gold.GOLD_URL, gold.FX_URL]),
                                        (['--fx-rate', '7.2'], [gold_fixture()], [gold.GOLD_URL])]:
            with patch.object(gold, 'fetch', side_effect=bodies) as fetch, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(gold.main(flags + ['--json']), 0)
            self.assertEqual([call.args[0] for call in fetch.call_args_list], expected)

    def test_invalid_manual_input_is_rejected_before_any_network_call(self):
        with patch.object(gold, 'fetch') as fetch, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(gold.main(['--fx-rate', '0', '--json']), 1)
        fetch.assert_not_called()
        self.assertFalse(json.loads(output.getvalue())['ok'])

    def test_network_failure_has_no_fabricated_price(self):
        failure = HTTPError(gold.FX_URL, 403, 'Forbidden', {}, None)
        with patch.object(gold, 'fetch', side_effect=[gold_fixture(), failure]), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(gold.main(['--json']), 1)
        result = json.loads(output.getvalue())
        self.assertFalse(result['ok'])
        self.assertNotIn('price_cny_per_gram', result)
        self.assertIn('403', result['error'])

    def test_stale_or_future_source_times_are_reported_separately(self):
        now = datetime(2026, 11, 12, 16, 0, tzinfo=gold.BEIJING)
        result = gold.snapshot((Decimal('4000'), now - timedelta(minutes=30)),
                               (Decimal('7.2'), now), now)
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn('伦敦金', result['warnings'][0])
        self.assertEqual(result['gold']['quoted_at'], '2026-11-12T15:30:00+08:00')
        result = gold.snapshot((Decimal('4000'), now), (Decimal('7.2'), now + timedelta(minutes=10)), now)
        self.assertIn('汇率', result['warnings'][0])

    def test_http_request_keeps_tls_verification_and_reads_gb18030(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return gold_fixture().encode('gb18030')
        context = ssl.create_default_context()
        with patch.object(gold, 'build_opener') as build:
            build.return_value.open.return_value = Response()
            self.assertEqual(gold.fetch(gold.GOLD_URL, 12, True, False, context), gold_fixture())
        handlers = build.call_args.args
        self.assertEqual(handlers[0].proxies, {})
        self.assertEqual(handlers[1]._context.verify_mode, ssl.CERT_REQUIRED)
        request = build.return_value.open.call_args.args[0]
        self.assertNotIn('X-api-key', dict(request.header_items()))
        self.assertEqual(request.get_header('Accept-encoding'), 'identity')


if __name__ == '__main__':
    unittest.main()
