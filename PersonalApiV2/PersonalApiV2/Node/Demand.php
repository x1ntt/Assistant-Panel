<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Node;

use TypechoPlugin\PersonalApiV2\Core\ApiError;
use TypechoPlugin\PersonalApiV2\Core\Database;
use TypechoPlugin\PersonalApiV2\Core\Input;

final class Demand
{
    private Database $db;

    public function __construct(Database $db) { $this->db = $db; }

    /** null = all capabilities; [] = explicitly release this subscription. */
    public static function parse($value): ?array
    {
        if ($value === null) { return null; }
        if (!is_string($value) || strlen($value) > 2100) {
            throw new \InvalidArgumentException('collectors 必须是逗号分隔的功能 ID 字符串。');
        }
        if (trim($value) === '') { return []; }
        $ids = array_values(array_unique(array_map('trim', explode(',', $value))));
        if (count($ids) > 32) { throw new \InvalidArgumentException('最多选择 32 项功能。'); }
        foreach ($ids as $id) { Input::id($id, 'collector_id'); }
        return $ids;
    }

    public function renew(array $identity, ?string $scope, ?array $ids, $client, $ttl): void
    {
        $client = Input::id($client, 'client_id');
        if (!is_string($ttl) || !preg_match('/\A[0-9]{1,3}\z/', $ttl) || (int) $ttl < 5 || (int) $ttl > 300) {
            throw new \InvalidArgumentException('ttl 必须为 5—300 秒。');
        }
        $this->db->transaction(function () use ($identity, $scope, $ids, $client, $ttl): void {
            $this->db->requireUser($identity);
            $uid = (int) $identity['id'];
            if ($scope !== null && $this->db->row('SELECT node_id FROM ' . $this->db->table('nodes')
                . " WHERE user_id = {$uid} AND node_id = " . $this->db->quote($scope)) === null) {
                throw new ApiError(404, 'node_not_found', '节点不存在。');
            }
            $table = $this->db->table('demands');
            $now = time();
            $this->db->execute("DELETE FROM {$table} WHERE user_id = {$uid} AND expires_at <= {$now}");
            $where = "user_id = {$uid} AND client_id = " . $this->db->quote($client)
                . ' AND scope = ' . $this->db->quote($scope ?? '');
            if ($ids === []) {
                $this->db->execute("DELETE FROM {$table} WHERE {$where}");
                return;
            }
            $existing = $this->db->row("SELECT client_id FROM {$table} WHERE {$where}");
            $count = (int) $this->db->row("SELECT count(*) AS n FROM {$table} WHERE user_id = {$uid}")['n'];
            if ($existing === null && $count >= 128) {
                throw new ApiError(429, 'too_many_subscriptions', '活跃订阅已达 128 项，请等待过期或释放不用的订阅。');
            }
            $this->db->execute("INSERT INTO {$table} (user_id, client_id, scope, collectors_json, expires_at) VALUES ("
                . implode(', ', [$uid, $this->db->quote($client), $this->db->quote($scope ?? ''),
                    $this->db->quote(Input::encode($ids)), $now + (int) $ttl])
                . ') ON CONFLICT(user_id, client_id, scope) DO UPDATE SET '
                . 'collectors_json = excluded.collectors_json, expires_at = excluded.expires_at');
        });
    }

    public function plan(int $uid, string $nodeId, \stdClass $capabilities): \stdClass
    {
        $now = time();
        $result = new \stdClass();
        $rows = $this->db->rows('SELECT collectors_json, expires_at FROM ' . $this->db->table('demands')
            . " WHERE user_id = {$uid} AND expires_at > {$now} AND (scope = '' OR scope = " . $this->db->quote($nodeId) . ')');
        foreach ($rows as $row) {
            $ids = json_decode($row['collectors_json'], true);
            foreach ($capabilities as $cid => $settings) {
                if ($ids === null || in_array($cid, $ids, true)) {
                    $remaining = (int) $row['expires_at'] - $now;
                    $result->{$cid} = ['ttl' => max($remaining, $result->{$cid}['ttl'] ?? 0)];
                }
            }
        }
        return $result;
    }
}
