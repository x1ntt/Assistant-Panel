<?php
declare(strict_types=1);

require __DIR__ . '/bootstrap.php';
bootTypecho($argv[1] ?? '');

use TypechoPlugin\PersonalApiV2\Core\Api;
use TypechoPlugin\PersonalApiV2\Core\ApiError;
use TypechoPlugin\PersonalApiV2\Core\Input;
use TypechoPlugin\PersonalApiV2\Core\Users;
use TypechoPlugin\PersonalApiV2\Core\Usage;
use TypechoPlugin\PersonalApiV2\Sign\Service as Sign;
use TypechoPlugin\PersonalApiV2\Sign\Rules;
use TypechoPlugin\PersonalApiV2\Sign\Formatter;
use TypechoPlugin\PersonalApiV2\Node\Service as Nodes;
use TypechoPlugin\PersonalApiV2\Node\Demand;

$count = 0;
function check(bool $condition, string $label): void
{
    global $count;
    ++$count;
    if (!$condition) {
        throw new RuntimeException('FAIL: ' . $label);
    }
}
function rejects(callable $action, string $label): void
{
    try {
        $action();
    } catch (InvalidArgumentException | ApiError $e) {
        check(true, $label);
        return;
    }
    check(false, $label);
}
function stamp(string $local): string
{
    return (string) (new DateTimeImmutable($local, new DateTimeZone('Asia/Shanghai')))->getTimestamp();
}

foreach (['', '-1', '01', '1.2', '1e3', ' 1', [], null, '99999999999999999999'] as $value) {
    rejects(static fn() => Rules::parseTimestamp($value), 'invalid timestamp');
}
check(Rules::parseTimestamp('253402271999') === 253402271999, 'max timestamp');
check(Rules::parseMonth('2024', '2')['days'] === 29, 'leap month');
check(Rules::parseMonth('9999', '12')['end'] === null, 'last month');

