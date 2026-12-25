<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Node;

use TypechoPlugin\PersonalApiV2\Core\ApiError;
use TypechoPlugin\PersonalApiV2\Core\Database;
use TypechoPlugin\PersonalApiV2\Core\Input;

final class Service
{
    private Database $db;

    public function __construct(Database $db)
    {
        $this->db = $db;
    }

    public function register(array $identity, \stdClass $body, string $ip = ''): array
    {
        $id = Input::id($body->node_id ?? null, 'node_id');
        $name = Input::text($body->node_name ?? null, 'node_name');
        $version = Input::text($body->version ?? null, 'version', 32);
        $poll = Input::integer($body->poll_interval ?? 5, 'poll_interval', 1, 60);
        $ip = filter_var($ip, FILTER_VALIDATE_IP) ? $ip : null;
        $collectors = $body->collectors ?? null;
        if (!$collectors instanceof \stdClass || count(get_object_vars($collectors)) > 32) {
            throw new \InvalidArgumentException('collectors 必须是最多 32 项的 JSON 对象。');
        }
        $clean = new \stdClass();
        foreach ($collectors as $cid => $settings) {
            Input::id($cid, 'collector_id');
            if (!$settings instanceof \stdClass) {
                throw new \InvalidArgumentException('采集能力必须是包含 interval 的对象。');
            }
            $clean->{$cid} = ['interval' => Input::integer($settings->interval ?? null, 'interval', 1, 86400)];
        }
        return $this->db->transaction(function () use ($identity, $id, $name, $version, $clean, $poll, $ip): array {
            $this->db->requireUser($identity);
            $uid = (int) $identity['id'];
            $table = $this->db->table('nodes');
            $node = $this->db->quote($id);
            $collision = $this->db->row("SELECT node_id FROM {$table} WHERE user_id = {$uid} AND node_name = "
                . $this->db->quote($name) . " AND node_id <> {$node}");
            if ($collision !== null) {
                throw new ApiError(409, 'node_name_conflict', '此 Key 下已存在同名节点，请修改 node_name。');
            }
            $now = time();
            $this->db->execute("INSERT INTO {$table} (user_id, node_id, node_name, version, collectors_json, "
                . 'first_seen, last_seen, last_ip, poll_interval) VALUES (' . implode(', ', [$uid, $node, $this->db->quote($name),
                    $this->db->quote($version), $this->db->quote(Input::encode($clean)), $now, $now, $this->db->quote($ip), $poll])
                . ') ON CONFLICT(user_id, node_id) DO UPDATE SET node_name = excluded.node_name, '
                . 'version = excluded.version, collectors_json = excluded.collectors_json, last_seen = excluded.last_seen, '
                . 'last_ip = COALESCE(excluded.last_ip, last_ip), poll_interval = excluded.poll_interval');
            // A disabled/removed collector must not remain visible as an active result.
            $snapshots = $this->db->table('snapshots');
            $keep = array_map([$this->db, 'quote'], array_keys(get_object_vars($clean)));
            $this->db->execute("DELETE FROM {$snapshots} WHERE user_id = {$uid} AND node_id = {$node}"
                . ($keep ? ' AND collector_id NOT IN (' . implode(', ', $keep) . ')' : ''));
            return ['node_id' => $id, 'registered' => true, 'collectors' => (new Demand($this->db))->plan($uid, $id, $clean)];
        });
    }

    public function report(array $identity, \stdClass $body, string $ip = ''): array
    {
        $id = Input::id($body->node_id ?? null, 'node_id');
        $entries = $body->collectors ?? null;
        if (!$entries instanceof \stdClass || count(get_object_vars($entries)) < 1
            || count(get_object_vars($entries)) > 32) {
            throw new \InvalidArgumentException('collectors 必须是包含 1—32 项的 JSON 对象。');
        }
        $now = time();
        foreach ($entries as $cid => $entry) {
            Input::id($cid, 'collector_id');
            if (!$entry instanceof \stdClass || !in_array($entry->status ?? null, ['ok', 'error'], true)
                || !property_exists($entry, 'data') || !property_exists($entry, 'error')) {
                throw new \InvalidArgumentException('采集结果必须包含 status、data、error 和 collected_at。');
            }
            if ($entry->error !== null && (!is_string($entry->error) || strlen($entry->error) > 2048)) {
                throw new \InvalidArgumentException('error 必须为 null 或最多 2048 字节的字符串。');
            }
            if ($entry->status === 'ok' && $entry->error !== null) {
                throw new \InvalidArgumentException('成功结果的 error 必须为 null。');
            }
            Input::integer($entry->collected_at ?? null, 'collected_at', 0, $now + 300);
        }
        return $this->db->transaction(function () use ($identity, $id, $entries, $now, $ip): array {
            $this->db->requireUser($identity);
            $uid = (int) $identity['id'];
            $node = $this->db->quote($id);
            $nodes = $this->db->table('nodes');
            $registered = $this->db->row("SELECT collectors_json FROM {$nodes} WHERE user_id = {$uid} AND node_id = {$node}");
            if ($registered === null) {
                throw new ApiError(404, 'node_not_registered', '节点未注册，请先调用 register。');
            }
            $capabilities = json_decode($registered['collectors_json']);
            $snapshots = $this->db->table('snapshots');
            foreach ($entries as $cid => $entry) {
                if (!property_exists($capabilities, $cid)) {
                    throw new ApiError(409, 'collector_not_registered', '此采集功能未启用，请重新注册节点。');
                }
                $this->db->execute("INSERT INTO {$snapshots} (user_id, node_id, collector_id, collected_at, received_at, entry_json) "
                    . 'VALUES (' . implode(', ', [$uid, $node, $this->db->quote($cid), $entry->collected_at, $now,
                        $this->db->quote(Input::encode($entry))]) . ') ON CONFLICT(user_id, node_id, collector_id) '
                    . 'DO UPDATE SET collected_at = excluded.collected_at, received_at = excluded.received_at, '
                    . 'entry_json = excluded.entry_json WHERE excluded.collected_at >= collected_at');
            }
            $ipSql = filter_var($ip, FILTER_VALIDATE_IP) ? ', last_ip = ' . $this->db->quote($ip) : '';
            $this->db->execute("UPDATE {$nodes} SET last_seen = {$now}, last_report_at = {$now}{$ipSql} WHERE user_id = {$uid} AND node_id = {$node}");
            return ['node_id' => $id, 'received_at' => $now, 'collectors' => (new Demand($this->db))->plan($uid, $id, $capabilities)];
        });
    }

