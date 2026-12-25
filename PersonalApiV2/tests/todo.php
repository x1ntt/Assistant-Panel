<?php
declare(strict_types=1);
require __DIR__ . '/bootstrap.php';
bootTypecho($argv[1] ?? '');
use TypechoPlugin\PersonalApiV2\Core\{Users, Api, Input};
foreach (['SQLite', 'Pdo_SQLite'] as $adapter) {
    $file = tempnam(sys_get_temp_dir(), 'todo-');
    try {
        $db = database($adapter, $file);
        $db->install();
        $db->install();
        $users = new Users($db);
        $a = $users->create('A')['key'];
        $b = $users->create('B')['key'];
        $api = new Api($db);
        $call = function ($key, $body = null, $expected = 200) use ($api) {
            [$status, , $json] = $api->handle($body ? 'POST' : 'GET', ['group'=>'todo',
                'type'=>$body ? 'commit' : 'snapshot', 'token'=>'t1'], $key,
                $body ? Input::encode($body) : '', 'application/json');
            if ($status !== $expected) { throw new RuntimeException($json); }
            return json_decode($json, true)['data'] ?? null;
        };
        $list = $call($a);
        $item = ['id'=>'_1', 'parentId'=>null, 'text'=>"test ' 中文", 'completed'=>false,
            'position'=>0, 'createdAt'=>1, 'updatedAt'=>1, 'deletedAt'=>null];
        $body = ['listId'=>$list['listId'], 'version'=>0, 'token'=>'t1', 'items'=>[$item]];
        $call($a, $body);
        $call($a, $body, 409);
        $call($b, $body, 409);
        $saved = $call($a);
        if ($saved['accepted'] !== 1 || $saved['items'] !== [$item] || $call($b)['items']) {
            throw new RuntimeException('receipt or isolation failure');
        }
        $body['version'] = 1;
        $body['token'] = 't2';
        $body['items'] = [];
        $call($a, $body, 400);
        $body['items'] = [$item, $item];
        $call($a, $body, 400);
        $body['items'] = [array_replace($item, ['parentId'=>'bad'])];
        $call($a, $body, 400);
        $body['items'] = [array_replace($item, ['deletedAt'=>1])];
        $call($a, $body);
        $body['items'] = [$item];
        $body['version'] = 2;
        $body['token'] = 't3';
        $call($a, $body, 400);
        $body = ['listId'=>$call($b)['listId'], 'version'=>0, 'token'=>'t1', 'items'=>[$item + ['collapsed'=>1]]];
        $call($b, $body, 400);
        $body['items'][0]['collapsed'] = true;
        $call($b, $body);
        if ($call($b)['items'] !== $body['items']) { throw new RuntimeException('collapse lost'); }
        $users->delete((int)$users->authenticate($a)['id']);
        $call($a, null, 401);
        echo "$adapter Todo passed\n";
    } finally { @unlink($file); }
}
