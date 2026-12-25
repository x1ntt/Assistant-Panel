<?php

namespace TypechoPlugin\PersonalApiV2;

use Typecho\Db;
use Typecho\Response;
use TypechoPlugin\PersonalApiV2\Core\Api;
use TypechoPlugin\PersonalApiV2\Core\Database;
use TypechoPlugin\PersonalApiV2\Core\Input;

if (!defined('__TYPECHO_ROOT_DIR__')) {
    exit;
}
require_once __DIR__ . '/bootstrap.php';

class Action extends \Typecho\Widget implements \Widget\ActionInterface
{
    public function action()
    {
        $level = ob_get_level();
        ob_start();
        $headers = [];
        try {
            $body = file_get_contents('php://input', false, null, 0, 524289);
            if ($body === false) {
                throw new \RuntimeException('Cannot read input');
            }
            [$status, $mime, $output, $headers] = (new Api(new Database(Db::get())))->handle(
                $_SERVER['REQUEST_METHOD'] ?? '', $_GET, $_SERVER['HTTP_X_API_KEY'] ?? null,
                $body, $_SERVER['CONTENT_TYPE'] ?? '', $_SERVER['REMOTE_ADDR'] ?? ''
            );
        } catch (\Throwable $e) {
            $status = Database::isBusy($e) ? 503 : 500;
            $mime = 'application/json';
            $output = Input::encode(['ok' => false, 'error' => ['code' => $status === 503 ? 'database_busy' : 'internal_error',
                'message' => '服务暂时不可用，请稍后重试。']]);
            error_log('PersonalApiV2: request_initialization_failed');
        }
        while (ob_get_level() > $level) {
            ob_end_clean();
        }
        $response = Response::getInstance();
        $response->setStatus($status)->setCharset('UTF-8')->setContentType($mime);
        $response->setHeader('Cache-Control', 'no-store, private');
        $response->setHeader('Pragma', 'no-cache');
        $response->setHeader('X-Content-Type-Options', 'nosniff');
        $response->setHeader('Referrer-Policy', 'no-referrer');
        foreach ($headers as $name => $value) {
            $response->setHeader($name, $value);
        }
        if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'HEAD') {
            echo $output;
        }
        $response->respond();
    }
}
