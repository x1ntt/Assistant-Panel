<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Sign;

use TypechoPlugin\PersonalApiV2\Core\Database;

final class Service
{
    private Database $db;

    public function __construct(Database $db)
    {
        $this->db = $db;
    }

    public function punch(array $identity, string $type, $value): array
    {
        if (!in_array($type, ['in', 'out'], true)) {
            throw new \InvalidArgumentException('type 必须为 in 或 out。');
        }
        $timestamp = Rules::parseTimestamp($value);
        $day = Rules::dayForTimestamp($timestamp);
        return $this->db->transaction(function () use ($identity, $type, $timestamp, $day): array {
            $this->db->requireUser($identity);
            $uid = (int) $identity['id'];
            $column = $type === 'in' ? 'first_in' : 'last_out';
            $comparison = $type === 'in' ? '<' : '>';
            $table = $this->db->table('sign');
            $date = $this->db->quote($day);
            $now = time();
            $this->db->execute("INSERT INTO {$table} (user_id, day, {$column}, updated_at) "
                . "VALUES ({$uid}, {$date}, {$timestamp}, {$now}) ON CONFLICT(user_id, day) "
                . "DO UPDATE SET {$column} = CASE WHEN {$column} IS NULL "
                . "OR excluded.{$column} {$comparison} {$column} THEN excluded.{$column} ELSE {$column} END, "
                . 'updated_at = excluded.updated_at');
            $report = $this->month($identity, substr($day, 0, 4), substr($day, 5, 2));
            $summary = $report['days'][(int) substr($day, 8, 2) - 1];
            $zone = new \DateTimeZone('Asia/Shanghai');
            $saved = (new \DateTimeImmutable('@' . $summary[$column]))->setTimezone($zone);
            $msg = ($type === 'in' ? '签到时间：' : '签退时间：') . $saved->format('m.d H:i:s')
                . '，当前时间 ' . (new \DateTimeImmutable('now', $zone))->format('H:i:s')
                . '，当月平均工时：' . self::hours($report['average_seconds']);
            if ($type === 'out') {
                $msg .= '，当天工时：' . self::hours($summary['seconds']);
            }
            return ['timezone' => 'Asia/Shanghai', 'msg' => $msg, 'data' => $summary];
        });
    }

    public function month(array $identity, $year, $month): array
    {
        $period = Rules::parseMonth($year, $month);
        $uid = (int) $identity['id'];
        $where = "user_id = {$uid} AND day >= " . $this->db->quote($period['start']);
        if ($period['end'] !== null) {
            $where .= ' AND day < ' . $this->db->quote($period['end']);
        }
        $rows = $this->db->rows('SELECT day, first_in, last_out FROM ' . $this->db->table('sign')
            . " WHERE {$where} ORDER BY day");
        return Rules::monthReport($period, $rows);
    }

    public function correct(array $identity, string $day, ?string $firstIn, ?string $lastOut): void
    {
        Rules::parseMonth(substr($day, 0, 4), substr($day, 5, 2));
        // Parse local date/time strictly; missing values deliberately clear a side.
        $parse = static function (?string $value) use ($day): ?int {
            if ($value === null || $value === '') {
                return null;
            }
            if (preg_match('/\A[0-9]{2}:[0-9]{2}\z/', $value)) {
                $value .= ':00';
            }
            $date = \DateTimeImmutable::createFromFormat('!Y-m-d H:i:s', $day . ' ' . $value,
                new \DateTimeZone('Asia/Shanghai'));
            if ($date === false || $date->format('Y-m-d H:i:s') !== $day . ' ' . $value) {
                throw new \InvalidArgumentException('日期或时间无效，请使用 YYYY-MM-DD 和 HH:mm:ss。');
            }
            return Rules::parseTimestamp((string) $date->getTimestamp());
        };
        $first = $parse($firstIn);
        $last = $parse($lastOut);
        Rules::summarizeDay($day, ['day' => $day, 'first_in' => $first, 'last_out' => $last]);
        $this->db->transaction(function () use ($identity, $day, $first, $last): void {
            $this->db->requireUser($identity);
            $uid = (int) $identity['id'];
            $table = $this->db->table('sign');
            $date = $this->db->quote($day);
            if ($first === null && $last === null) {
                $this->db->execute("DELETE FROM {$table} WHERE user_id = {$uid} AND day = {$date}");
                return;
            }
            $this->db->execute("INSERT INTO {$table} (user_id, day, first_in, last_out, updated_at) VALUES ("
                . implode(', ', [$uid, $date, $this->db->quote($first), $this->db->quote($last), time()])
                . ') ON CONFLICT(user_id, day) DO UPDATE SET first_in = excluded.first_in, '
                . 'last_out = excluded.last_out, updated_at = excluded.updated_at');
        });
    }

    private static function hours($seconds): string
    {
        return $seconds === null ? '暂无' : number_format($seconds / 3600, 2, '.', '') . ' 小时';
    }
}
