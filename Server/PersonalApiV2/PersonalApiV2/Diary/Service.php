<?php
declare(strict_types=1);
namespace TypechoPlugin\PersonalApiV2\Diary;

use TypechoPlugin\PersonalApiV2\Core\ApiError;
use TypechoPlugin\PersonalApiV2\Core\Database;
use TypechoPlugin\PersonalApiV2\Core\Input;

final class Service
{
    private Database $db;
    private \Closure $clock;
    public function __construct(Database $db, ?\Closure $clock = null)
    {
        $this->db = $db;
        $this->clock = $clock ?? static fn(): int => time();
    }
    private function meta(array $identity): array
    {
        $now = ($this->clock)();
        $uid = (int) $identity['id'];
        $row = $this->db->row('SELECT COUNT(*) AS count FROM ' . $this->db->table('diary')
            . " WHERE user_id = {$uid} AND deleted_at IS NULL");
        return ['timezone' => Rules::TIMEZONE, 'today' => Rules::today($now), 'server_time' => $now,
            'total_count' => (int) $row['count']];
    }
    private static function item(array $row): array
    {
        return ['id' => $row['entry_id'], 'date' => $row['day'], 'content' => $row['content'],
            'created_at' => (int) $row['created_at'], 'updated_at' => (int) $row['updated_at'], 'version' => (int) $row['version']];
    }
    public function day(array $identity, $date): array
    {
        $date = Rules::day($date);
        $uid = (int) $identity['id'];
        $rows = $this->db->rows('SELECT * FROM ' . $this->db->table('diary')
            . " WHERE user_id = {$uid} AND day = " . $this->db->quote($date)
            . ' AND deleted_at IS NULL ORDER BY created_at, rowid');
        return $this->meta($identity) + ['date' => $date, 'count' => count($rows), 'items' => array_map([self::class, 'item'], $rows)];
    }
    public function month(array $identity, $year, $month): array
    {
        if (!is_string($year) || !preg_match('/\A\d{4}\z/D', $year) || !is_string($month)
            || !preg_match('/\A(?:0?[1-9]|1[0-2])\z/D', $month)) {
            throw new \InvalidArgumentException('year/month 必须为有效年月。');
        }
        $period = sprintf('%04d-%02d', (int) $year, (int) $month);
        [$start, $end] = Rules::range('month', $period);
        $uid = (int) $identity['id'];
        $table = $this->db->table('diary');
        $rows = $this->db->rows("SELECT day, COUNT(*) AS count FROM {$table} WHERE user_id = {$uid} AND day BETWEEN "
            . $this->db->quote($start) . ' AND ' . $this->db->quote($end) . ' AND deleted_at IS NULL GROUP BY day ORDER BY day');
        $days = [];
        $count = 0;
        foreach ($rows as $row) {
            $preview = $this->db->rows("SELECT substr(content, 1, 100) AS content FROM {$table} WHERE user_id = {$uid} AND day = "
                . $this->db->quote($row['day']) . ' AND deleted_at IS NULL ORDER BY created_at, rowid LIMIT 3');
            $days[] = ['date' => $row['day'], 'count' => (int) $row['count'], 'preview' => array_column($preview, 'content')];
            $count += (int) $row['count'];
        }
        return $this->meta($identity) + ['year' => (int) $year, 'month' => (int) $month, 'count' => $count, 'days' => $days];
    }
    public function create(array $identity, \stdClass $json): array
    {
        $id = Input::id($json->id ?? null, 'id');
        $date = Rules::day($json->date ?? null);
        $content = Rules::content($json->content ?? null);
        $hash = hash('sha256', $date . "\0" . $content);
        return $this->db->transaction(function () use ($identity, $id, $date, $content, $hash): array {
            $this->db->requireUser($identity);
            $now = ($this->clock)();
            $this->requireToday($date, $now);
            $existing = $this->find($identity, $id);
            if ($existing !== null) {
                if ($existing['deleted_at'] !== null || !hash_equals($existing['create_hash'], $hash)) {
                    throw new ApiError(409, 'entry_conflict', '记录 ID 已使用，请刷新后重试。');
                }
                return $this->meta($identity) + ['item' => self::item($existing)];
            }
            $uid = (int) $identity['id'];
            $this->db->execute('INSERT INTO ' . $this->db->table('diary')
                . ' (user_id, entry_id, day, content, create_hash, created_at, updated_at, version, deleted_at) VALUES ('
                . implode(', ', [$uid, $this->db->quote($id), $this->db->quote($date), $this->db->quote($content),
                    $this->db->quote($hash), $now, $now, 1, 'NULL']) . ')');
            return $this->meta($identity) + ['item' => self::item($this->find($identity, $id))];
        });
    }
    public function update(array $identity, \stdClass $json): array
    {
        return $this->change($identity, $json, Rules::content($json->content ?? null), false);
    }
    public function delete(array $identity, \stdClass $json): array
    {
        return $this->change($identity, $json, null, false);
    }
    /** Historical deletion is available only through the authenticated administrator panel. */
    public function adminDelete(array $identity, $id, $version): array
    {
        return $this->change($identity, (object) ['id' => $id, 'version' => $version], null, true);
    }
    private function change(array $identity, \stdClass $json, ?string $content, bool $administrator): array
    {
        $id = Input::id($json->id ?? null, 'id');
        $version = Input::integer($json->version ?? null, 'version', 1, 2147483646);
        return $this->db->transaction(function () use ($identity, $id, $version, $content, $administrator): array {
            $this->db->requireUser($identity);
            $row = $this->find($identity, $id);
            if ($row === null) { throw new ApiError(404, 'entry_not_found', '记录不存在或不属于当前用户。'); }
            $now = ($this->clock)();
            if (!$administrator) { $this->requireToday($row['day'], $now); }
            if ($row['deleted_at'] !== null) {
                if ($content === null && (int) $row['version'] === $version + 1) {
                    return $this->meta($identity) + ['deleted_id' => $id];
                }
                throw new ApiError(404, 'entry_not_found', '记录已删除，请刷新。');
            }
            if ((int) $row['version'] !== $version) {
                if ($content !== null && (int) $row['version'] === $version + 1 && $row['content'] === $content) {
                    return $this->meta($identity) + ['item' => self::item($row)];
                }
                throw new ApiError(409, 'entry_conflict', '记录已被其他窗口或客户端修改，请刷新后重试。');
            }
            $uid = (int) $identity['id'];
            $updated = max($now, (int) $row['updated_at']);
            $assignment = $content === null ? "deleted_at = {$now}, content = ''" : 'content = ' . $this->db->quote($content);
            $this->db->execute('UPDATE ' . $this->db->table('diary') . " SET {$assignment}, updated_at = {$updated}, version = version + 1"
                . " WHERE user_id = {$uid} AND entry_id = " . $this->db->quote($id));
            return $this->meta($identity) + ($content === null ? ['deleted_id' => $id]
                : ['item' => self::item($this->find($identity, $id))]);
        });
    }
    private function requireToday(string $date, int $now): void
    {
        if ($date !== Rules::today($now)) {
            throw new ApiError(403, 'day_read_only', '仅可操作北京时间当天的记录；日期已变化，请刷新。');
        }
    }
    private function find(array $identity, string $id): ?array
    {
        $uid = (int) $identity['id'];
        return $this->db->row('SELECT * FROM ' . $this->db->table('diary')
            . " WHERE user_id = {$uid} AND entry_id = " . $this->db->quote($id));
    }
    public function adminQuery(array $identity, $scope, $period, int $page = 1): array
    {
        [$start, $end] = Rules::range($scope, $period);
        if ($page < 1 || $page > 1000000) { throw new \InvalidArgumentException('无效页码。'); }
        $uid = (int) $identity['id'];
        $where = " WHERE user_id = {$uid} AND day BETWEEN " . $this->db->quote($start) . ' AND '
            . $this->db->quote($end) . ' AND deleted_at IS NULL';
        $table = $this->db->table('diary');
        $count = (int) $this->db->row("SELECT COUNT(*) AS count FROM {$table}{$where}")['count'];
        $pages = max(1, (int) ceil($count / 50));
        $page = min($page, $pages);
        $offset = ($page - 1) * 50;
        $rows = $this->db->rows("SELECT * FROM {$table}{$where} ORDER BY day DESC, created_at, rowid LIMIT 50 OFFSET {$offset}");
        return $this->meta($identity) + ['scope' => $scope, 'period' => $period, 'count' => $count,
            'page' => $page, 'pages' => $pages, 'items' => array_map([self::class, 'item'], $rows)];
    }
    public function summary(array $identity): array { return $this->meta($identity); }
}
