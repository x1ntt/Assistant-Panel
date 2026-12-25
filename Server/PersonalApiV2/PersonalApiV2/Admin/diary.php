<?php
// Included only after panel.php authenticates the administrator and scopes the user.
if (!defined('__TYPECHO_ROOT_DIR__') || !isset($diaryUrl, $escape, $formFields) || $current === null) { exit; }
?>
<section id="diary-management"><h2>小日记</h2>
<p>总条目数量：<strong id="diary-total-count"><?= $diarySummary === null ? '—' : $diarySummary['total_count'] ?></strong></p>
<p class="muted">客户端按北京时间自然日记录，仅允许当天新增、修改、删除。管理员可在此查询并删除任意日期的单条记录，不提供补写或历史修改。</p>
<form method="get" class="line">
<input type="hidden" name="panel" value="PersonalApiV2/Admin/panel.php">
<input type="hidden" name="user_id" value="<?= $selected ?>"><input type="hidden" name="show_diary" value="1">
<label>范围 <select name="diary_scope">
<?php foreach (['day' => '某天', 'month' => '某月', 'year' => '某年'] as $value => $label): ?>
<option value="<?= $value ?>" <?= $diaryScope === $value ? 'selected' : '' ?>><?= $label ?></option>
<?php endforeach ?></select></label>
<label>日期 <input name="diary_period" required maxlength="10" value="<?= $escape(is_string($diaryPeriod) ? $diaryPeriod : '') ?>" placeholder="YYYY-MM-DD / YYYY-MM / YYYY"></label>
<button class="btn">查询日记</button>
</form>
<?php if ($diaryError): ?><p class="error"><?= $escape($diaryError) ?></p><?php endif ?>
<?php if ($diaryReport !== null): ?>
<p>查询范围 <?= $escape($diaryReport['period']) ?> · 共 <strong><?= $diaryReport['count'] ?></strong> 条 · 第 <?= $diaryReport['page'] ?> / <?= $diaryReport['pages'] ?> 页，每页 50 条</p>
<?php if (!$diaryReport['items']): ?><p class="muted">此范围没有记录。</p><?php else: ?>
<div class="scroll"><table><thead><tr><th>日期 / 记录时间</th><th>记录</th><th>操作</th></tr></thead><tbody>
<?php foreach ($diaryReport['items'] as $entry): ?>
<tr data-diary-id="<?= $escape($entry['id']) ?>"><td style="white-space:nowrap"><?= $escape($entry['date']) ?><br><small><?= $escape($formatTime($entry['created_at'])) ?></small></td>
<td style="white-space:pre-wrap;overflow-wrap:anywhere"><?= $escape($entry['content']) ?></td>
<td><form method="post" action="<?= $escape($diaryUrl($diaryReport['page'])) ?>" onsubmit="return window.confirm('永久删除这条日记？删除后无法恢复。')">
<?php $formFields('diary_delete') ?><input type="hidden" name="entry_id" value="<?= $escape($entry['id']) ?>">
<input type="hidden" name="version" value="<?= $entry['version'] ?>"><input type="hidden" name="confirm" value="yes">
<button class="btn danger" aria-label="删除日记条目">删除</button></form></td></tr>
<?php endforeach ?></tbody></table></div>
<?php endif ?>
<p class="line">
<?php if ($diaryReport['page'] > 1): ?><a href="<?= $escape($diaryUrl($diaryReport['page'] - 1)) ?>">上一页</a><?php endif ?>
<?php if ($diaryReport['page'] < $diaryReport['pages']): ?><a href="<?= $escape($diaryUrl($diaryReport['page'] + 1)) ?>">下一页</a><?php endif ?>
<a href="<?= $escape($panelUrl . '&user_id=' . $selected) ?>">收起查询结果</a></p>
<?php endif ?>
<details><summary>小日记 API 使用说明与全部接口</summary>
<p>请求头 <code>X-API-Key: YOUR_KEY</code>；写入使用 <code>Content-Type: application/json</code>。正文最多 2000 个字符。id 由客户端生成并在重试时复用，version 使用查询结果中的版本。普通 Key 无权删除历史；管理员删除不会改变此限制。</p>
<pre>GET  <?= $escape($apiUrl) ?>?group=diary&amp;type=month&amp;year=2026&amp;month=10
GET  <?= $escape($apiUrl) ?>?group=diary&amp;type=day&amp;date=2026-10-29
POST <?= $escape($apiUrl) ?>?group=diary&amp;type=create
{"id":"client-generated-uuid","date":"2026-10-29","content":"今天发生的事"}
POST <?= $escape($apiUrl) ?>?group=diary&amp;type=update
{"id":"client-generated-uuid","version":1,"content":"修改后的记录"}
POST <?= $escape($apiUrl) ?>?group=diary&amp;type=delete
{"id":"client-generated-uuid","version":2}</pre>
<p>成功返回 <code>{"ok":true,"data":{...}}</code>；data 包含 timezone、today、server_time、total_count。月份包含 days（date/count/preview）和本月 count；日期包含 items 和当天 count。删除后 total_count 减少。403 day_read_only 表示历史只读，409 entry_conflict 表示版本冲突。</p>
</details></section>
