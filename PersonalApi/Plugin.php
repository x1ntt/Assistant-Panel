<?php

namespace TypechoPlugin\PersonalApi;

use Typecho\Db;
use Typecho\Plugin\PluginInterface;
use Typecho\Widget\Helper\Form;
use Typecho\Widget\Helper\Form\Element\Text;
use TypechoPlugin\PersonalApi\Attendance\Repository;
use Utils\Helper;

if (!defined('__TYPECHO_ROOT_DIR__')) {
    exit;
}

/**
 * 个人分组 API：打卡、纯文本月报与 CSV 下载。
 *
 * @package PersonalApi
 * @author PersonalApi
 * @version 1.0.0
 * @since 1.3.0
 */
class Plugin implements PluginInterface
{
    public static function activate()
    {
        try {
            $repository = new Repository(Db::get());
            $repository->checkEnvironment();
            $repository->createTable();
            Helper::addAction('personal-api', Action::class);
        } catch (\Throwable $e) {
            throw new \Typecho\Plugin\Exception(
                'PersonalApi 启用失败：需要 64 位 PHP、SQLite >= 3.24，且数据库必须可写。'
            );
        }
        return 'PersonalApi 已启用，请先在设置中保存至少 32 位随机 API 密钥。禁用不会删除打卡数据。';
    }

    public static function deactivate()
    {
        Helper::removeAction('personal-api');
        return '接口已关闭，打卡数据保留。重新启用后请检查密钥设置。';
    }

    public static function config(Form $form)
    {
        $key = new Text(
            'apiKey', null, '', 'API 密钥',
            '请保存 32—128 位随机字母、数字、下划线或短横线。空值或格式不符时所有接口关闭。'
            . '使用 HTTPS；不要分享带 key 的链接。安装及调用方式见插件 README.md。'
        );
        $form->addInput($key);
    }

    public static function personalConfig(Form $form)
    {
    }
}
