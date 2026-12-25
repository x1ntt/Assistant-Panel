<?php

declare(strict_types=1);

namespace TypechoPlugin\PersonalApiV2\Core;

use TypechoPlugin\PersonalApiV2\Sign;
use TypechoPlugin\PersonalApiV2\Node;
use TypechoPlugin\PersonalApiV2\Diary;

final class Api
{
    public const METHODS = [
        'todo' => ['snapshot' => 'GET', 'commit' => 'POST'],
        'sign' => ['in' => 'POST', 'out' => 'POST', 'report' => 'GET', 'export' => 'GET'],
        'node' => ['register' => 'POST', 'report' => 'POST', 'poll' => 'POST', 'list' => 'GET', 'detail' => 'GET'],
        'diary' => ['month' => 'GET', 'day' => 'GET', 'create' => 'POST', 'update' => 'POST', 'delete' => 'POST'],
    ];
    private Database $db;

    public function __construct(Database $db)
    {
        $this->db = $db;
    }

    /** Returns [status, MIME type, body, additional headers]; no globals/echo here. */
    public function handle(string $method, array $query, $key, string $body = '', string $contentType = '', string $remoteIp = ''): array
    {
        $identity = null;
        $response = $this->dispatch($method, $query, $key, $body, $contentType, $remoteIp, $identity);
        try {
            (new Usage($this->db))->record($identity, $remoteIp, $method, $query, $response[0]);
        } catch (\Throwable $e) {
            error_log('PersonalApiV2: usage_write_failed');
        }
        return $response;
    }

    private function dispatch(string $method, array $query, $key, string $body, string $contentType, string $remoteIp, ?array &$identity): array
    {
        $headers = [];
        try {
            if (strlen($body) > 524288) {
                throw new ApiError(413, 'payload_too_large', '请求体不能超过 512 KiB。');
            }
            if (array_key_exists('key', $query)) {
                throw new ApiError(400, 'key_in_url', '请移除 URL 中的 key，改用 X-API-Key 请求头。');
            }
            $identity = (new Users($this->db))->authenticate($key);
            $group = $query['group'] ?? null;
            $type = $query['type'] ?? null;
            $methods = self::METHODS;
            if (!is_string($group) || !is_string($type) || !isset($methods[$group][$type])) {
                throw new ApiError(404, 'endpoint_not_found', '接口不存在。');
            }
            $expected = $methods[$group][$type];
            if ($method !== $expected) {
                $headers['Allow'] = $expected;
                throw new ApiError(405, 'method_not_allowed', "此接口只允许 {$expected} 请求。");
            }
            if ($group === 'sign') {
                $service = new Sign\Service($this->db);
                if ($type === 'in' || $type === 'out') {
                    $data = $service->punch($identity, $type, $query['timestamp'] ?? null);
                    return [200, 'application/json', Input::encode(['ok' => true] + $data), []];
                }
                $report = $service->month($identity, $query['year'] ?? null, $query['month'] ?? null);
                $format = $query['format'] ?? 'json';
                if ($type === 'export') {
                    return [200, 'text/csv', Sign\Formatter::csv($report), ['Content-Disposition' => sprintf(
                        'attachment; filename="sign-%04d-%02d.csv"', $report['year'], $report['month'])]];
                }
                if ($format === 'text') {
                    return [200, 'text/plain', Sign\Formatter::text($report), []];
                }
                if ($format !== 'json') {
                    throw new \InvalidArgumentException('format 必须为 json 或 text。');
                }
                $data = $report;
            } elseif ($group === 'todo') {
                if ($expected === 'POST' && strtolower(trim(explode(';', $contentType)[0])) !== 'application/json') {
                    throw new ApiError(415, 'unsupported_media_type', '请使用 application/json。');
                }
                $data = (new Todo($this->db))->sync($identity, $expected === 'POST' ? Input::json($body) : null,
                    $query['token'] ?? null);
                $headers['Cache-Control'] = 'no-store';
            } elseif ($group === 'diary') {
                $service = new Diary\Service($this->db);
                if ($expected === 'POST') {
                    if (strtolower(trim(explode(';', $contentType)[0])) !== 'application/json') {
                        throw new ApiError(415, 'unsupported_media_type', '请使用 Content-Type: application/json。');
                    }
                    $data = $service->{$type}($identity, Input::json($body));
                } else {
                    $data = $type === 'month'
                        ? $service->month($identity, $query['year'] ?? null, $query['month'] ?? null)
                        : $service->day($identity, $query['date'] ?? null);
                }
            } else {
                $service = new Node\Service($this->db);
                if ($expected === 'POST') {
                    if (strtolower(trim(explode(';', $contentType)[0])) !== 'application/json') {
                        throw new ApiError(415, 'unsupported_media_type', '请使用 Content-Type: application/json。');
                    }
                    $json = Input::json($body);
                    $data = $service->{$type}($identity, $json, $remoteIp); // type is in the explicit whitelist above.
                } else {
                    $id = $type === 'detail' ? Input::id($query['node_id'] ?? null, 'node_id') : null;
                    $filter = Node\Demand::parse($query['collectors'] ?? null);
                    $subscribe = $query['subscribe'] ?? '1';
                    if (!in_array($subscribe, ['0', '1'], true)) {
                        throw new \InvalidArgumentException('subscribe 必须为 0（只读查询）或 1（查询并订阅）。');
                    }
                    if ($subscribe === '1') {
                        (new Node\Demand($this->db))->renew($identity, $id, $filter,
                            $query['client_id'] ?? 'default', $query['ttl'] ?? '60');
                    }
                    $nodes = $service->list($identity, $id, $filter);
                    $data = $id === null ? $nodes : $nodes->{$id};
                }
            }
            return [200, 'application/json', Input::encode(['ok' => true, 'data' => $data]), []];
        } catch (ApiError $e) {
            $status = $e->getCode();
            $code = $e->errorCode;
            $message = $e->getMessage();
        } catch (\InvalidArgumentException $e) {
            $status = 400;
            $code = 'invalid_argument';
            $message = $e->getMessage();
        } catch (\Throwable $e) {
            $status = Database::isBusy($e) ? 503 : 500;
            $code = $status === 503 ? 'database_busy' : 'internal_error';
            $message = $status === 503 ? '数据库繁忙，请稍后重试。' : '服务暂时不可用。';
            // Intentionally omit SQL, URL, payload, key, and trace.
            error_log('PersonalApiV2: ' . $code);
            if ($status === 503) {
                $headers['Retry-After'] = '2';
            }
        }
        return [$status, 'application/json', Input::encode(['ok' => false,
            'error' => ['code' => $code, 'message' => $message]]), $headers];
    }
}
