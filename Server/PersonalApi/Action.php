<?php

namespace TypechoPlugin\PersonalApi;

use Typecho\Db;
use Typecho\Response;
use TypechoPlugin\PersonalApi\Attendance\Formatter;
use TypechoPlugin\PersonalApi\Attendance\Repository;
use TypechoPlugin\PersonalApi\Attendance\Service;
use Widget\Options;

if (!defined('__TYPECHO_ROOT_DIR__')) {
    exit;
}

class Action extends \Typecho\Widget implements \Widget\ActionInterface
{
    public function action()
    {
        // Capture only our output, preserving Typecho's outer header buffers.
        $level = ob_get_level();
        ob_start();
        $status = 200;
        $contentType = 'text/plain';
        $headers = [];
        try {
            if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET') {
                $headers['Allow'] = 'GET';
                throw new ApiException('只允许 GET 请求。', 405);
            }
            try {
                $configured = Options::alloc()->plugin('PersonalApi')->apiKey;
            } catch (\Typecho\Plugin\Exception $e) {
                throw new ApiException('API 密钥尚未正确配置。', 503);
            }
            if (!is_string($configured) || !preg_match('/\A[A-Za-z0-9_-]{32,128}\z/D', $configured)) {
                throw new ApiException('API 密钥尚未正确配置。', 503);
            }
            $key = $_GET['key'] ?? null;
            if (!is_string($key) || !hash_equals($configured, $key)) {
                throw new ApiException('密钥无效。', 403);
            }
            $group = self::parameter('group');
            $endpoint = self::parameter('endpoint');
            // Future groups get explicit branches, never arbitrary class/method dispatch.
            if ($group !== 'attendance' || !in_array($endpoint, ['punch', 'report', 'export'], true)) {
                throw new ApiException('接口不存在。', 404);
            }
            $repository = new Repository(Db::get());
            if ($endpoint === 'punch') {
                $type = self::parameter('type');
                if (!in_array($type, ['in', 'out'], true)) {
                    throw new \InvalidArgumentException('type 必须为 in 或 out。');
                }
                $timestamp = Service::parseTimestamp(self::parameter('timestamp'));
                $day = Service::dayForTimestamp($timestamp);
                $repository->punch($day, $type, $timestamp);
                $period = Service::parseMonth(substr($day, 0, 4), substr($day, 5, 2));
                $report = Service::monthReport($period, $repository->month($period));
                // Daily and monthly figures come from the same post-write read.
                $summary = $report['days'][(int) substr($day, 8, 2) - 1];
                $timezone = new \DateTimeZone('Asia/Shanghai');
                $savedTime = (new \DateTimeImmutable('@' . $summary[$type === 'in' ? 'first_in' : 'last_out']))
                    ->setTimezone($timezone);
                $msg = ($type === 'in' ? '签到时间：' : '签退时间：')
                    . $savedTime->format('m.d H:i:s') . '，当前时间 '
                    . (new \DateTimeImmutable('now', $timezone))->format('H:i:s');
                $msg .= '，当月平均工时：' . self::hoursMessage($report['average_seconds']);
                if ($type === 'out') {
                    $msg .= '，当天工时：' . self::hoursMessage($summary['seconds']);
                }
                $body = json_encode([
                    'ok' => true, 'timezone' => 'Asia/Shanghai',
                    'msg' => $msg,
                    'data' => $summary,
                ], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR) . "\n";
                $contentType = 'application/json';
            } else {
                $period = Service::parseMonth(self::parameter('year'), self::parameter('month'));
                $report = Service::monthReport($period, $repository->month($period));
                if ($endpoint === 'report') {
                    $body = Formatter::text($report);
                } else {
                    $body = Formatter::csv($report);
                    $contentType = 'text/csv';
                    $headers['Content-Disposition'] = sprintf(
                        'attachment; filename="attendance-%04d-%02d.csv"', $period['year'], $period['month']
                    );
                }
            }
        } catch (ApiException $e) {
            $status = $e->getCode();
            $body = $e->getMessage() . "\n";
        } catch (\InvalidArgumentException $e) {
            $status = 400;
            $body = $e->getMessage() . "\n";
        } catch (\Throwable $e) {
            // No SQL, trace or request URL (which contains the key) in responses/logs.
            $busy = $e instanceof \Typecho\Db\Exception
                && (in_array((int) $e->getCode(), [5, 6], true)
                    || preg_match('/database (?:is |table is )?locked|SQLITE_BUSY|SQLITE_LOCKED/i', $e->getMessage()));
            $status = $busy ? 503 : 500;
            $body = $busy ? "数据库繁忙，请重试相同请求。\n" : "服务暂时不可用。\n";
            $contentType = 'text/plain';
            $headers = [];
        }
        while (ob_get_level() > $level) {
            ob_end_clean();
        }
        $response = Response::getInstance();
        $response->setStatus($status)->setCharset('UTF-8')->setContentType($contentType);
        $response->setHeader('Cache-Control', 'no-store, private');
        $response->setHeader('Pragma', 'no-cache');
        $response->setHeader('Expires', 'Thu, 01 Jan 1970 00:00:00 GMT');
        $response->setHeader('X-Content-Type-Options', 'nosniff');
        $response->setHeader('Referrer-Policy', 'no-referrer');
        foreach ($headers as $name => $value) {
            $response->setHeader($name, $value);
        }
        if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'HEAD') {
            echo $body;
        }
        $response->respond();
    }

    private static function hoursMessage(?float $seconds): string
    {
        return $seconds === null ? '暂无' : number_format($seconds / 3600, 2, '.', '') . ' 小时';
    }

    private static function parameter(string $name): string
    {
        $value = $_GET[$name] ?? null;
        if (!is_string($value) || $value === '') {
            throw new \InvalidArgumentException("参数 {$name} 必须为非空字符串。");
        }
        return $value;
    }
}

class ApiException extends \RuntimeException
{
}
