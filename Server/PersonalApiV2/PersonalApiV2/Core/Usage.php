<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Core;

final class Usage
{
    private Database $db;

    public function __construct(Database $db) { $this->db = $db; }

    public function record(?array $identity, string $ip, string $method, array $query, int $status): void
    {
        $ip = filter_var($ip, FILTER_VALIDATE_IP) ? inet_ntop(inet_pton($ip)) : 'unknown';
        $method = in_array($method, ['GET', 'POST', 'HEAD', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'], true) ? $method : 'OTHER';
        $group = $query['group'] ?? null;
        $type = $query['type'] ?? null;
        $endpoint = is_string($group) && is_string($type) && isset(Api::METHODS[$group][$type])
            ? $group . '/' . $type : 'unknown';
        // Analytics must not turn a completed business request into a failure, or
        // double the latency of a database-busy response. No URL/key/body is stored.
        $this->db->execute('PRAGMA busy_timeout = 100');
        try {
            $this->db->transaction(function () use ($identity, $ip, $method, $endpoint, $status): void {
                $uid = $identity === null ? 0 : (int) $identity['id'];
                if ($uid !== 0) {
                    // Deleted users must not be resurrected by late accounting.
                    $this->db->requireUser(['id' => $uid]);
                }
                $table = $this->db->table('usage');
                $this->db->execute("INSERT INTO {$table} (user_id, ip, method, endpoint, request_count, error_count, last_requested_at) VALUES ("
                    . implode(', ', [$uid, $this->db->quote($ip), $this->db->quote($method), $this->db->quote($endpoint),
                        1, $status >= 400 ? 1 : 0, time()])
                    . ') ON CONFLICT(user_id, ip, method, endpoint) DO UPDATE SET '
                    . 'request_count = request_count + 1, error_count = error_count + excluded.error_count, '
                    . 'last_requested_at = MAX(last_requested_at, excluded.last_requested_at)');
            });
        } finally {
            $this->db->execute('PRAGMA busy_timeout = 3000');
        }
    }

    /** One IP row with per-method/per-endpoint counters, scoped to one user. */
    public function list(int $uid): array
    {
        $rows = $this->db->rows('SELECT * FROM ' . $this->db->table('usage') . " WHERE user_id = {$uid} ORDER BY method, endpoint");
        $ips = [];
        foreach ($rows as $row) {
            $ip = $row['ip'];
            if (!isset($ips[$ip])) {
                $ips[$ip] = ['ip' => $ip, 'request_count' => 0, 'error_count' => 0,
                    'last_requested_at' => 0, 'endpoints' => []];
            }
            $ips[$ip]['request_count'] += (int) $row['request_count'];
            $ips[$ip]['error_count'] += (int) $row['error_count'];
            $ips[$ip]['last_requested_at'] = max($ips[$ip]['last_requested_at'], (int) $row['last_requested_at']);
            $ips[$ip]['endpoints'][] = ['method' => $row['method'], 'endpoint' => $row['endpoint'],
                'request_count' => (int) $row['request_count'], 'error_count' => (int) $row['error_count'],
                'last_requested_at' => (int) $row['last_requested_at']];
        }
        $result = array_values($ips);
        usort($result, static fn($a, $b) => [$b['last_requested_at'], $a['ip']] <=> [$a['last_requested_at'], $b['ip']]);
        return $result;
    }
}
