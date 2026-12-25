<?php

namespace TypechoPlugin\PersonalApi\Attendance;

use Typecho\Db;

class Repository
{
    private Db $db;
    private string $table;

    public function __construct(Db $db)
    {
        $this->db = $db;
        // Identifiers and values need different quoting rules.
        $this->table = '"' . str_replace('"', '""', $db->getPrefix() . 'personal_api_attendance') . '"';
    }

    public function checkEnvironment(): void
    {
        if (PHP_INT_SIZE < 8
            || !in_array($this->db->getAdapterName(), ['SQLite', 'Pdo_SQLite', 'Pdo\\SQLite'], true)
            || version_compare($this->db->getVersion(Db::WRITE), '3.24.0', '<')) {
            throw new \RuntimeException('需要 64 位 PHP 和 SQLite >= 3.24。');
        }
    }

    public function createTable(): void
    {
        $this->db->query(
            "CREATE TABLE IF NOT EXISTS {$this->table} ("
            . 'day TEXT PRIMARY KEY NOT NULL, first_in INTEGER NULL, last_out INTEGER NULL)',
            Db::WRITE
        );
    }

    public function punch(string $day, string $type, int $timestamp): array
    {
        if (!in_array($type, ['in', 'out'], true)) {
            throw new \InvalidArgumentException('type 必须为 in 或 out。');
        }
        $column = $type === 'in' ? 'first_in' : 'last_out';
        $comparison = $type === 'in' ? '<' : '>';
        $date = $this->quote($day);
        // Single atomic merge: never overwrite the opposite punch or lose concurrent extrema.
        $sql = "INSERT INTO {$this->table} (day, {$column}) VALUES ({$date}, {$timestamp}) "
            . "ON CONFLICT(day) DO UPDATE SET {$column} = CASE "
            . "WHEN {$column} IS NULL OR excluded.{$column} {$comparison} {$column} "
            . "THEN excluded.{$column} ELSE {$column} END";
        $this->db->query($sql, Db::WRITE);
        $row = $this->db->fetchRow($this->db->query(
            "SELECT day, first_in, last_out FROM {$this->table} WHERE day = {$date}", Db::WRITE
        ));
        if ($row === null) {
            throw new \RuntimeException('无法读取已提交的打卡。');
        }
        return $row;
    }

    public function month(array $period): array
    {
        $where = 'day >= ' . $this->quote($period['start']);
        if ($period['end'] !== null) {
            $where .= ' AND day < ' . $this->quote($period['end']);
        }
        return $this->db->fetchAll($this->db->query(
            "SELECT day, first_in, last_out FROM {$this->table} WHERE {$where} ORDER BY day", Db::WRITE
        ));
    }

    private function quote(string $value): string
    {
        // PDO quoteValue depends on its connected PDO object, even before a query.
        $this->db->selectDb(Db::WRITE);
        return $this->db->getAdapter()->quoteValue($value);
    }
}
