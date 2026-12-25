<?php

use TypechoPlugin\PersonalApiV2\Core\Database;
use TypechoPlugin\PersonalApiV2\Core\Input;
use TypechoPlugin\PersonalApiV2\Core\Users;
use TypechoPlugin\PersonalApiV2\Core\Usage;
use TypechoPlugin\PersonalApiV2\Node\Service as Nodes;
use TypechoPlugin\PersonalApiV2\Sign\Service as Sign;
use TypechoPlugin\PersonalApiV2\Sign\Formatter;
use TypechoPlugin\PersonalApiV2\Diary\Service as Diary;
use Typecho\Db;
use Utils\Helper;

if (!defined('__TYPECHO_ROOT_DIR__')) {
    exit;
}
require_once dirname(__DIR__) . '/bootstrap.php';
\Widget\User::alloc()->pass('administrator');
header('Cache-Control: no-store, private');
header('X-Content-Type-Options: nosniff');
header('Referrer-Policy: same-origin');
$escape = static function ($value): string {
    return htmlspecialchars((string) $value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
};
$formatTime = static function ($timestamp): string {
    return $timestamp === null ? '—' : (new DateTimeImmutable('@' . $timestamp))
        ->setTimezone(new DateTimeZone('Asia/Shanghai'))->format('Y-m-d H:i:s');
};
$security = Helper::security();
$csrf = $security->getToken('PersonalApiV2.Admin');
$panelUrl = Helper::url('PersonalApiV2/Admin/panel.php');
$apiUrl = rtrim(Helper::options()->index, '/') . '/action/personal-api-v2';
$now = new DateTimeImmutable('now', new DateTimeZone('Asia/Shanghai'));
$year = $_GET['year'] ?? $now->format('Y');
$month = $_GET['month'] ?? $now->format('m');
$showSign = ($_GET['show_sign'] ?? '') === '1';
$showDiary = ($_GET['show_diary'] ?? '') === '1';
$diaryScope = $_GET['diary_scope'] ?? 'day';
$diaryPeriod = $_GET['diary_period'] ?? $now->format('Y-m-d');
$diaryPage = filter_var($_GET['diary_page'] ?? 1, FILTER_VALIDATE_INT, ['options' => ['min_range' => 1, 'max_range' => 1000000]]) ?: 1;
$diarySummary = null;
$diaryReport = null;
$diaryError = '';
$selected = filter_var($_GET['user_id'] ?? 0, FILTER_VALIDATE_INT, ['options' => ['min_range' => 0]]) ?: 0;
$notice = '';
$error = '';
$newKey = null;
$db = null;
$users = [];
$current = null;
$report = null;
$nodes = new stdClass();
$usage = [];
$anonymousUsage = [];
$usageError = '';
try {
    $db = new Database(Db::get());
    $accounts = new Users($db);
    if (($_SERVER['REQUEST_METHOD'] ?? '') === 'POST') {
        $token = $_POST['csrf'] ?? null;
        if (!is_string($token) || !hash_equals($csrf, $token)) {
            throw new InvalidArgumentException('安全校验失败，请刷新页面后重试。');
        }
        $operation = $_POST['operation'] ?? '';
        $postedId = filter_var($_POST['user_id'] ?? null, FILTER_VALIDATE_INT, ['options' => ['min_range' => 1]]);
        if ($operation === 'create') {
            $created = $accounts->create($_POST['label'] ?? null);
            $selected = $created['id'];
            $newKey = $created['key'];
            $notice = '用户已创建。请立即保存完整 Key，本页离开后无法再次查看。';
        } else {
            if ($postedId === false || $postedId === null || $postedId !== $selected) {
                throw new InvalidArgumentException('用户选择已变化，请重新选择后操作。');
            }
            $identity = ['id' => $postedId];
            $db->requireUser($identity);
            if ($operation === 'rotate') {
                if (($_POST['confirm'] ?? '') !== 'yes') {
                    throw new InvalidArgumentException('请确认更换 Key，旧 Key 会立即失效。');
                }
                $newKey = $accounts->rotate($postedId);
                $notice = 'Key 已更换，数据保留。请更新所有客户端及 Node 的配置。';
            } elseif ($operation === 'delete') {
                if (($_POST['confirm'] ?? '') !== 'yes') {
                    throw new InvalidArgumentException('请确认删除用户及全部关联数据。');
                }
                $accounts->delete($postedId);
                $selected = 0;
                $notice = '用户、Key、签到、节点和采集数据已删除。';
            } elseif ($operation === 'diary_delete') {
                if (($_POST['confirm'] ?? '') !== 'yes') {
                    throw new InvalidArgumentException('请确认删除此条日记。');
                }
                $version = filter_var($_POST['version'] ?? null, FILTER_VALIDATE_INT);
                (new Diary($db))->adminDelete($identity, $_POST['entry_id'] ?? null, $version);
                $notice = '日记条目已删除，统计数量已更新。';
            } elseif ($operation === 'correct') {
                $day = Input::text($_POST['day'] ?? null, 'day', 10);
                $first = $_POST['first_in'] ?? '';
                $last = $_POST['last_out'] ?? '';
                if (!is_string($first) || !is_string($last)) {
                    throw new InvalidArgumentException('时间必须为字符串。');
                }
                (new Sign($db))->correct($identity, $day, $first, $last);
                $notice = '签到记录已修正，留空的一侧已清除。';
            } elseif ($operation === 'export') {
                $csv = Formatter::csv((new Sign($db))->month($identity, $year, $month));
                header('Content-Type: text/csv; charset=UTF-8');
                header(sprintf('Content-Disposition: attachment; filename="sign-%04d-%02d.csv"', (int) $year, (int) $month));
                echo $csv;
                exit;
            } else {
                throw new InvalidArgumentException('未知管理操作。');
            }
        }
    }
} catch (InvalidArgumentException | \TypechoPlugin\PersonalApiV2\Core\ApiError $e) {
    $error = $e->getMessage();
} catch (Throwable $e) {
    $error = Database::isBusy($e) ? '数据库繁忙，请稍后重试。' : '操作失败，请检查插件环境或刷新后重试。';
    error_log('PersonalApiV2: admin_operation_failed');
}
// Validation errors should not erase the account selector and unrelated data.
try {
    if ($db === null) {
        throw new RuntimeException('Database unavailable');
    }
    $users = (new Users($db))->list();
    // Selection is the single scope for every panel below. Never silently switch
    // an invalid/deleted explicit user ID to a different account.
    if (!$selected && $users) {
        $selected = (int) $users[0]['id'];
    }
    foreach ($users as $account) {
        if ((int) $account['id'] === $selected) {
            $current = $account;
            break;
        }
    }
    if ($current !== null) {
        $identity = ['id' => $selected];
        $nodes = (new Nodes($db))->list($identity);
        if ($showSign) { $report = (new Sign($db))->month($identity, $year, $month); }
    }
} catch (InvalidArgumentException $e) {
    $error = $e->getMessage();
} catch (Throwable $e) {
    $error = $error ?: (Database::isBusy($e) ? '数据库繁忙，请稍后重试。' : '无法读取控制面板数据，请检查环境。');
    error_log('PersonalApiV2: admin_read_failed');
}
try {
    if ($db !== null) {
        $stats = new Usage($db);
        $anonymousUsage = $stats->list(0);
        if ($current !== null) { $usage = $stats->list($selected); }
    }
} catch (Throwable $e) {
    $usageError = '统计暂时不可用，更新文件后请重新启用插件以创建统计表。';
    error_log('PersonalApiV2: usage_read_failed');
}
$renderUsage = static function (array $rows) use ($escape, $formatTime): void {
    if (!$rows) { echo '<p class="muted">暂无 API 请求记录。</p>'; return; }
    echo '<div class="scroll"><table><thead><tr><th>客户端 IP</th><th>请求次数</th><th>API 调用明细</th><th>最后请求时间</th></tr></thead><tbody>';
    foreach ($rows as $row) {
        echo '<tr><td>' . $escape($row['ip']) . '</td><td>' . $row['request_count']
            . ($row['error_count'] ? '（失败 ' . $row['error_count'] . '）' : '') . '</td><td><details><summary>'
            . count($row['endpoints']) . ' 项接口调用，展开查看</summary><ul>';
        foreach ($row['endpoints'] as $endpoint) {
            echo '<li><code>' . $escape($endpoint['method'] . ' ' . $endpoint['endpoint']) . '</code>：'
                . $endpoint['request_count'] . ' 次'
                . ($endpoint['error_count'] ? '（失败 ' . $endpoint['error_count'] . '）' : '') . '</li>';
        }
        echo '</ul></details></td><td>' . $escape($formatTime($row['last_requested_at'])) . '</td></tr>';
    }
    echo '</tbody></table></div>';
};
$formFields = static function (string $operation, ?int $uid = null) use ($escape, $csrf, $selected): void {
    echo '<input type="hidden" name="csrf" value="' . $escape($csrf) . '">'
        . '<input type="hidden" name="operation" value="' . $escape($operation) . '">'
        . '<input type="hidden" name="user_id" value="' . ($uid ?? $selected) . '">';
};
$formUrl = $panelUrl . '&user_id=' . $selected . ($showSign ? '&show_sign=1' : '') . '&year=' . rawurlencode(is_string($year) ? $year : '')
    . '&month=' . rawurlencode(is_string($month) ? $month : '');
$diaryQuery = ['user_id' => $selected, 'show_diary' => '1',
    'diary_scope' => is_string($diaryScope) ? $diaryScope : '',
    'diary_period' => is_string($diaryPeriod) ? $diaryPeriod : ''];
$diaryUrl = static fn(int $page = 1): string => $panelUrl . '&' . http_build_query($diaryQuery + ['diary_page' => $page]);
if ($showDiary) { $formUrl .= '&' . http_build_query(array_diff_key($diaryQuery, ['user_id' => true]) + ['diary_page' => $diaryPage]); }
if ($current !== null && $db !== null) {
    try {
        $diary = new Diary($db);
        $diarySummary = $diary->summary(['id' => $selected]);
        if ($showDiary) { $diaryReport = $diary->adminQuery(['id' => $selected], $diaryScope, $diaryPeriod, $diaryPage); }
    } catch (InvalidArgumentException $e) { $diaryError = $e->getMessage(); }
    catch (Throwable $e) { $diaryError = '无法读取日记，请确认更新文件后已禁用并重新启用插件。'; }
}
include __TYPECHO_ROOT_DIR__ . '/' . __TYPECHO_ADMIN_DIR__ . '/header.php';
include __TYPECHO_ROOT_DIR__ . '/' . __TYPECHO_ADMIN_DIR__ . '/menu.php';
?>
<style>
.pav2{max-width:1200px;margin:30px auto;padding:0 20px}.pav2 section{background:#fff;border:1px solid #ddd;padding:20px;margin:18px 0}.pav2 .line{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.pav2 table{width:100%;border-collapse:collapse}.pav2 td,.pav2 th{padding:10px;border-bottom:1px solid #eee;text-align:left}.pav2 pre{white-space:pre-wrap;word-break:break-all;background:#f7f7f7;padding:12px;max-height:420px;overflow:auto}.pav2 .scroll{overflow:auto}.pav2 .notice{padding:14px;background:#eaf6e9}.pav2 .error{padding:14px;background:#ffe9e9}.pav2 .muted{color:#666}.pav2 .danger{color:#a00}.pav2 summary{cursor:pointer;padding:8px 0}.pav2 input[type=time]{min-width:120px}.pav2 code{word-break:break-all}
</style>
<main class="main"><div class="pav2">
<h1>PersonalApiV2 控制面板</h1>
<p class="muted">独立用户数据 · 时间统一为 Asia/Shanghai · 采集仅保存最新结果</p>
<?php if ($notice): ?><p class="notice"><?= $escape($notice) ?></p><?php endif ?>
<?php if ($error): ?><p class="error"><?= $escape($error) ?></p><?php endif ?>
<?php if ($newKey !== null): ?><div class="notice"><strong>请复制保存新 Key：</strong><pre><?= $escape($newKey) ?></pre>完整 Key 不保存到数据库。刷新或重复提交创建表单可能再次执行操作。</div><?php endif ?>
<section><h2>用户管理</h2>
<form method="get" class="line">
<input type="hidden" name="panel" value="PersonalApiV2/Admin/panel.php">
<label>当前 Key
<select name="user_id" onchange="this.form.submit()">
<?php foreach ($users as $account): ?>
<option value="<?= (int) $account['id'] ?>" <?= (int) $account['id'] === $selected ? 'selected' : '' ?>><?= $escape($account['label']) ?> · …<?= $escape($account['key_suffix']) ?></option>
<?php endforeach ?>
</select></label><button type="submit" class="btn">切换</button>
</form>
<p class="muted">下方签到、日记和节点数据全部属于当前选择的 Key。下拉框仅展示备注和末八位。</p>
<form method="post" action="<?= $escape($formUrl) ?>" class="line">
<?php $formFields('create') ?><input name="label" maxlength="80" required placeholder="新用户备注"><button class="btn primary">新增用户并生成 Key</button>
</form>
<?php if ($current !== null): ?>
<details><summary>更换 Key / 删除用户</summary>
<form method="post" action="<?= $escape($formUrl) ?>" class="line">
<?php $formFields('rotate') ?><label><input type="checkbox" name="confirm" value="yes" required>使旧 Key 立即失效，保留数据</label><button class="btn">更换 Key</button>
</form><br>
<form method="post" action="<?= $escape($formUrl) ?>" class="line">
<?php $formFields('delete') ?><label class="danger"><input type="checkbox" name="confirm" value="yes" required>永久删除此用户、Key、签到、日记及全部节点数据</label><button class="btn danger">删除用户及全部数据</button>
</form></details>
<?php endif ?>
</section>
<section><h2>API 请求统计</h2>
<p class="muted">当前 Key 的全部 API 请求按客户端 IP 汇总，包括查询者、签到客户端和节点注册/轮询/上报者。次数包含成功和失败请求，同一 IP 可能对应多台设备。接口明细默认折叠。</p>
<?php if ($usageError): ?><p class="error"><?= $escape($usageError) ?></p><?php endif ?>
<?php if ($current !== null): $renderUsage($usage); else: ?><p>选择 Key 后显示对应用户的请求统计。</p><?php endif ?>
<details><summary>未认证 / 未识别用户的请求（全插件）</summary><?php $renderUsage($anonymousUsage) ?></details>
<p class="muted">IP 取服务器 REMOTE_ADDR，时间为北京时间。不记录 Key、完整 URL、请求正文或每次请求明细；后台页面访问不计入 API 次数。统计从更新版本并重新启用后开始累计。</p>
</section>
<?php if ($current === null): ?><p>请先创建用户；如果选择的用户已删除，请刷新或重新选择。</p><?php else: ?>
<?php include __DIR__ . '/diary.php'; ?>
<section><h2>签到管理</h2>
<p class="muted">北京时间自然日；签到保留最早值，签退保留最晚值。完整且顺序正常时，工时 = max(签退 − 签到 − 1 小时, 0)。缺卡不参与平均；跨日分别计算。后台保存会精确覆盖两项时间，留空即清除。</p>
<form method="get" class="line"><input type="hidden" name="panel" value="PersonalApiV2/Admin/panel.php"><input type="hidden" name="user_id" value="<?= $selected ?>">
<input type="hidden" name="show_sign" value="1">
<label>年 <input type="number" name="year" min="1970" max="9999" required value="<?= $escape(is_string($year) ? $year : '') ?>"></label>
<label>月 <input type="number" name="month" min="1" max="12" required value="<?= $escape(is_string($month) ? $month : '') ?>"></label><button class="btn">查询</button></form>
<?php if ($report !== null): ?>
<p><a href="<?= $escape($panelUrl . '&user_id=' . $selected) ?>">收起签到列表</a></p>
<p>有效天数 <?= $report['valid_days'] ?> · 总工时 <?= number_format($report['total_seconds'] / 3600, 2) ?> 小时 · 平均 <?= $report['average_seconds'] === null ? '—' : number_format($report['average_seconds'] / 3600, 2) . ' 小时' ?></p>
<form method="post" action="<?= $escape($formUrl) ?>"><?php $formFields('export') ?><button class="btn">下载当月 CSV</button></form>
<div class="scroll"><table><thead><tr><th>日期</th><th>签到 / 签退（可补签修正）</th><th>工时</th><th>状态</th></tr></thead><tbody>
<?php foreach ($report['days'] as $day): ?>
<tr><td><?= $escape($day['day']) ?></td><td><form method="post" action="<?= $escape($formUrl) ?>" class="line">
<?php $formFields('correct') ?><input type="hidden" name="day" value="<?= $escape($day['day']) ?>">
<input type="time" step="1" name="first_in" aria-label="签到时间" value="<?= $escape($day['in_time']) ?>">
<input type="time" step="1" name="last_out" aria-label="签退时间" value="<?= $escape($day['out_time']) ?>"><button class="btn">保存</button>
</form></td><td><?= $day['seconds'] === null ? '—' : number_format($day['seconds'] / 3600, 2) ?></td><td><?= $escape($day['status']) ?></td></tr>
<?php endforeach ?></tbody></table></div>
<?php endif ?>
<details><summary>签到 API 使用说明与全部接口</summary>
<p>请求头：<code>X-API-Key: YOUR_KEY</code>。Key 不放 URL；签到时间戳为 Unix 秒字符串。POST 签到接口参数放查询字符串，无需请求体。</p>
<pre>POST <?= $escape($apiUrl) ?>?group=sign&amp;type=in&amp;timestamp=UNIX_SECONDS
POST <?= $escape($apiUrl) ?>?group=sign&amp;type=out&amp;timestamp=UNIX_SECONDS
GET  <?= $escape($apiUrl) ?>?group=sign&amp;type=report&amp;year=2026&amp;month=10
GET  <?= $escape($apiUrl) ?>?group=sign&amp;type=report&amp;year=2026&amp;month=10&amp;format=text
GET  <?= $escape($apiUrl) ?>?group=sign&amp;type=export&amp;year=2026&amp;month=10</pre>
<pre>curl -X POST -H "X-API-Key: YOUR_KEY" "<?= $escape($apiUrl) ?>?group=sign&amp;type=in&amp;timestamp=1792717200"</pre>
<p>签到响应：<code>{"ok":true,"timezone":"Asia/Shanghai","msg":"…","data":{"day":"…","first_in":0,"last_out":null,"in_time":"…","out_time":"","seconds":null,"status":"缺签退"}}</code>。月报 JSON：<code>{"ok":true,"data":{"year":2026,"month":10,"days":[],"valid_days":0,"total_seconds":0,"average_seconds":null}}</code>。错误统一为 <code>{"ok":false,"error":{"code":"…","message":"…"}}</code>。</p>
</details>
</section>
<section><h2>节点管理</h2><p class="muted">按功能展示最新数据。订阅中的功能才会采集；本面板只查看缓存，不自动订阅。节点活动根据轮询联系判断，数据新鲜度根据各功能间隔判断。</p>
<?php if (!get_object_vars($nodes)): ?><p>暂无节点，先配置并启动 Python Node。</p><?php endif ?>
<?php
$features = [];
foreach ($nodes as $node) {
    foreach ($node['collectors'] as $cid => $entry) { $features[] = ['cid' => $cid, 'node' => $node, 'entry' => $entry]; }
}
usort($features, static fn($a, $b) => [$a['cid'], $a['node']['node_name']] <=> [$b['cid'], $b['node']['node_name']]);
?>
<div class="scroll"><table><thead><tr><th>功能 ID / 原始回报</th><th>来源</th><th>间隔</th><th>采集 / 接收时间</th><th>状态</th></tr></thead><tbody>
<?php foreach ($features as $feature): $entry = $feature['entry']; ?>
<tr><td><details><summary><?= $escape($feature['cid']) ?></summary><pre><?= $escape(json_encode($entry['raw'], JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)) ?></pre></details></td>
<td><?= $escape($feature['node']['node_name']) ?></td><td><?= $entry['interval'] ?> 秒</td>
<td><?= $escape($formatTime($entry['collected_at'])) ?><br><?= $escape($formatTime($entry['received_at'])) ?></td>
<td><?= $entry['subscribed'] ? '已订阅' : '待需求' ?> · <?= $escape($entry['status']) ?><?= $entry['stale'] ? ' · 数据过期' : '' ?><br><?= $escape($entry['error'] ?? '') ?></td></tr>
<?php endforeach ?></tbody></table></div>
<h3>节点列表</h3><div class="scroll"><table><thead><tr><th>节点名称 / ID</th><th>状态</th><th>可提供的信息 / 采集间隔</th><th>最后回复时间</th><th>最后数据上报</th><th>来源 IP</th></tr></thead><tbody>
<?php foreach ($nodes as $node): ?><tr>
<td><?= $escape($node['node_name']) ?><br><small><?= $escape($node['node_id']) ?></small></td>
<td><?= $escape(['active' => '近期活跃', 'stale' => '联系过期', 'disabled' => '未启用采集'][$node['activity']]) ?></td>
<td class="node-capabilities"><?php if (!get_object_vars($node['capabilities'])): ?><span class="muted">未启用采集功能</span><?php else: ?>
<?php foreach ($node['capabilities'] as $cid => $settings): ?><div><code><?= $escape($cid) ?></code> · <?= (int) $settings->interval ?> 秒</div><?php endforeach ?>
<?php endif ?></td>
<td><?= $escape($formatTime($node['last_seen'])) ?></td><td><?= $escape($formatTime($node['last_report_at'])) ?></td><td><?= $escape($node['ip'] ?? '—') ?></td>
</tr><?php endforeach ?></tbody></table></div>
<p class="muted">可提供的信息来自节点最近注册并启用的功能，即使尚未采集或没有订阅也会显示；不包含节点配置中已关闭的功能。来源 IP 为服务器看到的 REMOTE_ADDR；通过反向代理时可能是代理地址，不信任客户端提交的 X-Forwarded-For。</p>
<details><summary>节点 API 使用说明与全部接口</summary>
<p>所有接口携带 <code>X-API-Key</code>。POST 使用 <code>Content-Type: application/json</code>。</p>
<pre>POST <?= $escape($apiUrl) ?>?group=node&amp;type=register
{"node_id":"fixed-uuid","node_name":"我的电脑","version":"1.0.0","collectors":{"system":{"interval":2}}}

POST <?= $escape($apiUrl) ?>?group=node&amp;type=report
{"node_id":"fixed-uuid","collectors":{"system":{"status":"ok","data":{"cpu_percent":12.3},"error":null,"collected_at":1792717200}}}

POST <?= $escape($apiUrl) ?>?group=node&amp;type=poll
{"node_id":"fixed-uuid"}

GET <?= $escape($apiUrl) ?>?group=node&amp;type=list&amp;subscribe=0
GET <?= $escape($apiUrl) ?>?group=node&amp;type=list&amp;collectors=system,gold&amp;client_id=desktop&amp;ttl=60
GET <?= $escape($apiUrl) ?>?group=node&amp;type=detail&amp;node_id=fixed-uuid&amp;collectors=system,gold&amp;client_id=desktop</pre>
<p>默认 subscribe=1 时，collectors 为可选的逗号分隔 ID；省略表示全部，空字符串表示释放该 client_id 在此查询范围的订阅。查询立即返回缓存并续订，默认 60 秒，5—300 秒可调。首次结果可能 pending，Node 下一次轮询后采集，再次查询即可读取。多客户端使用不同 client_id，Node 采集所有仍有效需求的并集。</p>
<p>list/detail 添加 <code>subscribe=0</code> 为只读查询：不新增、续订或释放采集需求；不传或传 1 保留原订阅行为。查询完整节点概览使用 <code>?group=node&amp;type=list&amp;subscribe=0</code>，不需要传 client_id、ttl 或 collectors。</p>
<p>列表响应 <code>{"ok":true,"data":{"节点ID":{"node_name":"…","capabilities":{"system":{"interval":2}},"collectors":{}}}}</code>；详情的 data 为单个节点对象。capabilities 始终包含完整注册能力，与 collectors 数据筛选无关；空能力为 {}。原始数据是每项采集结果的 JSON 对象，不包括认证请求头。</p>
</details>
</section>
<?php endif ?>
</div></main>
<?php
include __TYPECHO_ROOT_DIR__ . '/' . __TYPECHO_ADMIN_DIR__ . '/common-js.php';
include __TYPECHO_ROOT_DIR__ . '/' . __TYPECHO_ADMIN_DIR__ . '/footer.php';
