<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Core;

use Typecho\Db;

final class Database
{
    private Db $db;

    public function __construct(Db $db)
    {
        $this->db = $db;
        if (PHP_VERSION_ID < 80100 || PHP_INT_SIZE < 8
            || !in_array($db->getAdapterName(), ['SQLite', 'Pdo_SQLite', 'Pdo\\SQLite'], true)
            || version_compare($db->getVersion(Db::WRITE), '3.24.0', '<')) {
            throw new \RuntimeException('需要 64 位 PHP 和 SQLite >= 3.24。');
        }
        $this->execute('PRAGMA busy_timeout = 3000');
        // Typecho has separate connections for reads and writes, even when
        // both use the same SQLite file. Each needs its own busy handler.
        $this->db->query('PRAGMA busy_timeout = 3000', Db::READ);
    }

    public function table(string $name): string
    {
        if (!in_array($name, ['users', 'sign', 'nodes', 'snapshots', 'demands', 'usage', 'diary', 'todo', 'todo_receipts'], true)) {
            throw new \LogicException('未知业务表。');
        }
        return '"' . str_replace('"', '""', $this->db->getPrefix() . 'personal_api_v2_' . $name) . '"';
    }

    public function quote($value): string
    {
        if ($value === null) {
            return 'NULL';
        }
        if (is_int($value)) {
            return (string) $value;
        }
        $this->db->selectDb(Db::WRITE);
        return $this->db->getAdapter()->quoteValue((string) $value);
    }

    public function execute(string $sql)
    {
        return $this->db->query($sql, Db::WRITE);
    }

    public function row(string $sql): ?array
    {
        return $this->db->fetchRow($this->execute($sql));
    }

    public function rows(string $sql): array
    {
        return $this->db->fetchAll($this->execute($sql));
    }

    public function transaction(callable $operation)
    {
        // All parent checks and writes share this lock. Deleting a user cannot leave
        // an in-flight report/punch behind as an orphan, even without SQLite FK mode.
        $this->execute('BEGIN IMMEDIATE');
        try {
            $result = $operation();
            $this->execute('COMMIT');
            return $result;
        } catch (\Throwable $e) {
            try {
                $this->execute('ROLLBACK');
            } catch (\Throwable $ignored) {
            }
            throw $e;
        }
    }

    public function requireUser(array $identity): array
    {
        $id = (int) $identity['id'];
        $row = $this->row('SELECT * FROM ' . $this->table('users') . " WHERE id = {$id}");
        if ($row === null || (isset($identity['key_hash']) && !hash_equals($row['key_hash'], $identity['key_hash']))) {
            throw new ApiError(401, 'invalid_key', 'Key 已失效或用户已删除。');
        }
        return $row;
    }

    public function install(): void
    {
        $this->transaction(function (): void {
            $users = $this->table('users');
            $sign = $this->table('sign');
            $nodes = $this->table('nodes');
            $snapshots = $this->table('snapshots');
            $this->execute("CREATE TABLE IF NOT EXISTS {$users} ("
                . 'id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, '
                . 'key_hash TEXT NOT NULL UNIQUE, key_suffix TEXT NOT NULL, created_at INTEGER NOT NULL)');
            $this->execute("CREATE TABLE IF NOT EXISTS {$sign} ("
                . 'user_id INTEGER NOT NULL, day TEXT NOT NULL, first_in INTEGER NULL, last_out INTEGER NULL, '
                . 'updated_at INTEGER NOT NULL, PRIMARY KEY(user_id, day))');
            $this->execute("CREATE TABLE IF NOT EXISTS {$nodes} ("
                . 'user_id INTEGER NOT NULL, node_id TEXT NOT NULL, node_name TEXT NOT NULL, '
                . 'version TEXT NOT NULL, collectors_json TEXT NOT NULL, first_seen INTEGER NOT NULL, '
                . 'last_seen INTEGER NOT NULL, PRIMARY KEY(user_id, node_id), UNIQUE(user_id, node_name))');
            $this->execute("CREATE TABLE IF NOT EXISTS {$snapshots} ("
                . 'user_id INTEGER NOT NULL, node_id TEXT NOT NULL, collector_id TEXT NOT NULL, '
                . 'collected_at INTEGER NOT NULL, received_at INTEGER NOT NULL, entry_json TEXT NOT NULL, '
                . 'PRIMARY KEY(user_id, node_id, collector_id))');
            // Idempotent 1.0 -> 1.1 upgrade; existing users and samples are retained.
            $columns = array_column($this->rows("PRAGMA table_info({$nodes})"), 'name');
            foreach (['last_ip' => 'TEXT NULL', 'poll_interval' => 'INTEGER NOT NULL DEFAULT 5',
                'last_report_at' => 'INTEGER NULL'] as $column => $definition) {
                if (!in_array($column, $columns, true)) {
                    $this->execute("ALTER TABLE {$nodes} ADD COLUMN {$column} {$definition}");
                }
            }
            $demands = $this->table('demands');
            $this->execute("CREATE TABLE IF NOT EXISTS {$demands} (user_id INTEGER NOT NULL, client_id TEXT NOT NULL, "
                . 'scope TEXT NOT NULL, collectors_json TEXT NOT NULL, expires_at INTEGER NOT NULL, '
                . 'PRIMARY KEY(user_id, client_id, scope))');
            $usage = $this->table('usage');
            $this->execute("CREATE TABLE IF NOT EXISTS {$usage} (user_id INTEGER NOT NULL, ip TEXT NOT NULL, "
                . 'method TEXT NOT NULL, endpoint TEXT NOT NULL, request_count INTEGER NOT NULL, '
                . 'error_count INTEGER NOT NULL, last_requested_at INTEGER NOT NULL, '
                . 'PRIMARY KEY(user_id, ip, method, endpoint))');
            $this->execute('CREATE TABLE IF NOT EXISTS ' . $this->table('todo')
                . ' (user_id INTEGER PRIMARY KEY, list_id TEXT NOT NULL, version INTEGER NOT NULL, items TEXT NOT NULL)');
            $this->execute('CREATE TABLE IF NOT EXISTS ' . $this->table('todo_receipts')
                . ' (user_id INTEGER NOT NULL, token TEXT NOT NULL, version INTEGER NOT NULL, PRIMARY KEY(user_id, token))');
            $diary = $this->table('diary');
            $this->execute("CREATE TABLE IF NOT EXISTS {$diary} (user_id INTEGER NOT NULL, entry_id TEXT NOT NULL, "
                . 'day TEXT NOT NULL, content TEXT NOT NULL, create_hash TEXT NOT NULL, created_at INTEGER NOT NULL, '
                . 'updated_at INTEGER NOT NULL, version INTEGER NOT NULL, deleted_at INTEGER NULL, PRIMARY KEY(user_id, entry_id))');
            $index = '"' . str_replace('"', '""', $this->db->getPrefix() . 'personal_api_v2_diary_day') . '"';
            $this->execute("CREATE INDEX IF NOT EXISTS {$index} ON {$diary} (user_id, day, deleted_at)");
        });
    }

    public static function isBusy(\Throwable $e): bool
    {
        return $e instanceof \Typecho\Db\Exception
            && (in_array((int) $e->getCode(), [5, 6], true)
                || preg_match('/database (?:is |table is )?locked|SQLITE_BUSY|SQLITE_LOCKED/i', $e->getMessage()));
    }
}
