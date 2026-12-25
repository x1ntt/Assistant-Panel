<?php

namespace TypechoPlugin\PersonalApiV2;

use Typecho\Db;
use Typecho\Plugin\PluginInterface;
use Typecho\Widget\Helper\Form;
use Utils\Helper;
use TypechoPlugin\PersonalApiV2\Core\Database;

if (!defined('__TYPECHO_ROOT_DIR__')) {
    exit;
}
require_once __DIR__ . '/bootstrap.php';

/**
 * 独立多用户 API：签到、小日记、节点采集与管理面板。
 *
 * @package PersonalApiV2
 * @author PersonalApiV2
 * @version 1.4.0
 * @since 1.3.0
 */
class Plugin implements PluginInterface
{
    public static function activate()
    {
        try {
            (new Database(Db::get()))->install();
            Helper::addAction('personal-api-v2', Action::class);
            Helper::addPanel(1, 'PersonalApiV2/Admin/panel.php', 'PersonalApiV2', 'API 控制面板', 'administrator');
        } catch (\Throwable $e) {
            throw new \Typecho\Plugin\Exception('启用失败：需要 64 位 PHP 8.1+、SQLite 3.24+，数据库及目录可写。');
        }
        return 'PersonalApiV2 已启用，请进入控制面板创建用户 Key。';
    }

    public static function deactivate()
    {
        Helper::removeAction('personal-api-v2');
        Helper::removePanel(1, 'PersonalApiV2/Admin/panel.php');
        return 'PersonalApiV2 已禁用，用户、签到、日记和节点数据保留。';
    }

    public static function config(Form $form)
    {
        $url = htmlspecialchars(Helper::url('PersonalApiV2/Admin/panel.php'), ENT_QUOTES, 'UTF-8');
        $form->addInput(new \Typecho\Widget\Helper\Form\Element\Hidden('schemaVersion', null, '4'));
        $description = new \Typecho\Widget\Helper\Layout('div');
        $description->html('<p>所有用户、签到、日记和节点管理集中在控制面板。</p><p><a class="btn primary" href="'
            . $url . '">打开 PersonalApiV2 控制面板</a></p>');
        $form->addItem($description);
    }

    public static function personalConfig(Form $form)
    {
    }
}
