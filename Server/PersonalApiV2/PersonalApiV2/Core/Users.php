<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Core;

final class Users
{
    private Database $db;

    public function __construct(Database $db)
    {
        $this->db = $db;
    }

    public function authenticate($key): array
    {
        if (!is_string($key) || !preg_match('/\A[A-Za-z0-9_-]{32,128}\z/D', $key)) {
            throw new ApiError(401, 'invalid_key', '缺少有效的 X-API-Key 请求头。');
        }
        $hash = hash('sha256', $key);
        $row = $this->db->row('SELECT * FROM ' . $this->db->table('users')
            . ' WHERE key_hash = ' . $this->db->quote($hash));
        if ($row === null || !hash_equals($row['key_hash'], $hash)) {
            throw new ApiError(401, 'invalid_key', 'Key 无效。');
        }
        return $row;
    }

    public function list(): array
    {
        return $this->db->rows('SELECT id, label, key_suffix, created_at FROM '
            . $this->db->table('users') . ' ORDER BY id');
    }

    public function create($label): array
    {
        $label = Input::text($label, '用户备注');
        $key = bin2hex(random_bytes(32));
        return $this->db->transaction(function () use ($label, $key): array {
            $this->db->execute('INSERT INTO ' . $this->db->table('users')
                . ' (label, key_hash, key_suffix, created_at) VALUES ('
                . implode(', ', [$this->db->quote($label), $this->db->quote(hash('sha256', $key)),
                    $this->db->quote(substr($key, -8)), (string) time()]) . ')');
            $row = $this->db->row('SELECT last_insert_rowid() AS id');
            return ['id' => (int) $row['id'], 'key' => $key];
        });
    }

    public function rotate(int $id): string
    {
        return $this->db->transaction(function () use ($id): string {
            $this->db->requireUser(['id' => $id]);
            $key = bin2hex(random_bytes(32));
            $this->db->execute('UPDATE ' . $this->db->table('users')
                . ' SET key_hash = ' . $this->db->quote(hash('sha256', $key))
                . ', key_suffix = ' . $this->db->quote(substr($key, -8)) . " WHERE id = {$id}");
            return $key;
        });
    }

    public function delete(int $id): void
    {
        $this->db->transaction(function () use ($id): void {
            $this->db->requireUser(['id' => $id]);
            foreach (['usage', 'demands', 'snapshots', 'nodes', 'sign', 'diary', 'todo', 'todo_receipts'] as $table) {
                $this->db->execute('DELETE FROM ' . $this->db->table($table) . " WHERE user_id = {$id}");
            }
            $this->db->execute('DELETE FROM ' . $this->db->table('users') . " WHERE id = {$id}");
        });
    }
}
