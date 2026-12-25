<?php
declare(strict_types=1);
namespace TypechoPlugin\PersonalApiV2\Diary;

final class Rules
{
    public const TIMEZONE = 'Asia/Shanghai';
    public static function today(int $now): string
    {
        return (new \DateTimeImmutable('@' . $now))->setTimezone(new \DateTimeZone(self::TIMEZONE))->format('Y-m-d');
    }
    public static function day($value): string
    {
        if (!is_string($value) || !preg_match('/\A(\d{4})-(\d{2})-(\d{2})\z/D', $value, $p)
            || (int) $p[1] < 1970 || !checkdate((int) $p[2], (int) $p[3], (int) $p[1])) {
            throw new \InvalidArgumentException('date 必须为有效的 YYYY-MM-DD 日期，年份为 1970—9999。');
        }
        return $value;
    }
    public static function range($scope, $period): array
    {
        if (!is_string($period)) { throw new \InvalidArgumentException('查询日期必须为字符串。'); }
        if ($scope === 'day') { return [self::day($period), $period]; }
        if ($scope === 'month' && preg_match('/\A(\d{4})-(\d{2})\z/D', $period, $p)
            && (int) $p[1] >= 1970 && checkdate((int) $p[2], 1, (int) $p[1])) {
            return [$period . '-01', $period . '-31'];
        }
        if ($scope === 'year' && preg_match('/\A\d{4}\z/D', $period) && (int) $period >= 1970) {
            return [$period . '-01-01', $period . '-12-31'];
        }
        throw new \InvalidArgumentException('按日/月/年查询分别输入 YYYY-MM-DD、YYYY-MM、YYYY。');
    }
    public static function content($value): string
    {
        if (!is_string($value) || !preg_match('//u', $value)
            || preg_match('/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/u', $value)) {
            throw new \InvalidArgumentException('content 必须为有效的纯文本。');
        }
        $value = trim(str_replace("\r\n", "\n", $value));
        if (!preg_match('/\A.{1,2000}\z/usD', $value)) {
            throw new \InvalidArgumentException('记录不能为空，最多 2000 个字符。');
        }
        return $value;
    }
}
