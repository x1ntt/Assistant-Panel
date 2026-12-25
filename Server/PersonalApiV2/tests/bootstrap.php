<?php
// Test-only bootstrap; never deploy tests into usr/plugins.
declare(strict_types=1);

function bootTypecho(string $source): void
{
    $source = realpath($source);
    if ($source === false || !is_file($source . '/var/Typecho/Common.php')) {
        throw new RuntimeException('Pass the official Typecho 1.3 source directory.');
    }
    define('__TYPECHO_ROOT_DIR__', $source);
    define('__TYPECHO_PLUGIN_DIR__', '/usr/plugins');
    define('__TYPECHO_ADMIN_DIR__', '/admin/');
    define('__TYPECHO_THEME_DIR__', '/usr/themes');
    require_once $source . '/var/Typecho/Common.php';
    \Typecho\Common::init();
    require_once dirname(__DIR__) . '/PersonalApiV2/bootstrap.php';
}

function database(string $adapter, string $path): \TypechoPlugin\PersonalApiV2\Core\Database
{
    $typecho = new \Typecho\Db($adapter, 'test_');
    $typecho->addServer(['file' => $path], \Typecho\Db::READ | \Typecho\Db::WRITE);
    return new \TypechoPlugin\PersonalApiV2\Core\Database($typecho);
}
