<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Core;

final class Input
{
    public static function text($value, string $field, int $maximum = 80): string
    {
        if (!is_string($value) || $value === '' || strlen($value) > $maximum
            || !preg_match('//u', $value) || preg_match('/[\x00-\x1f\x7f]/u', $value)
            || trim($value) !== $value) {
            throw new \InvalidArgumentException("{$field} 必须为有效非空字符串，最多 {$maximum} 字节。");
        }
        return $value;
    }

    public static function id($value, string $field): string
    {
        if (!is_string($value) || !preg_match('/\A[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\z/D', $value)) {
            throw new \InvalidArgumentException("{$field} 必须为 1—64 位字母、数字、点、下划线或短横线。");
        }
        return $value;
    }

    public static function integer($value, string $field, int $min, int $max): int
    {
        if (!is_int($value) || $value < $min || $value > $max) {
            throw new \InvalidArgumentException("{$field} 必须为 {$min}—{$max} 范围的 JSON 整数。");
        }
        return $value;
    }

    public static function json(string $body): \stdClass
    {
        if (strlen($body) > 524288) {
            throw new ApiError(413, 'payload_too_large', '请求体不能超过 512 KiB。');
        }
        try {
            $value = json_decode($body, false, 64, JSON_THROW_ON_ERROR);
        } catch (\JsonException $e) {
            throw new \InvalidArgumentException('请求体必须是有效 JSON。');
        }
        if (!$value instanceof \stdClass) {
            throw new \InvalidArgumentException('请求体必须是 JSON 对象。');
        }
        return $value;
    }

    public static function encode($value): string
    {
        return json_encode($value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
    }
}