    public function poll(array $identity, \stdClass $body, string $ip = ''): array
    {
        $id = Input::id($body->node_id ?? null, 'node_id');
        return $this->db->transaction(function () use ($identity, $id, $ip): array {
            $this->db->requireUser($identity);
            $uid = (int) $identity['id'];
            $table = $this->db->table('nodes');
            $where = "user_id = {$uid} AND node_id = " . $this->db->quote($id);
            $node = $this->db->row("SELECT collectors_json FROM {$table} WHERE {$where}");
            if ($node === null) { throw new ApiError(404, 'node_not_registered', '节点未注册。'); }
            $ipSql = filter_var($ip, FILTER_VALIDATE_IP) ? ', last_ip = ' . $this->db->quote($ip) : '';
            $this->db->execute("UPDATE {$table} SET last_seen = " . time() . $ipSql . " WHERE {$where}");
            return ['node_id' => $id, 'collectors' => (new Demand($this->db))->plan($uid, $id, json_decode($node['collectors_json']))];
        });
    }

    public function list(array $identity, ?string $nodeId = null, ?array $filter = null): \stdClass
    {
        $uid = (int) $identity['id'];
        $where = "user_id = {$uid}";
        if ($nodeId !== null) {
            Input::id($nodeId, 'node_id');
            $where .= ' AND node_id = ' . $this->db->quote($nodeId);
        }
        // Two bounded-by-user queries, rather than one query for every node.
        $rows = $this->db->rows('SELECT * FROM ' . $this->db->table('nodes') . " WHERE {$where} ORDER BY node_name");
        if ($nodeId !== null && !$rows) {
            throw new ApiError(404, 'node_not_found', '节点不存在。');
        }
        $samples = [];
        foreach ($this->db->rows('SELECT * FROM ' . $this->db->table('snapshots') . " WHERE {$where}") as $sample) {
            $samples[$sample['node_id']][$sample['collector_id']] = $sample;
        }
        $result = new \stdClass();
        $now = time();
        foreach ($rows as $row) {
            $capabilities = json_decode($row['collectors_json']);
            $collectors = new \stdClass();
            $intervals = [];
            $plan = (new Demand($this->db))->plan($uid, $row['node_id'], $capabilities);
            foreach ($capabilities as $cid => $settings) {
                if ($filter !== null && !in_array($cid, $filter, true)) { continue; }
                $interval = (int) $settings->interval;
                $intervals[] = $interval;
                $maxAge = max(15, 3 * $interval);
                $sample = $samples[$row['node_id']][$cid] ?? null;
                $entry = $sample === null ? null : json_decode($sample['entry_json']);
                $collectors->{$cid} = [
                    'interval' => $interval, 'max_age' => $maxAge,
                    'status' => $entry->status ?? 'pending', 'data' => $entry->data ?? null,
                    'error' => $entry->error ?? null,
                    'collected_at' => $sample === null ? null : (int) $sample['collected_at'],
                    'received_at' => $sample === null ? null : (int) $sample['received_at'],
                    'stale' => $sample === null || $now - (int) $sample['received_at'] > $maxAge
                        || $now - (int) $sample['collected_at'] > $maxAge,
                    'raw' => $entry,
                    'subscribed' => property_exists($plan, $cid),
                ];
            }
            $lastSeen = (int) $row['last_seen'];
            $result->{$row['node_id']} = [
                'node_id' => $row['node_id'], 'node_name' => $row['node_name'], 'version' => $row['version'],
                'first_seen' => (int) $row['first_seen'], 'last_seen' => $lastSeen,
                'last_report_at' => $row['last_report_at'] === null ? null : (int) $row['last_report_at'],
                'ip' => $row['last_ip'], 'poll_interval' => (int) $row['poll_interval'],
                'activity' => !get_object_vars($capabilities) ? 'disabled' : ($now - $lastSeen <= max(15, (int) $row['poll_interval'] * 3) ? 'active' : 'stale'),
                // Registered/enabled capabilities are metadata, independent of the data filter or active demand.
                'capabilities' => $capabilities,
                'collectors' => $collectors,
            ];
        }
        return $result;
    }
}
