<?php
declare(strict_types=1);
require __DIR__ . '/bootstrap.php';
bootTypecho($argv[1] ?? '');
$db = database($argv[2], $argv[3]);
$input = json_decode(stream_get_contents(STDIN), true, 32, JSON_THROW_ON_ERROR);
$users = new \TypechoPlugin\PersonalApiV2\Core\Users($db);
$sign = new \TypechoPlugin\PersonalApiV2\Sign\Service($db);
for ($i = 0; $i < 20; ++$i) {
    $identity = $users->authenticate($input['key']);
    $sign->punch($identity, 'in', (string) ($input['in'] + $i));
    $sign->punch($identity, 'out', (string) ($input['out'] - $i));
    if (!empty($input['count_usage'])) {
        $response = (new \TypechoPlugin\PersonalApiV2\Core\Api($db))->handle('GET',
            ['group'=>'sign','type'=>'report','year'=>'2026','month'=>'10'], $input['key'], '', '', '203.0.113.123');
        if ($response[0] !== 200) { throw new RuntimeException('Concurrent API read failed'); }
    }
}
echo "worker passed\n";
