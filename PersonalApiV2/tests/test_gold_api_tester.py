"""Offline parser and comparison checks; never contact public providers."""
import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gold_api_tester as gold


class GoldTesterTests(unittest.TestCase):
    def test_sina_fields_units_and_beijing_timestamp(self):
        fixture = '\n'.join(f'var hq_str_{symbol}="854.80,0,854.36,854.50,871.40,853.30,11:00:00,0,0,0,0,0,2026-11-12,名称";'
                            for symbol in ['hf_XAU', 'gds_AU9999', 'hf_XAG'])
        rows = gold.parse_quotes('sina', 'sina', fixture)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0].symbol, 'gds_AU9999')
        self.assertEqual(rows[0].unit, '人民币/克')
        self.assertEqual(rows[0].prices['最新价'], '854.8')
        self.assertEqual(rows[0].quoted_at.astimezone(timezone.utc).hour, 3)
        with self.assertRaises(ValueError):
            gold.parse_quotes('sina', 'sina', 'var hq_str_hf_XAU="";')

    def test_gold_api_rejects_wrong_currency_missing_time_or_wrong_symbol(self):
        payload = {'symbol': 'XAU', 'name': 'Gold', 'price': 3981.4, 'currency': 'USD', 'updatedAt': '2026-11-12T03:00:01Z'}
        quote = gold.parse_quotes('gold-api', 'XAU', json.dumps(payload))[0]
        self.assertEqual(quote.prices, {'现货参考价': '3981.4'})
        for change in [{'currency': 'CNY'}, {'symbol': 'XAG'}, {'updatedAt': None}, {'price': True}]:
            with self.assertRaises(ValueError):
                gold.parse_quotes('gold-api', 'XAU', json.dumps(dict(payload, **change)))

    def test_standard_bullion_keeps_bid_and_ask_distinct(self):
        payload = {'unit': 'USD per troy ounce', 'updated': '2026-11-12T03:00:11.546Z',
                   'metals': [{'symbol': symbol, 'ask': 3983.07, 'bid': 3976.69} for symbol in ['XAU', 'XAG']]}
        quotes = gold.parse_quotes('standard-bullion', 'spot', json.dumps(payload))
        self.assertEqual(quotes[0].prices, {'商家卖价 ask': '3983.07', '商家买价 bid': '3976.69'})
        payload['metals'] = payload['metals'][:1]
        with self.assertRaises(ValueError):
            gold.parse_quotes('standard-bullion', 'spot', json.dumps(payload))

    def test_fresh_quote_with_unchanged_price_is_not_misreported_as_stuck(self):
        now = datetime(2026, 11, 12, tzinfo=timezone.utc)
        old = gold.Quote('XAU', 'Gold', 'USD', {'最新价': '1'}, now)
        newer = gold.Quote('XAU', 'Gold', 'USD', {'最新价': '1'}, now + timedelta(seconds=30))
        self.assertIn('价格未变化；行情时间推进', gold.compare([newer], [old])[0])
        self.assertIn('行情时间未变化', gold.compare([old], [old])[0])
        self.assertIn('行情时间倒退', gold.compare([old], [newer])[0])

    def test_invalid_prices_and_timezone_free_timestamps_are_rejected(self):
        self.assertEqual(gold.number('1.00'), gold.number(1))
        for value in [None, True, 'NaN', 'Infinity', '-1', 0]:
            with self.assertRaises(ValueError):
                gold.number(value)
        with self.assertRaises(ValueError):
            gold.iso_time('2026-11-12T03:00:01')

    def test_one_failed_provider_does_not_stop_remaining_requests(self):
        with patch.object(gold, 'fetch', side_effect=[None, [], [], []]) as fetch, contextlib.redirect_stdout(io.StringIO()):
            result = gold.run('all', 1, 30, 12, False, object())
        self.assertEqual(result, 1)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], ['sina', 'gold-api', 'gold-api', 'standard-bullion'])


if __name__ == '__main__':
    unittest.main()
