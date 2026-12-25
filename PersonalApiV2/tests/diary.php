<?php
declare(strict_types=1);
require __DIR__ . '/bootstrap.php';
bootTypecho($argv[1] ?? '');
use TypechoPlugin\PersonalApiV2\Core\{Users, Api, ApiError, Input};
use TypechoPlugin\PersonalApiV2\Diary\{Service, Rules};
$checks = 0;
function verify(bool $value, string $message): void {
    global $checks; ++$checks;
    if (!$value) { throw new RuntimeException($message); }
}
function denied(callable $run, ?string $code = null): void {
    try { $run(); } catch (InvalidArgumentException | ApiError $e) {
        verify($code === null || ($e instanceof ApiError && $e->errorCode === $code), 'expected error ' . $code); return;
    }
    throw new RuntimeException('Expected rejection');
}
$clock = static fn(string $value): int => (new DateTimeImmutable($value, new DateTimeZone('Asia/Shanghai')))->getTimestamp();
verify(Rules::today($clock('2026-10-29 00:00:00')) === '2026-10-29', 'Beijing midnight');
verify(Rules::today($clock('2026-10-28 23:59:59')) === '2026-10-28', 'before midnight');
verify(Rules::day('2024-02-29') === '2024-02-29', 'leap date');
foreach (['2026-02-29', '2026-10-1', '1969-12-31', [], null] as $date) { denied(fn() => Rules::day($date)); }
denied(fn() => Rules::range('month', '2026-13'));
denied(fn() => Rules::content(str_repeat('中', 2001)));
verify(Rules::content('  记录  ') === '记录', 'trim content');
foreach (['SQLite', 'Pdo_SQLite'] as $adapter) {
    $file = tempnam(sys_get_temp_dir(), 'diary-test-');
    try {
        $db = database($adapter, $file); $db->install(); $db->install();
        $users = new Users($db); $ka = $users->create('甲'); $kb = $users->create('乙');
        $a = $users->authenticate($ka['key']); $b = $users->authenticate($kb['key']);
        $now = $clock('2026-10-29 23:59:59');
        $service = new Service($db, static function () use (&$now): int { return $now; });
        $entry = (object) ['id' => 'unique-record', 'date' => '2026-10-29', 'content' => '<script>纯文本</script>'];
        $first = $service->create($a, $entry);
        verify($first['total_count'] === 1 && $first['item']['version'] === 1, 'create and total');
        $service->create($a, $entry);
        verify($service->day($a, $entry->date)['count'] === 1, 'retry creates exactly once');
        $service->create($b, $entry);
        verify($service->summary($b)['total_count'] === 1, 'same ID independently scoped');
        denied(fn() => $service->update($a, (object) ['id' => 'absent', 'version' => 1, 'content' => 'x']), 'entry_not_found');
        $edit = (object) ['id' => $entry->id, 'version' => 1, 'content' => '已修改'];
        verify($service->update($a, $edit)['item']['version'] === 2, 'update increments version');
        verify($service->update($a, $edit)['item']['version'] === 2, 'lost update response safe retry');
        verify($service->create($a, $entry)['item']['content'] === '已修改', 'create retry cannot restore original text');
        denied(fn() => $service->update($a, (object) ['id' => $entry->id, 'version' => 1, 'content' => '覆盖']), 'entry_conflict');
        $month = $service->month($a, '2026', '10');
        verify($month['count'] === 1 && $month['days'][0]['preview'] === ['已修改'], 'calendar summary');
        $now++;
        foreach (['create', 'update', 'delete'] as $type) {
            $body = $type === 'create' ? (object) ['id'=>'yesterday', 'date'=>'2026-10-29', 'content'=>'x']
                : (object) ['id'=>$entry->id, 'version'=>2, 'content'=>'x'];
            denied(fn() => $service->{$type}($a, $body), 'day_read_only');
        }
        verify($service->day($a, '2026-10-29')['items'][0]['content'] === '已修改', 'history readable');
        verify($service->adminQuery($a, 'day', '2026-10-29')['count'] === 1, 'admin day');
        verify($service->adminQuery($a, 'month', '2026-10')['count'] === 1, 'admin month');
        verify($service->adminQuery($a, 'year', '2026')['count'] === 1, 'admin year');
        verify($service->adminDelete($a, $entry->id, 2)['total_count'] === 0, 'admin historical delete');
        verify($service->month($a, '2026', '10')['days'] === [], 'deleted day loses calendar dot');
        verify($service->summary($b)['total_count'] === 1, 'admin delete isolated');
        $fresh = (object) ['id'=>'new-day', 'date'=>'2026-10-30', 'content'=>'新的一天'];
        $service->create($a, $fresh);
        verify($service->delete($a, (object) ['id'=>'new-day', 'version'=>1])['total_count'] === 0, 'delete today');
        verify($service->delete($a, (object) ['id'=>'new-day', 'version'=>1])['total_count'] === 0, 'delete retry idempotent');
        denied(fn() => $service->create($a, $fresh), 'entry_conflict');
        for ($i=0; $i<52; ++$i) { $service->create($a, (object) ['id'=>'page-'.$i, 'date'=>'2026-10-30', 'content'=>'条目'.$i]); }
        $page = $service->adminQuery($a, 'year', '2026', 2);
        verify($page['count'] === 52 && count($page['items']) === 2 && $page['total_count'] === 52, 'admin pagination and total');
        $rotated = $users->rotate((int) $a['id']);
        denied(fn() => $service->create($a, (object) ['id'=>'late', 'date'=>'2026-10-30', 'content'=>'x']), 'invalid_key');
        verify($service->summary($users->authenticate($rotated))['total_count'] === 52, 'rotation retains diary');
        $users->delete((int) $a['id']);
        verify((int) $db->row('SELECT COUNT(*) AS n FROM '.$db->table('diary').' WHERE user_id='.(int)$a['id'])['n'] === 0, 'user deletion removes live and tombstone records');
        denied(fn() => $service->adminDelete($a, 'page-0', 1), 'invalid_key');
        $api = new Api($db);
        $today = Rules::today(time());
        $reply = $api->handle('POST', ['group'=>'diary','type'=>'create'], $kb['key'], Input::encode(['id'=>'api-id', 'date'=>$today, 'content'=>'API记录']), 'application/json', '127.0.0.1');
        verify($reply[0] === 200, 'real API dispatch');
        verify($api->handle('GET', ['group'=>'diary','type'=>'create'], $kb['key'])[0] === 405, 'mutation method whitelist');
        verify($api->handle('POST', ['group'=>'diary','type'=>'delete'], $kb['key'], '{}', 'text/plain')[0] === 415, 'JSON required');
        echo $adapter . " diary passed\n";
    } finally { unset($service, $users, $db, $api); @unlink($file); }
}
echo "PASS {$checks} diary assertions\n";