foreach (['SQLite', 'Pdo_SQLite'] as $adapter) {
    $file = tempnam(sys_get_temp_dir(), 'pav2-test-');
    try {
        $typecho = new \Typecho\Db($adapter, 'test_');
        $typecho->addServer(['file' => $file], \Typecho\Db::READ | \Typecho\Db::WRITE);
        $db = new \TypechoPlugin\PersonalApiV2\Core\Database($typecho);
        foreach ([\Typecho\Db::READ, \Typecho\Db::WRITE] as $op) {
            $wait = $typecho->fetchRow($typecho->query('PRAGMA busy_timeout', $op));
            check((int) $wait['timeout'] === 3000, 'read and write connections both wait for SQLite locks');
        }
        $legacyNodes = $db->table('nodes');
        $db->execute("CREATE TABLE {$legacyNodes} (user_id INTEGER NOT NULL, node_id TEXT NOT NULL, node_name TEXT NOT NULL, "
            . 'version TEXT NOT NULL, collectors_json TEXT NOT NULL, first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL, '
            . 'PRIMARY KEY(user_id,node_id), UNIQUE(user_id,node_name))');
        $db->execute("INSERT INTO {$legacyNodes} VALUES (999,'upgrade-test','upgrade-test','1.0.0','{}',1,1)");
        $db->install();
        $db->install();
        check($db->row("SELECT poll_interval, last_ip FROM {$legacyNodes} WHERE user_id=999")['poll_interval'] == 5, '1.0 schema upgraded preserving node');
        $db->execute("DELETE FROM {$legacyNodes} WHERE user_id=999");
        $users = new Users($db);
        $created = $users->create("测试 ' 用户");
        $other = $users->create('另一用户');
        $a = $users->authenticate($created['key']);
        $b = $users->authenticate($other['key']);
        check(strlen($created['key']) === 64, 'random key');
        check(!str_contains(Input::encode($users->list()), $created['key']), 'list never exposes key');
        check(!str_contains(Input::encode($a), $created['key']), 'database never stores key plaintext');
        rejects(fn() => $users->authenticate(str_repeat('x', 64)), 'invalid key');
        $sign = new Sign($db);
        $in = stamp('2026-10-23 09:00:00');
        $out = stamp('2026-10-23 18:00:00');
        $sign->punch($a, 'out', $out);
        $sign->punch($a, 'in', stamp('2026-10-23 09:30:00'));
        $sign->punch($a, 'in', $in);
        $sign->punch($a, 'in', $in);
        $sign->punch($a, 'out', stamp('2026-10-23 17:00:00'));
        $month = $sign->month($a, '2026', '10');
        check($month['days'][22]['seconds'] === 28800, 'extrema and one hour deduction');
        check($month['valid_days'] === 1 && $month['total_seconds'] === 28800, 'idempotent punch');
        check($sign->month($b, '2026', '10')['valid_days'] === 0, 'sign isolation');
        $sign->correct($a, '2026-10-23', '10:00', '17:00');
        check($sign->month($a, '2026', '10')['total_seconds'] === 21600, 'admin overrides extrema, accepts browser HH:mm');
        $sign->correct($a, '2026-10-23', '', '17:00:00');
        check($sign->month($a, '2026', '10')['days'][22]['status'] === '缺签到', 'clear one side');
        rejects(fn() => $sign->correct($a, '2026-02-30', '', ''), 'reject invalid date');
        rejects(fn() => $sign->correct($a, '2026-10-23', '25:00:00', ''), 'reject invalid time');
        $sign->correct($a, '2026-10-23', '12:00:00', '12:30:00');
        $month = $sign->month($a, '2026', '10');
        check($month['valid_days'] === 1 && $month['total_seconds'] === 0, 'valid zero hour day');
        check(str_starts_with(Formatter::csv($month), "\xEF\xBB\xBF"), 'CSV BOM');
        check(substr_count(Formatter::csv($month), "\r\n") === 35, 'CSV detail plus summary');
        $sign->correct($a, '2026-10-23', '', '');
        check($sign->month($a, '2026', '10')['days'][22]['status'] === '未打卡', 'clear entire day');

        $nodes = new Nodes($db);
        $reg = Input::json('{"node_id":"node-a","node_name":"同名电脑","version":"1.0.0","collectors":{"system":{"interval":2},"gold":{"interval":60}}}');
        $nodes->register($a, $reg);
        $nodes->register($a, $reg);
        $nodes->register($b, $reg);
        $collision = clone $reg;
        $collision->node_id = 'different';
        rejects(fn() => $nodes->register($a, $collision), 'name collision');
        $now = time();
        $entry = ['status' => 'ok', 'data' => (object) ['cpu_percent' => 12.3], 'error' => null, 'collected_at' => $now];
        $report = Input::json(Input::encode(['node_id' => 'node-a', 'collectors' => ['system' => $entry]]));
        $nodes->report($a, $report);
        $result = $nodes->list($a)->{'node-a'};
        check($result['collectors']->system['data']->cpu_percent === 12.3, 'report result');
        check($nodes->list($b)->{'node-a'}['collectors']->system['status'] === 'pending', 'node isolation');
        check($result['collectors']->gold['status'] === 'pending', 'partial reports preserve others');
        $entry['collected_at'] = $now - 60;
        $entry['data']->cpu_percent = 99;
        $nodes->report($a, Input::json(Input::encode(['node_id' => 'node-a', 'collectors' => ['system' => $entry]])));
        check($nodes->list($a)->{'node-a'}['collectors']->system['data']->cpu_percent === 12.3, 'out of order report ignored');
        $entry['collected_at'] = $now + 1000;
        rejects(fn() => $nodes->report($a, Input::json(Input::encode(['node_id' => 'node-a', 'collectors' => ['system' => $entry]]))), 'future skew rejected');
        $gold = ['status' => 'error', 'error' => 'upstream unavailable', 'data' => null, 'collected_at' => $now];
        $nodes->report($a, Input::json(Input::encode(['node_id' => 'node-a', 'collectors' => ['gold' => $gold]])));
        check($nodes->list($a)->{'node-a'}['collectors']->system['status'] === 'ok', 'other collector survives update');
        check($nodes->list($a)->{'node-a'}['collectors']->gold['status'] === 'error', 'error result stored');
        $goldData = ['metals' => ['黄金_9999' => ['sell_price'=>905.47,'estimated'=>true,'price_type'=>'derived',
            'unit'=>'元/克','high_price'=>null,'quoted_at'=>$now-60,'gold_quoted_at'=>$now-30,'fx_quoted_at'=>$now-60],
            '伦敦金(现货黄金)' => ['sell_price'=>3966.64,'unit'=>'美元/盎司','quoted_at'=>$now-30]],
            'exchange_rates' => ['USD_CNY'=>['status'=>'ok','base'=>'USD','quote'=>'CNY','rate'=>7.1,'quoted_at'=>$now-60]],
            'calculated_at'=>$now];
        $reference = ['status'=>'ok','error'=>null,'data'=>$goldData,'collected_at'=>$now];
        $nodes->report($a, Input::json(Input::encode(['node_id'=>'node-a','collectors'=>['gold'=>$reference]])));
        $roundtrip = $nodes->list($a)->{'node-a'}['collectors']->gold;
        check(Input::encode($roundtrip['data']) === Input::encode($goldData), 'derived gold and FX data round trip without schema change');
        check(Input::encode($roundtrip['raw']->data) === Input::encode($goldData), 'raw report retains FX times units and derived marker');
        check($nodes->list($b)->{'node-a'}['collectors']->gold['status'] === 'pending', 'new FX fields remain user isolated');
        $demand = new Demand($db);
        check(Demand::parse(' system, gold,system ') === ['system', 'gold'], 'filter normalized');
        rejects(fn() => Demand::parse(['system']), 'array filter rejected');
        rejects(fn() => Demand::parse('system,,gold'), 'empty ID rejected');
        $demand->renew($a, null, ['system'], 'desktop', '60');
        check(array_keys(get_object_vars($nodes->poll($a, (object) ['node_id' => 'node-a'], '203.0.113.5')['collectors'])) === ['system'], 'only requested collector enabled');
        check($nodes->list($a)->{'node-a'}['ip'] === '203.0.113.5', 'poll records remote IP');
        $demand->renew($a, null, ['gold'], 'mobile', '60');
        check(count(get_object_vars($nodes->poll($a, (object) ['node_id' => 'node-a'])['collectors'])) === 2, 'concurrent client union');
        $demand->renew($a, null, [], 'desktop', '60');
        check(array_keys(get_object_vars($nodes->poll($a, (object) ['node_id' => 'node-a'])['collectors'])) === ['gold'], 'release does not stop other client');
        check(get_object_vars($nodes->poll($b, (object) ['node_id' => 'node-a'])['collectors']) === [], 'subscriptions isolated by user');
        $uid = (int) $a['id'];
        $db->execute('UPDATE ' . $db->table('demands') . ' SET expires_at=0 WHERE user_id=' . $uid);
        check(get_object_vars($nodes->poll($a, (object) ['node_id' => 'node-a'])['collectors']) === [], 'expired demand excluded without cleanup job');
        $filterApi = new Api($db);
        $beforeOverview = $db->rows('SELECT * FROM ' . $db->table('demands') . ' ORDER BY user_id, client_id, scope');
        $overview = $filterApi->handle('GET', ['group'=>'node', 'type'=>'list', 'subscribe'=>'0'], $created['key']);
        check($overview[0] === 200, 'read-only node overview succeeds');
        $overviewNode = json_decode($overview[2], true)['data']['node-a'];
        check(array_keys($overviewNode['capabilities']) === ['system', 'gold'] && $overviewNode['capabilities']['system']['interval'] === 2,
            'overview includes complete registered capabilities and intervals');
        check($beforeOverview === $db->rows('SELECT * FROM ' . $db->table('demands') . ' ORDER BY user_id, client_id, scope'),
            'read-only overview never creates renews or cleans demands');
        check(get_object_vars($nodes->poll($a, (object) ['node_id'=>'node-a'])['collectors']) === [], 'read-only overview does not activate collectors');
        $readonlyFiltered = $filterApi->handle('GET', ['group'=>'node', 'type'=>'detail', 'node_id'=>'node-a', 'collectors'=>'system', 'subscribe'=>'0'], $created['key']);
        $readonlyData = json_decode($readonlyFiltered[2], true)['data'];
        check(array_keys($readonlyData['collectors']) === ['system'] && array_keys($readonlyData['capabilities']) === ['system', 'gold'],
            'data filtering preserves complete capability metadata');
        foreach (['2', 'false', [], 0] as $invalidSubscribe) {
            check($filterApi->handle('GET', ['group'=>'node', 'type'=>'list', 'subscribe'=>$invalidSubscribe], $created['key'])[0] === 400,
                'invalid subscribe parameter rejected');
        }
        $filtered = $filterApi->handle('GET', ['group'=>'node', 'type'=>'detail', 'node_id'=>'node-a', 'collectors'=>'system', 'client_id'=>'filtered'], $created['key']);
        check(array_keys(json_decode($filtered[2], true)['data']['collectors']) === ['system'], 'URL filter returns exact collector set');
        check($filterApi->handle('GET', ['group'=>'node', 'type'=>'list', 'ttl'=>'0'], $created['key'])[0] === 400, 'invalid TTL rejected');
        $demand->renew($a, 'node-a', null, 'all-features', '60');
        $filterApi->handle('GET', ['group'=>'node', 'type'=>'detail', 'node_id'=>'node-a', 'subscribe'=>'0', 'collectors'=>'', 'client_id'=>'all-features'], $created['key']);
        check(count(get_object_vars($nodes->poll($a, (object) ['node_id' => 'node-a'])['collectors'])) === 2, 'read-only empty filter preserves the existing all-feature subscription');
        $combined = Input::json(Input::encode(['node_id'=>'node-a', 'collectors'=>['system'=>['status'=>'ok','data'=>42,'error'=>null,'collected_at'=>$now], 'gold'=>$gold]]));
        $nodes->report($a, $combined, '203.0.113.6');
        check($nodes->list($a)->{'node-a'}['last_report_at'] !== null && $nodes->list($a)->{'node-a'}['ip'] === '203.0.113.6', 'combined report records contact and report time');
        $reg->collectors = new stdClass();
        $nodes->register($a, $reg);
        check($nodes->list($a)->{'node-a'}['activity'] === 'disabled', 'all collectors disabled');
        check(get_object_vars($nodes->list($a)->{'node-a'}['capabilities']) === [], 'disabled node has empty capability object');
        check((int) $db->row('SELECT count(*) AS n FROM ' . $db->table('snapshots') . ' WHERE user_id=' . (int) $a['id'])['n'] === 0, 'disabled snapshots removed');

        $api = new Api($db);
        $call = fn($method, $query, $key = null, $body = '', $mime = '') => $api->handle($method, $query, $key ?? $created['key'], $body, $mime);
        check($call('GET', ['group' => 'node', 'type' => 'list'])[0] === 200, 'API list');
        check($call('GET', ['group' => 'sign', 'type' => 'in', 'timestamp' => $in])[0] === 405, 'write requires POST');
        check($call('GET', ['group' => 'node', 'type' => 'list', 'key' => 'anything'])[0] === 400, 'URL keys rejected');
        check($call('GET', ['group' => ['node'], 'type' => 'list'])[0] === 404, 'array route rejected');
        check($call('POST', ['group' => 'node', 'type' => 'register'], null, '{}', 'text/plain')[0] === 415, 'JSON content type');
        check($call('POST', ['group' => 'node', 'type' => 'register'], null, '[]', 'application/json')[0] === 400, 'JSON array rejected');
        check($call('GET', ['group' => 'node', 'type' => 'list'], str_repeat('z', 64))[0] === 401, 'auth rejected');
        check($call('HEAD', ['group' => 'node', 'type' => 'list'])[3]['Allow'] === 'GET', 'HEAD disallowed');
        $newKey = $users->rotate((int) $a['id']);
        rejects(fn() => $users->authenticate($created['key']), 'old key revoked');
        rejects(fn() => $nodes->register($a, $reg), 'in-flight old identity cannot write after rotation');
        check($users->authenticate($newKey)['id'] === $a['id'], 'rotation keeps user');
        $users->delete((int) $a['id']);
        rejects(fn() => $sign->punch($users->authenticate($newKey), 'in', $in), 'deleted auth rejected');
        rejects(fn() => $nodes->report($a, $report), 'deleted identity cannot recreate rows');
        foreach (['sign', 'nodes', 'snapshots', 'demands', 'usage', 'diary', 'todo', 'todo_receipts'] as $table) {
            check((int) $db->row('SELECT count(*) AS n FROM ' . $db->table($table) . ' WHERE user_id=' . (int) $a['id'])['n'] === 0, 'cascade delete ' . $table);
        }
        check(count(get_object_vars($nodes->list($b))) === 1, 'delete does not affect other user');
        $next = $users->create('新用户');
        check($next['id'] > (int) $b['id'], 'IDs never reused');
        check($api->handle('GET', ['group' => 'node', 'type' => 'list'], $next['key'])[2] === '{"ok":true,"data":{}}', 'empty nodes stay JSON object');
        $tracked = $users->create('统计用户');
        $trackedIdentity = $users->authenticate($tracked['key']);
        $usage = new Usage($db);
        $ip = '2001:db8::1';
        foreach (Api::METHODS as $group => $routes) {
            foreach ($routes as $type => $method) {
                $query = ['group' => $group, 'type' => $type];
                $body = '';
                if ($group === 'diary') {
                    $today = \TypechoPlugin\PersonalApiV2\Diary\Rules::today(time());
                    $query += ['date' => $today, 'year' => substr($today, 0, 4), 'month' => substr($today, 5, 2)];
                    $body = Input::encode(['id'=>'stats-diary', 'date'=>$today, 'content'=>'统计日记', 'version'=>$type === 'delete' ? 2 : 1]);
                } elseif ($group === 'sign') {
                    $query += ['timestamp' => $in, 'year' => '2026', 'month' => '10'];
                } elseif ($type === 'register') {
                    $body = '{"node_id":"stats-node","node_name":"统计节点","version":"1.2.0","collectors":{"system":{"interval":2}}}';
                } elseif ($type === 'report') {
                    $body = Input::encode(['node_id'=>'stats-node', 'collectors'=>['system'=>['status'=>'ok','data'=>42,'error'=>null,'collected_at'=>time()]]]);
                } elseif ($type === 'poll') {
                    $body = '{"node_id":"stats-node"}';
                } else { $query['node_id'] = 'stats-node'; }
                for ($j = 0; $j < 2; ++$j) {
                    if ($group === 'todo' && $type === 'commit') {
                        $body = Input::encode(['listId'=>$listId, 'version'=>$j, 'token'=>'stats'.$j, 'items'=>[]]);
                    }
                    $reply = $api->handle($method, $query, $tracked['key'], $body, 'application/json', $j === 0 ? $ip : '2001:0db8:0000:0000:0000:0000:0000:0001');
                    check($reply[0] === 200, "counted {$group}/{$type} succeeds");
                    if ($group === 'todo' && $type === 'snapshot') {
                        $listId = json_decode($reply[2], true)['data']['listId'];
                    }
                }
            }
        }
        $stats = $usage->list($tracked['id']);
        check(count($stats) === 1 && $stats[0]['ip'] === $ip, 'IPv6 addresses normalized');
        check($stats[0]['request_count'] === 32 && count($stats[0]['endpoints']) === 16, 'all sixteen APIs counted once per request');
        foreach ($stats[0]['endpoints'] as $item) { check($item['request_count'] === 2, 'per-endpoint count'); }
        check($stats[0]['error_count'] === 0 && $stats[0]['last_requested_at'] >= time() - 5, 'last request and success totals');
        $api->handle('GET', ['group'=>'sign', 'type'=>'report', 'year'=>'invalid', 'month'=>'10'], $tracked['key'], '', '', '192.0.2.8');
        $api->handle('HEAD', ['group'=>'node', 'type'=>'list'], $tracked['key'], '', '', '192.0.2.8');
        $failed = array_values(array_filter($usage->list($tracked['id']), static fn($row) => $row['ip'] === '192.0.2.8'))[0];
        check($failed['request_count'] === 2 && $failed['error_count'] === 2, 'failed arguments and HEAD counted');
        check($usage->list($b['id']) === [], 'usage isolated between users');
        $api->handle('GET', ['group'=>'node', 'type'=>'list'], 'invalid', '', '', '192.0.2.9');
        $api->handle('GET', ['group'=>'node', 'type'=>$tracked['key']], $tracked['key'], '', '', $ip);
        $api->handle('POST', ['group'=>'node', 'type'=>'report'], $tracked['key'], str_repeat('x', 524289), '', '192.0.2.9');
        check($usage->list(0) !== [], 'unauthenticated and oversized requests recorded separately');
        check(!str_contains(Input::encode($usage->list($tracked['id'])), $tracked['key']), 'no raw URL key or arbitrary endpoint values stored');
        $oldTotal = array_sum(array_column($usage->list($tracked['id']), 'request_count'));
        $rotated = $users->rotate($tracked['id']);
        $api->handle('GET', ['group'=>'node','type'=>'list'], $rotated, '', '', $ip);
        check(array_sum(array_column($usage->list($tracked['id']), 'request_count')) === $oldTotal + 1, 'key rotation preserves usage');
        $users->delete($tracked['id']);
        check($usage->list($tracked['id']) === [], 'delete removes usage');
        rejects(fn() => $usage->record($trackedIdentity, $ip, 'GET', ['group'=>'node','type'=>'list'], 200), 'late accounting cannot recreate deleted user statistics');
        echo $adapter . " passed\n";
    } finally {
        // SQLite handles may remain open on Windows; OS removes temporary test files
        // after this process in the Python runner. No production paths are involved.
        unset($api, $nodes, $sign, $users, $db);
        @unlink($file);
    }
}
echo "PASS {$count} assertions\n";
