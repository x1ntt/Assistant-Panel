<?php
declare(strict_types=1);
namespace TypechoPlugin\PersonalApiV2\Core;

final class Todo
{
    public function __construct(private Database $db) {}

    public function sync(array $identity, ?\stdClass $body, mixed $token): array
    {
        return $this->db->transaction(function () use ($identity, $body, $token): array {
            $db = $this->db;
            $user = $db->requireUser($identity);
            $uid = (int) $user['id'];
            $table = $db->table('todo');
            $receipts = $db->table('todo_receipts');
            $row = $db->row("SELECT * FROM {$table} WHERE user_id = {$uid}");
            if (!$row) {
                $id = bin2hex(random_bytes(16));
                $db->execute("INSERT INTO {$table} VALUES ({$uid}, '{$id}', 0, '[]')");
                $row = ['list_id' => $id, 'version' => 0, 'items' => '[]'];
            }
            $version = (int) $row['version'];
            $items = json_decode($row['items'], false, 64, JSON_THROW_ON_ERROR);
            $list = $row['list_id'];
            if ($body) {
                $token = $body->token ?? '';
            }
            $receipt = null;
            if ($token !== null) {
                $quoted = $db->quote(Input::id($token, 'token'));
                $receipt = $db->row("SELECT version FROM {$receipts} WHERE user_id={$uid} AND token={$quoted}");
            }
            if ($body) {
                if (($body->listId ?? null) !== $list || ($body->version ?? null) !== $version || $receipt) {
                    throw new ApiError(409, 'stale_snapshot', '请重新获取清单。');
                }
                self::validate($body->items ?? null, $items);
                $items = $body->items;
                ++$version;
                $db->execute("UPDATE {$table} SET version={$version}, items=" . $db->quote(Input::encode($items))
                    . " WHERE user_id={$uid}");
                $db->execute("INSERT INTO {$receipts} VALUES ({$uid}, {$quoted}, {$version})");
                return ['version' => $version];
            }
            return ['listId' => $list, 'label' => $user['label'], 'version' => $version,
                'accepted' => $receipt ? (int) $receipt['version'] : null, 'items' => $items];
        });
    }

    private static function validate(mixed $items, array $old): void
    {
        $bad = new \InvalidArgumentException('待办快照格式、层级或删除标记无效。');
        if (!is_array($items)) { throw $bad; }
        $map = [];
        foreach ($items as $i) {
            if (!$i instanceof \stdClass || count((array) $i) !== (property_exists($i, 'collapsed') ? 9 : 8)
                || (property_exists($i, 'collapsed') && !is_bool($i->collapsed)) || !is_string($i->id ?? null)
                || !trim($i->id) || isset($map[$i->id]) || !is_string($i->text ?? null)
                || !preg_match('/\S/u', $i->text) || !is_bool($i->completed ?? null)
                || !property_exists($i, 'deletedAt') || !property_exists($i, 'parentId')
                || ($i->parentId !== null && !is_string($i->parentId))) { throw $bad; }
            foreach (['position', 'createdAt', 'updatedAt'] as $field) {
                Input::integer($i->$field ?? null, $field, 0, 9007199254740991);
            }
            if ($i->updatedAt < $i->createdAt) { throw $bad; }
            if ($i->deletedAt !== null) {
                Input::integer($i->deletedAt, 'deletedAt', $i->createdAt, $i->updatedAt);
            }
            $map[$i->id] = $i;
        }
        $states = [];
        foreach ($items as $i) {
            if ($i->parentId === null) { continue; }
            $p = $map[$i->parentId] ?? null;
            if (!$p || $p->parentId !== null) { throw $bad; }
            if ($i->deletedAt === null) {
                if ($p->deletedAt !== null) { throw $bad; }
                $states[$p->id] = ($states[$p->id] ?? true) && $i->completed;
            }
        }
        foreach ($states as $id => $completed) {
            if ($map[$id]->completed !== $completed) { throw $bad; }
        }
        foreach ($old as $i) {
            $next = $map[$i->id] ?? null;
            if (!$next || $next->parentId !== $i->parentId
                || ($i->deletedAt !== null && $next->deletedAt === null)) { throw $bad; }
        }
    }
}
