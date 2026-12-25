<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApi\Attendance;

use DateTimeImmutable;
use DateTimeZone;
use InvalidArgumentException;

final class Service
{
    // 9999-12-31 23:59:59 Asia/Shanghai，必须运行于 64 位 PHP。
    private const MAX_TIMESTAMP = 253402271999;

    public static function parseTimestamp($value): int
    {
        if (!is_string($value) || !preg_match('/\A(?:0|[1-9][0-9]*)\z/', $value)) {
            throw new InvalidArgumentException('时间戳必须是非负 Unix 秒字符串');
        }

        $maximum = (string) self::MAX_TIMESTAMP;
        if (strlen($value) > strlen($maximum)
            || (strlen($value) === strlen($maximum) && strcmp($value, $maximum) > 0)) {
            throw new InvalidArgumentException('时间戳超出支持范围，请使用秒而非毫秒');
        }

        return (int) $value;
    }

    public static function parseMonth($year, $month): array
    {
        if (!is_string($year) || !is_string($month)
            || !preg_match('/\A[0-9]{1,4}\z/', $year)
            || !preg_match('/\A[0-9]{1,2}\z/', $month)) {
            throw new InvalidArgumentException('年份和月份必须是十进制整数字符串');
        }

        $year = (int) $year;
        $month = (int) $month;
        if ($year < 1970 || $year > 9999 || $month < 1 || $month > 12) {
            throw new InvalidArgumentException('年份或月份超出支持范围');
        }

        $start = sprintf('%04d-%02d-01', $year, $month);
        $date = self::date($start);

        return [
            'year' => $year,
            'month' => $month,
            'start' => $start,
            'end' => $year === 9999 && $month === 12
                ? null : $date->modify('+1 month')->format('Y-m-d'),
            'days' => (int) $date->format('t'),
        ];
    }

    public static function dayForTimestamp(int $timestamp): string
    {
        return self::instant($timestamp)->format('Y-m-d');
    }

    public static function summarizeDay(string $day, ?array $row): array
    {
        self::date($day);
        if ($row !== null && (!isset($row['day']) || $row['day'] !== $day)) {
            throw new InvalidArgumentException('打卡记录日期不一致');
        }

        $firstIn = self::storedTimestamp($row['first_in'] ?? null);
        $lastOut = self::storedTimestamp($row['last_out'] ?? null);
        foreach ([$firstIn, $lastOut] as $timestamp) {
            if ($timestamp !== null && self::dayForTimestamp($timestamp) !== $day) {
                throw new InvalidArgumentException('打卡时间与记录日期不一致');
            }
        }

        $seconds = null;
        if ($firstIn === null && $lastOut === null) {
            $status = '未打卡';
        } elseif ($firstIn === null) {
            $status = '缺签到';
        } elseif ($lastOut === null) {
            $status = '缺签退';
        } elseif ($lastOut < $firstIn) {
            $status = '时间异常';
        } else {
            $status = '正常';
            $seconds = max($lastOut - $firstIn - 3600, 0);
        }

        return [
            'day' => $day,
            'first_in' => $firstIn,
            'last_out' => $lastOut,
            'in_time' => $firstIn === null ? '' : self::instant($firstIn)->format('H:i:s'),
            'out_time' => $lastOut === null ? '' : self::instant($lastOut)->format('H:i:s'),
            'seconds' => $seconds,
            'status' => $status,
        ];
    }

    public static function monthReport(array $period, array $rows): array
    {
        if (!isset($period['year'], $period['month'])
            || !is_int($period['year']) || !is_int($period['month'])) {
            throw new InvalidArgumentException('月份参数无效');
        }
        $period = self::parseMonth((string) $period['year'], (string) $period['month']);
        $indexed = [];
        foreach ($rows as $row) {
            if (!is_array($row) || !isset($row['day']) || !is_string($row['day'])) {
                throw new InvalidArgumentException('打卡记录格式无效');
            }
            $day = $row['day'];
            self::date($day);
            if ($day < $period['start'] || ($period['end'] !== null && $day >= $period['end'])) {
                throw new InvalidArgumentException('打卡记录不属于指定月份');
            }
            if (isset($indexed[$day])) {
                throw new InvalidArgumentException('同一天存在重复打卡记录');
            }
            $indexed[$day] = $row;
        }

        $days = [];
        $validDays = 0;
        $totalSeconds = 0;
        for ($number = 1; $number <= $period['days']; ++$number) {
            $day = sprintf('%04d-%02d-%02d', $period['year'], $period['month'], $number);
            $summary = self::summarizeDay($day, $indexed[$day] ?? null);
            $days[] = $summary;
            if ($summary['seconds'] !== null) {
                ++$validDays;
                $totalSeconds += $summary['seconds'];
            }
        }

        return [
            'year' => $period['year'],
            'month' => $period['month'],
            'days' => $days,
            'valid_days' => $validDays,
            'total_seconds' => $totalSeconds,
            'average_seconds' => $validDays === 0 ? null : (float) ($totalSeconds / $validDays),
        ];
    }

    private static function storedTimestamp($value): ?int
    {
        if ($value === null) {
            return null;
        }
        if (is_int($value)) {
            $value = (string) $value;
        }
        return self::parseTimestamp($value);
    }

    private static function instant(int $timestamp): DateTimeImmutable
    {
        if ($timestamp < 0 || $timestamp > self::MAX_TIMESTAMP) {
            throw new InvalidArgumentException('时间戳超出支持范围');
        }
        return (new DateTimeImmutable('@' . $timestamp))->setTimezone(new DateTimeZone('Asia/Shanghai'));
    }

    private static function date(string $day): DateTimeImmutable
    {
        if (!preg_match('/\A([0-9]{4})-([0-9]{2})-([0-9]{2})\z/', $day, $parts)
            || !checkdate((int) $parts[2], (int) $parts[3], (int) $parts[1])) {
            throw new InvalidArgumentException('日期格式或范围无效');
        }
        return new DateTimeImmutable($day . ' 00:00:00', new DateTimeZone('Asia/Shanghai'));
    }
}
