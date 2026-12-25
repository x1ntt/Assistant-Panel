<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApi\Attendance;

use RuntimeException;

final class Formatter
{
    public static function text(array $report): string
    {
        $lines = [];
        foreach (self::rows($report) as $row) {
            $lines[] = implode("\t", $row);
        }
        return implode("\n", $lines) . "\n";
    }

    public static function csv(array $report): string
    {
        $stream = fopen('php://memory', 'w+');
        if ($stream === false) {
            throw new RuntimeException('无法生成导出数据');
        }

        $csv = "\xEF\xBB\xBF";
        try {
            foreach (self::rows($report) as $row) {
                rewind($stream);
                if (!ftruncate($stream, 0) || fputcsv($stream, $row, ',', '"', '') === false) {
                    throw new RuntimeException('无法生成导出数据');
                }
                rewind($stream);
                $line = stream_get_contents($stream);
                if ($line === false || substr($line, -1) !== "\n") {
                    throw new RuntimeException('无法生成导出数据');
                }
                // PHP 7.4 无 eol 参数；仅替换记录末尾 LF，保留引号内的内容。
                $csv .= substr($line, 0, -1) . "\r\n";
            }
        } finally {
            fclose($stream);
        }
        return $csv;
    }

    private static function rows(array $report): array
    {
        $rows = [['日期', '签到', '签退', '工时（小时）', '状态']];
        foreach ($report['days'] as $day) {
            $rows[] = [
                $day['day'],
                $day['in_time'],
                $day['out_time'],
                self::hours($day['seconds']),
                $day['status'],
            ];
        }
        $rows[] = ['有效天数', (string) $report['valid_days'], '', '', ''];
        $rows[] = ['总工时（小时）', self::hours($report['total_seconds']), '', '', ''];
        $rows[] = ['平均工时（小时）', self::hours($report['average_seconds']), '', '', ''];
        return $rows;
    }

    private static function hours($seconds): string
    {
        return $seconds === null ? '' : number_format($seconds / 3600, 2, '.', '');
    }
}
