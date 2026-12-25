# PersonalApiV2

## 1.4.0 待办同步

备份数据库和旧插件后，覆盖完整 PersonalApiV2 目录并在 Typecho 后台禁用再启用，新增 todo 和 todo_receipts 表。无需更新采集 Node。用户删除时同步清除其待办与回执。

共享 X-API-Key 认证。GET group=todo&type=snapshot 返回 listId、label、version、items 和可选查询参数 token 对应的 accepted 版本。POST group=todo&type=commit 接收 JSON 对象，包含 listId、version、唯一 token 和完整 items。服务端在 SQLite 事务中校验清单归属和版本、父子关系、删除标记，成功时递增版本。提交冲突或重复 token 返回 409，客户端应重新读取并核对回执。单次请求上限 512 KiB。测试命令为 php tests/todo.php <Typecho源码目录>。


独立的 Typecho 多用户 API 插件和 Python 采集 Node。与 `PersonalApi` 共存，使用独立入口与业务表，不导入旧插件数据、不兼容旧接口。1.3 版提供签到、月报/CSV、小日记、按需订阅采集、合并上报、按 IP 的 API 请求统计、交互式 API 测试脚本和后台控制面板；不包含壁纸、WebSocket 网关或历史监控曲线。

## 1. 目录与部署范围

```text
PersonalApiV2/
├─ PersonalApiV2/        唯一需要部署到 Typecho usr/plugins/ 的目录
│  ├─ Plugin.php         插件启用/禁用、设置入口和后台面板注册
│  ├─ Action.php         Typecho HTTP 请求/响应适配
│  ├─ bootstrap.php      显式加载业务文件
│  ├─ Core/             认证、输入校验、数据库、用户与路由
│  ├─ Sign/             签到规则、业务服务和导出
│  ├─ Diary/            北京时间当天记录、历史读取与管理员查询/删除
│  ├─ Node/             节点注册、最新结果接收与查询
│  └─ Admin/panel.php    Typecho 管理员控制面板
├─ node/                部署到每台被采集电脑
│  ├─ node.py
│  ├─ scheduler.py       统一到期时间、并行采集与批量上报
│  ├─ workers.py         可取消 HTTP 等待和不会阻止进程退出的后台工作线程
│  ├─ config.example.json
│  ├─ requirements.txt
│  └─ collectors/       system / gold / weather / port
├─ tests/               离线、真实数据库、HTTP/后台/并发验证
├─ api_tester.py         交互菜单，显示完整 URL / HTTP 头 / 正文 / 响应
├─ gold_9999_estimator.py  独立获取伦敦金与USD/CNY，折算9999参考价
├─ docs/Development.md  开发约束、数据结构和扩展步骤
└─ Readme.md
```

**不要将整个项目、node、tests、.tools 或真实 config.json 上传到网站。** `.tools` 仅是本地验证环境，发行包不包含它。

## 2. 环境与安装

服务端：Typecho 1.3、64 位 PHP 8.1+、SQLite 3.24+。支持 Typecho 的 `SQLite`、`Pdo_SQLite`/`Pdo\\SQLite` 适配器，不支持 MySQL。使用博客现有数据库文件，其文件及目录须可写。生产 PHP 关闭 `display_errors`，入口使用 HTTPS。

1. 将本项目内部的 **PersonalApiV2 文件夹**复制到博客的 `usr/plugins/`。
2. 确认路径为 `usr/plugins/PersonalApiV2/Plugin.php`。
3. 在 Typecho「控制台 → 插件」启用 **PersonalApiV2**。旧 PersonalApi 可以继续启用。
4. 点击插件「设置 → 打开 PersonalApiV2 控制面板」，也可从后台控制台菜单进入。
5. 输入用户备注，点击「新增用户并生成 Key」。立即复制完整 Key；后台之后只显示末八位。

新接口入口：

```text
https://你的域名/index.php/action/personal-api-v2
```

博客安装在子目录时保留子目录，例如 `/blog/index.php/action/personal-api-v2`，无需专门配置 URL 重写。

启用创建七张专属表，不访问旧插件的业务表。禁用只移除新接口和面板，保留数据。重新启用后 Key 和记录仍然有效。

### 并发请求返回 HTML 500 的排查

面板同时读取月历和单日记录时，如果一个请求返回 500、另一个成功，重试又成功，先检查 PHP 错误日志中是否有 `database is locked`。Typecho 默认 `Database Query Error` HTML 页在官方 1.3.0 源码中为 1057 字节；长度相同只是线索，仍需通过错误页类型或服务器日志确认。此类页面可能在 Typecho 初始化博客设置时产生，早于 PersonalApiV2 的 JSON 错误处理。

插件现在会给 SQLite 的读、写连接分别设置 3 秒锁等待；面板也会将两个窗口的小日记请求排队。若其他 Node/API 请求仍与 Typecho 初始化竞争，需要在博客根目录 `config.inc.php` 中，**数据库配置完成、`\Typecho\Db::set($db);` 之后**（早于 `\Widget\Init::alloc()`），添加以下配置，使初始化阶段的读连接也等待写锁。备份原配置后修改；不要把现有数据库连接配置或 Key 发到日志或聊天中。

```php
// SQLite: configure each connection before Typecho loads blog options.
if (in_array($db->getAdapterName(), ['SQLite', 'Pdo_SQLite', 'Pdo\\SQLite'], true)) {
    foreach ([\Typecho\Db::READ, \Typecho\Db::WRITE] as $operation) {
        $connection = $db->selectDb($operation);
        if ($connection instanceof \SQLite3) {
            $connection->busyTimeout(3000);
        } elseif ($connection instanceof \PDO) {
            $connection->exec('PRAGMA busy_timeout = 3000');
        }
    }
}
```

这里的 3 秒是连接级等待，单独执行一次 PRAGMA 不会永久生效。仅更新插件无法修复其运行前的 Typecho 初始化；不要通过打开生产站点的 `display_errors` 或全局 debug 来向客户端暴露数据库错误。

**从本项目 1.0 更新到 1.1：先禁用 PersonalApiV2，替换文件，再重新启用。** 启用时幂等新增订阅表和节点 IP/轮询/最后上报列，保留已有 Key、签到和节点数据；旧 PersonalApi 不需要停用。同时更新 Node 文件并重启，原 JSON 可继续使用，新增 `poll_interval` 省略时为 5。仅替换文件而不重新启用，会缺少新增表/列。

**更新到 1.2 同样需禁用 → 替换 → 重新启用。** 新增 usage 统计表，已有数据保留；统计从此版本开始累计，不回填过去请求。同步替换完整 Node 目录中的程序文件（含 workers.py）并重新运行，保留自己的 config.json。

## 3. 控制面板用法

**更新到 1.3：先禁用 PersonalApiV2 → 替换完整插件目录 → 重新启用。** 启用时幂等新增 diary 表及日期索引，已有 Key、签到、节点与统计保留。无需更新 Node 或更换 Key；小日记由客户端直接请求 API，不经过采集器。只替换文件而不重新启用会缺少日记表。

**1.3.1 新增节点只读概览：** `list/detail` 支持 `subscribe=0`，节点对象新增完整 `capabilities`，测试脚本菜单 18 可一键列出当前 Key 的所有节点与启用能力，后台节点列表新增能力和间隔列。从 1.3.0 更新不涉及数据库变化，替换完整插件文件和测试脚本即可，无需更新 Node；旧版本会忽略 subscribe 参数，需配套更新服务端后才能保证该菜单不创建采集需求。

顶部「当前 Key」下拉框统一确定下面所有数据的归属。选项为「用户备注 · …Key 末八位」，切换后展示对应签到和节点，不在每条节点上重复显示用户。

- **新增用户**：生成 64 位随机十六进制 Key；原文只在此次操作响应中展示，数据库保存 SHA-256 摘要。
- **更换 Key**：用户和数据保留，旧 Key 立即失效。需要更新所有 Node 和客户端。
- **删除用户及全部数据**：确认后删除该用户、Key、签到、节点及最新结果；其他用户与旧插件不受影响。数据库备份和外部日志不属于此删除范围。
- **签到管理**：初次进入不展示整月条目，点击年月「查询」后显示；可点「收起签到列表」。编辑每日时间保存，留空清除该侧，两侧均空删除当天记录。修正是精确覆盖。
- **功能数据列表**：按功能 ID 排列，来源列显示节点名称；每条功能可展开查看原始回报，显示间隔、采集/接收时间、订阅和错误状态。
- **节点列表**：位于功能列表下方，显示节点状态、可提供的功能 ID 和采集间隔、最后回复时间、最后数据上报时间及来源 IP。能力来自节点最近注册并启用的功能，尚未上报也可见；无启用功能时明确显示。IP 使用 REMOTE_ADDR，不信任 X-Forwarded-For；经反向代理时可能看到代理 IP，应在可信服务器配置中恢复真实地址。
- **小日记**：始终显示当前 Key 的总条目数。按某天、某月、某年查询，输入格式分别为 `YYYY-MM-DD`、`YYYY-MM`、`YYYY`，点击查询后显示列表，每页 50 条。管理员可确认删除任意日期的单条记录；没有补写或历史编辑入口。普通 API Key 仍只能操作当天记录。
- **API 说明**：签到、日记与节点的全部 API 默认折叠。面板查看缓存，不自动创建采集需求；可通过测试脚本或客户端发起需求。
- **API 请求统计**：按顶部 Key 筛选，每个 IP 一行，展示请求总数、失败次数和最后请求时间，展开查看各 HTTP 方法/API 的次数；包含查询、签到、CSV、注册、轮询和上报。每次 HTTP 调用计一次，多功能合并上报也计一次。不同 Key 的同一 IP 分开统计，更换 Key 保留统计，删除用户一并删除。

未通过认证、未进入认证阶段的请求单独放在「未认证 / 未识别用户的请求（全插件）」折叠区域。未知接口归入 unknown；统计不保存原始 Key、URL 查询参数、请求正文或逐次日志。后台页面访问不计数。IP 以 REMOTE_ADDR 为准，同一代理/NAT 后的客户端可能合并为一个 IP。

统计是累计汇总，不是计费账本；数据库不可用/繁忙、请求尚未进入插件或用户被并发删除时可能缺计，统计写入失败不改变原 API 结果。

所有后台操作要求 Typecho 管理员登录和表单 CSRF 校验。API Key 不授予后台权限。面板中显示的原始 JSON 经过 HTML 转义。

首次生成 Key 后不要重复提交创建表单；浏览器询问是否重新提交 POST 时应取消，使用顶部切换或 GET 地址重新进入面板。

## 4. Node 配置与运行

Node 使用 Python 3.10+，在需要采集的机器运行。服务端不需要 Python。

```sh
cd node
python -m venv .venv
# Windows 激活：.venv\Scripts\activate
# Linux/macOS 激活：source .venv/bin/activate
python -m pip install -r requirements.txt
python node.py --init config.json
```

编辑生成的 `config.json`：

```json
{
  "config_version": 1,
  "server": "https://xint.top/index.php/action/personal-api-v2",
  "key": "替换为控制面板生成的完整Key",
  "node_id": "初始化时自动生成的UUID",
  "node_name": "我的电脑",
  "allow_insecure_http": false,
  "poll_interval": 5,
  "collectors": {
    "system": {"enabled": true, "interval": 2},
    "gold": {
      "enabled": true,
      "interval": 60,
      "source": "minute",
      "api_url": "https://hq.sinajs.cn/list=hf_XAU,gds_AU9999,hf_XAG",
      "use_env_proxy": true
    },
    "weather": {"enabled": false, "interval": 300, "city": "Beijing", "lang": "zh"},
    "port": {
      "enabled": false,
      "interval": 30,
      "timeout": 3,
      "targets": [{"host": "127.0.0.1", "port": 443, "name": "本机 HTTPS"}]
    }
  }
}
```

- `server` 是完整 API 地址，不能附带 `group`、`type`、`key` 等查询参数。
- `--init` 独占创建文件，不覆盖现有配置。每台机器独立执行，不要复制另一台机器的 `node_id`。
- 同一 Key 下，节点 ID 固定，节点名称不能与其他 ID 重复；不同 Key 可使用相同名称。
- `collectors` 必须列出本版全部四个功能，使用布尔 `enabled` 控制。未知或遗漏功能报错。
- `interval` 为 1—86400 秒整数。启用功能还需存在有效订阅才采集；没有需求时只轮询 Server。
- `poll_interval` 是需求轮询周期，1—60 秒，默认 5。停止或新增需求通常在下一次轮询生效；网络失败时已有需求到期也会本地停止。
- 所有功能使用统一单调时钟起点；首次有需求立即采一份，之后按共同时间轴定期采集。system=2、gold=30 时，30/60 秒等共同到期任务合并回报。慢采集器并行运行，不阻塞后续系统采样，同一采集器不会重叠；错过周期不集中补采。批次过大时自动拆分以符合 512 KiB 限制。
- 配置修改后重启 Node。重新注册会更新能力，清除已禁用功能的旧结果。
- 所有采集器关闭时，Node 注册空能力后退出，不发送独立心跳。
- 默认仅使用 HTTPS。本机回环 HTTP 自动允许；确需其他 HTTP 测试地址时可显式开启 `allow_insecure_http`，该配置会让 Key 明文经过网络。

验证和启动：

```sh
python node.py --config config.json --check
python node.py --config config.json
```

运行中按 **Ctrl+C** 即可退出；Windows 的 Ctrl+Break 也支持。HTTP 等待会在主线程以 50ms 间隔检查停止信号，清理最多等待约 200ms，慢采集器不再阻止进程退出。停止后不启动新任务或重试，也不等待未完成的采样落库；已经到达 Server 的请求仍可能完成。

`--check` 只检查配置，不联系服务器或采集。运行后先注册并轮询需求，有需求才采集；临时网络错误退避重试，上报最多尝试三次，不建立历史积压队列。401、403、名称冲突或协议错误会停止 Node 并返回非零退出码。配置被拒绝时应修正配置再启动。

需要开机运行时，把以上启动命令配置到自己的 systemd/计划任务；工作目录及 Python 路径使用绝对路径。配置包含 Key，只交给可信用户读取。一个用户 Key 可以访问该用户全部业务，并非某个 Node 的专属只写凭证。

### 当前采集功能

| ID | 数据 | 注意事项 |
| --- | --- | --- |
| system | CPU、内存、分区、磁盘 IO、网卡速率、累计流量、负载、进程数、运行时间 | 首次磁盘/网络采样没有差值，速率可能为 0；Windows 磁盘映射依赖本机 WMI 可用性 |
| gold | 9999折算参考价、伦敦金、USD/CNY汇率、伦敦银 | 新浪分钟行情；参考价为元/克，金银为美元/金衡盎司，汇率为1美元对应人民币；各项保留行情时间 |
| weather | 当前天气及三天天气预报 | 沿用 wttr.in，受网络和上游可用性影响 |
| port | 配置目标的 TCP 可达性、延迟及统计 | 从 Node 所在网络探测；当前连接实现使用 IPv4 |

### Node 1.4.0：伦敦金、汇率与9999折算参考价

本次更新 **Node 和 assistant-panel**。将 `dist/PersonalApiV2-node.zip` 中完整 `node/` 程序覆盖到原目录，保留自己的 `config.json`、Key、节点 ID 与开关；安装依赖并重启。设置 `collectors.gold.source` 为 `minute`、`enabled` 为 `true`，间隔建议 60 秒。本目录配置已改为 minute，其余身份、开关和间隔保留原值。模板在发行包中会清除真实 Key。

**Server 不需要替换插件、重新启用或修改数据库。** 现有 `gold` 采集结果允许嵌套 JSON，汇率和折算字段已经可以原样转发；本次用真实 Typecho HTTP/SQLite 往返验证。后台展开 gold 原始回报即可查看全部数据。客户端继续请求：

```text
GET <ApiV2地址>?group=node&type=list&collectors=gold&client_id=你的客户端ID&ttl=120
X-API-Key: <用户Key>
```

一个 gold 采样内依次请求三个新浪入口：

- 伦敦金 XAU：`https://stock.finance.sina.com.cn/futures/api/jsonp.php/var%20_gold=/GlobalFuturesService.getGlobalFuturesMinLine?symbol=XAU`
- 伦敦银 XAG：同上，将 symbol 改成 XAG，保留原有白银采集能力。
- 在岸美元兑人民币：`https://vip.stock.finance.sina.com.cn/forex/api/jsonp.php/var%20_fx=/NewForexService.getMinKline?symbol=fx_susdcny&scale=1&datalen=1`

金银读取最新完整北京时间分钟记录，汇率读取 `fx_susdcny` 的 `c` 字段（1美元对应人民币），不使用 CNH 或倒数。公式为 `伦敦金 × USD/CNY ÷ 31.1034768`，Decimal 运算、四舍五入到 0.01 元/克。结果固定标为 **9999参考价（伦敦金折算）**，不包含国内溢价/折价和费用，不等同于上金所 Au99.99 实际报价。

同一回报的 `collectors.gold.data` 主要字段：

```json
{
  "metals": {
    "黄金_9999": {
      "name": "9999参考价（伦敦金折算）",
      "sell_price": 905.47,
      "last_price": 905.47,
      "estimated": true,
      "price_type": "derived",
      "unit": "元/克",
      "quoted_at": 1794466260,
      "gold_quoted_at": 1794466320,
      "fx_quoted_at": 1794466260,
      "fx_rate": 7.1,
      "troy_ounce_grams": "31.1034768",
      "stale": false,
      "high_price": null,
      "low_price": null,
      "today_price": null
    },
    "伦敦金(现货黄金)": {
      "sell_price": 3966.64,
      "unit": "美元/盎司",
      "quoted_at": 1794466320,
      "price_type": "minute",
      "stale": false
    }
  },
  "exchange_rates": {
    "USD_CNY": {
      "status": "ok",
      "base": "USD",
      "quote": "CNY",
      "rate": 7.1,
      "quoted_at": 1794466260,
      "stale": false
    }
  },
  "calculated_at": 1794466380,
  "partial": false
}
```

以上是字段示例，价格和时间仅作说明；实际还包括银、来源、带 +08:00 的 updated、公式及说明。`黄金_9999` key 为沿用客户端字段，但其语义现为折算参考价，所有 source 模式均如此；接入方应读取 estimated/price_type，不称其为沪金实时报价。汇率没有新增 collector ID，只订阅 gold 即可同时采集这几项；无需请求其他功能。

`collected_at` 是运行器本次采集时间，`calculated_at` 是计算时间，各源 `quoted_at` 才是实际行情时间。参考价 `quoted_at` 使用两个输入中较早的时间，另保留两个原始时间。超过 15 分钟或超前本机时间超过 5 分钟标记 stale，休市或同价时不会伪造新时间。分钟/折算值不开造每日高低/开盘价，这些字段为 null。

汇率失败时返回 rate=null 和具体 error，保留可用伦敦金，参考价不含 sell_price；伦敦金失败时仍可返回汇率；两者都失败整体 status=error。部分失败 data.partial=true，不使用固定汇率、旧采样或其他节点拼接补算。Panel 显示两行金价和美元兑人民币、采集与行情时间，过期源变色并暂停对应金价提醒；HTTP 失败保留上一整份快照并标异常，切换 Key 则清空。

| gold.source | 行为（1.4.0） |
| --- | --- |
| minute | 推荐；默认新浪 URL 未配置 source 时也选此项。直接获取 XAU/XAG 分钟行情和汇率，跳过受限的 hq.sinajs.cn |
| auto | 先访问原报价入口；已知默认入口 403 时切至分钟入口，冷却五分钟后重试；每次仍取汇率并计算参考价 |
| quote | 原报价入口，403 时最多同站重试一次；每次仍取汇率并计算参考价。自定义 api_url 默认此模式 |

旧 tmini 默认地址仅在内存规范化为新浪报价 URL，不重写配置。`api_url` 仍用于 quote/auto 原报价，不要改成分钟 URL；minute 的已验证 URL 固定在代码中。显式 source 保留原选择，已有 auto 建议手动改为 minute。`use_env_proxy` 缺省 true，只控制行情请求，不能影响 ApiV2 连接或泄露 Key。全程 HTTPS/TLS 校验、带财经 Referer，禁止执行上游 JSONP。

```sh
python3 node.py --diagnose-gold
# 对照：仅此诊断忽略环境代理，不读取配置、不连接ApiV2
python3 node.py --diagnose-gold --direct
python3 node.py --config config.json --check
python3 node.py --config config.json
```

诊断输出版本、实际文件路径、代理变量名称（隐藏值）、三个公开请求及行情/汇率。默认 minute，临时探测其他模式可加 `--gold-source auto` 或 `--gold-source quote`，该选项仅供诊断。Node 生产按需调度、合并回报和 Ctrl+C 退出保持原行为。

历史说明：1.3.0 切换新浪原报价，1.3.1 增加 403 诊断，1.3.2 增加分钟回退且当时不提供9999。1.4.0 按当前需求新增明确标注的折算参考价，不能继续按1.3.2解释该字段。

1.4.0 验证：61 项 Python 离线测试、264 项真实 SQLite/Pdo_SQLite 业务断言、两个适配器各 105 项真实 Typecho HTTP/后台/并发检查通过；Panel 15 项 Rust 测试、10 项前端状态测试、Vue/TypeScript 构建及 Edge 界面验证通过。本机用生产 GoldCollector 实际请求 XAU、XAG、USD/CNY，三个入口均 HTTP 200 并完成计算。没有连接生产 ApiV2，也未在远程 Linux 运行新版 Python；该机器可先执行 --diagnose-gold 验证自身网络。

## 5. API 约定

所有接口必须携带：

```http
X-API-Key: YOUR_KEY
```

新接口拒绝 URL 中的 `key` 参数。密钥不放到正文。服务端从 Key 得到用户身份，不接受客户端指定其他用户。查询结果统一只包含该用户数据。

成功通常是 `{"ok":true,"data":...}`，签到成功额外提供顶层 `timezone` 和 `msg`。错误统一为：

```json
{"ok":false,"error":{"code":"invalid_key","message":"Key 无效。"}}
```

| HTTP 状态 | 含义 |
| --- | --- |
| 400 | 参数错误、JSON 错误或 URL 含 key |
| 401 | Key 缺失、无效、已更换或用户已删除 |
| 404 | 接口/当前用户节点不存在，或节点尚未注册 |
| 405 | HTTP 方法错误，响应带 Allow；HEAD 无正文 |
| 409 | 节点名称重复或上报的功能未注册 |
| 413 | 请求体超过 512 KiB |
| 415 | 节点 POST 未使用 application/json |
| 429 | 同一用户活跃订阅达到 128 项，需释放或等待过期 |
| 500 | 内部错误，正文不包含 SQL、Key、路径或堆栈 |
| 503 | 数据库繁忙，可以稍后重试相同请求 |

响应使用 UTF-8、`Cache-Control: no-store, private`、`nosniff`。没有开放跨域 CORS；浏览器直接打开新 API URL 不会自动附带认证头，应由客户端代码/HTTP 工具调用。反向代理必须转发 `X-API-Key`，避免记录认证头，API 入口不应缓存。

下面的 curl 示例按 Bash 编写，`YOUR_KEY` 需替换；PowerShell 中可使用 `curl.exe` 并按其 JSON 引号规则调整。

### 5.1 签到与签退

```sh
curl -X POST -H 'X-API-Key: YOUR_KEY' \
  'https://xint.top/index.php/action/personal-api-v2?group=sign&type=in&timestamp=1792717200'

curl -X POST -H 'X-API-Key: YOUR_KEY' \
  'https://xint.top/index.php/action/personal-api-v2?group=sign&type=out&timestamp=1792749600'
```

上述时间仅为演示，实际必须传客户端打卡瞬间的 Unix 秒，例如 JavaScript `Math.floor(Date.now()/1000)`，不额外加八小时。参数放查询字符串，无需请求体。时间戳为非负十进制秒字符串，范围 0—253402271999；拒绝负数、小数、科学计数法和多余前导零。支持历史补传，不限制未来有效时间，需要客户端保证单位和时钟正确。

```json
{
  "ok": true,
  "timezone": "Asia/Shanghai",
  "msg": "签到时间：10.23 09:00:00，当前时间 09:00:01，当月平均工时：暂无",
  "data": {
    "day": "2026-10-23", "first_in": 1792717200, "last_out": null,
    "in_time": "09:00:00", "out_time": "", "seconds": null, "status": "缺签退"
  }
}
```

规则：一天一组，北京时间自然日，不自动把次日凌晨签退归入前一天。同日签到取最早、签退取最晚，支持乱序和重复调用。完整且签退不早于签到时，工时为 `max(签退 - 签到 - 3600, 0)`；零工时日计入平均。缺签到、缺签退、时间异常和未打卡日不参与平均。平均先累加整数秒再除有效天数，不先舍入每日小时。普通打卡不能撤销错误极值，使用后台精确修正。

### 5.2 月报与 CSV

```sh
curl -H 'X-API-Key: YOUR_KEY' \
  'https://xint.top/index.php/action/personal-api-v2?group=sign&type=report&year=2026&month=10'

# 纯文本月报
curl -H 'X-API-Key: YOUR_KEY' \
  'https://xint.top/index.php/action/personal-api-v2?group=sign&type=report&year=2026&month=10&format=text'

curl -H 'X-API-Key: YOUR_KEY' \
  'https://xint.top/index.php/action/personal-api-v2?group=sign&type=export&year=2026&month=10' \
  -o sign-2026-10.csv
```

`year` 为 1970—9999，`month` 为 1—12。默认 JSON 的 `data` 包含 `year`、`month`、整月 `days`、`valid_days`、`total_seconds`、`average_seconds`；未打卡日也列出，平均无有效日时为 null。文本为 Tab 分隔。CSV 是带 UTF-8 BOM 的五列文件，CRLF 换行，最后三行是有效天数、总工时、平均工时。

### 5.3 注册节点

```sh
curl -X POST -H 'X-API-Key: YOUR_KEY' -H 'Content-Type: application/json' \
  'https://xint.top/index.php/action/personal-api-v2?group=node&type=register' \
  --data '{"node_id":"my-fixed-node-id","node_name":"我的电脑","version":"1.0.0","collectors":{"system":{"interval":2},"gold":{"interval":60}}}'
```

注册只提交启用功能及间隔，不发送本地完整配置。`collectors` 必须为对象，允许空对象 `{}`，最多 32 个功能。功能 ID/节点 ID 为 1—64 位字母、数字、点、下划线、短横线，首位为字母或数字。名称最多 80 UTF-8 字节，区分大小写和不同 Unicode 字符。同一 ID 可以重新注册和改名，其他 ID 不能占用相同名称。

成功的 data 包含 node_id、registered 和当前采集计划 collectors，例如 `{"system":{"ttl":60}}`。没有需求时 collectors 为 `{}`，Node 保持空闲。

### 5.4 上报最新结果

```sh
curl -X POST -H 'X-API-Key: YOUR_KEY' -H 'Content-Type: application/json' \
  'https://xint.top/index.php/action/personal-api-v2?group=node&type=report' \
  --data '{"node_id":"my-fixed-node-id","collectors":{"system":{"status":"ok","data":{"cpu_percent":12.3},"error":null,"collected_at":1792717200}}}'
```

collectors 对象可以同时上报多个功能，同周期到期的采集器由 Node 自动合并；也可以只报一个，不影响其他功能。每项要求 `status`（ok/error）、`data`、`error`（null 或最多 2048 字节字符串）和 `collected_at`（整数 Unix 秒）。成功结果的 error 必须为 null；失败结果可令 data 为 null。

`collected_at` 是采样开始时间，`received_at` 由 Server 生成。客户端时间超过服务器未来五分钟会被拒绝。较旧的结果不会覆盖较新的结果，相同采样时间允许重试覆盖；客户端间隔最少一秒。Node 时钟需同步。Server 记录收到报告的最后联系时间，即使旧结果被忽略。

成功的 data 包含 node_id、received_at 和当前采集计划 collectors。Server 接受已注册能力的在途结果；实际停止采集由新版本 Node 执行，旧版 Node 不理解订阅计划，因此必须同步更新。

### 5.5 轮询采集计划

```sh
curl -X POST -H 'X-API-Key: YOUR_KEY' -H 'Content-Type: application/json' \
  'https://xint.top/index.php/action/personal-api-v2?group=node&type=poll' \
  --data '{"node_id":"my-fixed-node-id"}'
```

响应示例：`{"ok":true,"data":{"node_id":"my-fixed-node-id","collectors":{"system":{"ttl":55},"gold":{"ttl":55}}}}`。ttl 是剩余秒数，不是每次轮询自动延长；需求由客户端查询续订。无需求时 collectors={}。轮询更新最后联系/IP，不修改最后数据上报时间，不需要另一套心跳接口。

### 5.6 查询节点与按需订阅

只查看当前 Key 下所有节点状态和可提供的信息，使用现有 `list` 接口的只读模式：

```sh
curl -H 'X-API-Key: YOUR_KEY' \
  'https://xint.top/index.php/action/personal-api-v2?group=node&type=list&subscribe=0'
```

每个节点返回 `node_id/node_name/activity/ip/last_seen/last_report_at`、完整 `capabilities` 和最新 `collectors`。例如 `"capabilities":{"system":{"interval":2},"gold":{"interval":30}}` 表示该节点可提供 system 和 gold，配置采集间隔分别为 2 秒和 30 秒；实际采集仍取决于有效订阅。没有首次回报时，能力仍返回，功能结果为 pending。

`subscribe=0` 不新增、续订、释放或清理采集订阅，也不改变节点最后联系时间；IP 请求统计仍正常计数。不传 collectors 即返回所有启用功能；若传 collectors，仅筛选结果数据，capabilities 始终完整。也适用于 `detail&node_id=...`。只读查询不代表实时触发采集，数据新鲜度查看 stale 和 collected_at。这里的“所有”仅限当前 Key 对应用户。

需要采集数据并续订时，继续使用原查询方式（默认 `subscribe=1`）：

```sh
curl -H 'X-API-Key: YOUR_KEY' \
  'https://xint.top/index.php/action/personal-api-v2?group=node&type=list&collectors=system,gold&client_id=desktop&ttl=60'

curl -H 'X-API-Key: YOUR_KEY' \
  'https://xint.top/index.php/action/personal-api-v2?group=node&type=detail&node_id=my-fixed-node-id&collectors=system,gold&client_id=desktop&ttl=60'
```

列表 `data` 为节点 ID 到节点对象的映射，无节点时为 `{}`；详情 `data` 为单个节点对象。

查询只在 collectors 中返回选择的功能，保留节点基本信息及完整 capabilities。ID 使用逗号分隔，最多 32 个，准确 ID 是 `gold`；空格会去除，重复项合并，非法格式拒绝。合法但节点不提供的 ID 不返回，也不会启动其他功能。

| 参数 | 含义 |
| --- | --- |
| subscribe | 0=只读；1=查询并订阅（默认）；只接受字符串 0 或 1。只读时 client_id/ttl 不参与处理，collectors 仅筛选返回结果 |
| collectors 省略 | 返回全部功能，并订阅本范围全部启用功能 |
| collectors=system,gold | 只返回并订阅这两项 |
| collectors=（空字符串） | 释放本客户端在该查询范围的订阅，返回节点基本信息及空功能对象 |
| client_id | 客户端稳定标识，省略为 default；不同客户端务必不同，重试/刷新复用 |
| ttl | 5—300 秒，默认 60；客户端以小于 ttl 的间隔查询以续订 |

上表 collectors/client_id/ttl 的订阅行为均以 subscribe=1 为前提；subscribe=0 且 collectors 为空只会返回空功能结果，不释放需求。capabilities 只描述节点当前注册并启用的功能，不包含本机配置关闭的采集器；无能力节点返回 {}。

订阅键为 `(用户, client_id, 查询范围)`：list 是该用户全部节点，detail 是指定 node_id；同一键的新列表替换旧列表，多个键按并集合并。若客户端由 list 改为 detail，旧 list 订阅需单独释放或等待 TTL，否则它仍可能要求采集全部功能。其他客户端仍在订阅的功能不能被当前客户端停止。

查询立即返回最新缓存并续订，不占住 PHP 等待采集。首次可能 pending，Node 最迟在下一次轮询后开始采集，稍后再次查询获取结果。停止查询后需求到期自动失效；主动释放通常下一次 Node 轮询生效，已开始的采集可能完成，但取消后不再启动新采集。

```json
{
  "node_id": "my-fixed-node-id", "node_name": "我的电脑", "version": "1.0.0",
  "first_seen": 1792717200, "last_seen": 1792717201, "activity": "active",
  "capabilities": {"system": {"interval": 2}, "gold": {"interval": 30}},
  "collectors": {
    "system": {
      "interval": 2, "max_age": 15, "status": "ok",
      "data": {"cpu_percent": 12.3}, "error": null,
      "collected_at": 1792717200, "received_at": 1792717201, "stale": false,
      "subscribed": true,
      "raw": {"status":"ok","data":{"cpu_percent":12.3},"error":null,"collected_at":1792717200}
    }
  }
}
```

每个功能在“接收时间或采集时间任一距当前超过 `max(15, interval*3)`”时 `stale=true`。未收到首次结果时 status=pending、raw=null。节点 activity 根据 poll_interval 和 last_seen 推断，超过 `max(15,poll_interval*3)` 为 stale，无启用能力为 disabled。节点额外含 ip、poll_interval、last_report_at；轮询活跃不代表采集数据新鲜。

### 5.7 交互式 API 测试脚本

在项目根目录运行（只需要 Python 和 httpx）：

```sh
python -m pip install httpx
python api_tester.py
# 可选：从现有 Node JSON 读取 server/key
python api_tester.py --node-config node/config.json
```

菜单包含签到、签退、JSON/文本月报、CSV 导出、功能列表/节点详情、注册、单项/多项合并回报、释放订阅、连续查询续订和 Node 计划轮询，以及日记菜单 13—17。**菜单 18「所有节点状态与采集能力」无需再输入参数**，直接使用只读 list 查询，完整打印 URL、请求头和原始 JSON 后，再简要列出每个节点的名称/ID、状态、IP、北京时间最后回复/上报、功能 ID 及间隔。菜单 5/6/10 继续用于订阅采集数据；菜单 18 不续订。

选择菜单后，脚本发送真实请求，并显示构造完成且实际发送的 URL、所有 HTTP 请求头、JSON 正文、响应状态/响应头/结果。连续查询用 Ctrl+C 返回菜单。

按要求完整显示 X-API-Key；不要分享含真实 Key 的终端输出。脚本不自动执行菜单外操作，不保存密钥，不跟随跳转。CSV 可选择保存，已有文件不会覆盖。手动注册测试节点时使用单独 node_id/名称，避免覆盖正在运行节点的能力。

### 5.8 独立测试上游金价接口

`gold_api_tester.py` 使用 **Python 3.9+ 标准库**，无需安装依赖或填写 Key，直接测试新浪行情、Gold API、Standard Bullion。它独立于 Node 与 PersonalApiV2，不读取现有配置。

该独立脚本中的新浪选项仍测试原 hq.sinajs.cn 报价入口；当前 Node 的分钟入口与回退行为通过 `node.py --diagnose-gold --gold-source minute` 或 `--gold-source auto` 验证。独立脚本原入口 403 不代表分钟入口也失败。

```sh
python gold_api_tester.py
# 菜单：1 新浪，2 Gold API，3 Standard Bullion，4 全部，0 退出

# 直接采样两次，间隔 30 秒，比较价格及上游行情时间
python gold_api_tester.py --provider all --rounds 2 --interval 30

# 单次测试并打印原始响应
python gold_api_tester.py --provider sina --rounds 1 --raw
```

每次显示完整请求 URL、脚本设置的 HTTP 头、HTTP 状态、请求耗时、接收时间、响应缓存头、SHA256、报价和北京时间的上游行情时间。Gold API 的金、银分别请求 XAU/XAG，因此全部测试每轮共四次 HTTP 请求。新浪使用 Referer 和 GB18030 解码，JSON 接口使用 UTF-8 解码，均保持证书校验。

比较分别报告价格是否变化、行情时间是否推进或倒退。原始响应的 SHA256 仅供对照，不能单独判断价格变化；休市、短时间没有成交或上游缓存时，价格不变可以是正常结果。国内 Au99.99 为人民币/克，国际金银为美元/金衡盎司；Standard Bullion 是该商家的 bid/ask，不能与其他来源的参考价混为同一报价。

默认两轮、间隔 30 秒，多轮间隔至少 30 秒；`--timeout 12` 设置单次网络操作超时，`--raw` 显示原始响应，`--ca-file trusted-ca.pem` 可指定可信 CA 文件。Ctrl+C 结束测试；接口失败继续测试剩余来源。命令行模式全部请求及解析成功返回 0，存在失败返回 1，中断返回 130。输出使用 UTF-8。

离线解析及比较检查：`python -m unittest discover -s tests -p test_gold_api_tester.py -v`。

### 5.9 伦敦金与汇率折算9999参考价

独立脚本 `gold_9999_estimator.py` 使用 Python 3.9+ 标准库，不需要依赖、API Key 或配置文件。默认通过新浪的两个分钟行情接口获取伦敦金 XAU（美元/金衡盎司）和在岸美元兑人民币 USD/CNY（1 美元对应多少人民币），计算 `伦敦金 × USD/CNY ÷ 31.1034768`，金额以 Decimal 运算并四舍五入到分。

```sh
python3 gold_9999_estimator.py
# JSON 输出，便于其他程序读取；金额为十进制字符串
python3 gold_9999_estimator.py --json
# 汇率接口受限时，只手动指定汇率，伦敦金仍自动获取
python3 gold_9999_estimator.py --fx-rate 7.2
# 完全离线演算，示例结果925.94元/克，并非当前市场报价
python3 gold_9999_estimator.py --gold-price 4000 --fx-rate 7.2
# 显示公开请求的 URL、请求头及 HTTP 状态；不使用环境代理
python3 gold_9999_estimator.py --verbose --direct
```

输出名称固定为“9999参考价（伦敦金折算）”，附 estimated=true、金价及汇率各自的北京时间、来源、计算时间和公式。折算不含国内溢价/折价与费用，不等同于上金所 Au99.99 实际成交价。数据超过15分钟或时间明显超前会提示，不将计算时间冒充行情时间；手动输入的数据时间标为未知。休市时仍可能返回旧行情，应读取提示和原始时间。

请求或解析失败会报错退出，不用固定汇率/旧价格兜底；--json 模式失败返回 ok=false，不提供虚构金额。每个网络操作默认超时12秒，可用 --timeout 设为0到60秒之间的正数。TLS 保持校验，必要时 --ca-file 指定可信 PEM；Ctrl+C 退出。该脚本独立运行，不会注册 Node 或上报到 ApiV2。维护时不得执行 JSONP，只解析预期变量的 JSON 包装；汇率读取 fx_susdcny 的 c 字段，不混用 CNH 或把汇率取倒数。离线检查：`python -m unittest discover -s tests -p test_gold_9999_estimator.py -v`。

## 6. 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 插件启用失败 | 确认 SQLite 适配器、PHP 位数/版本、数据库及目录权限；本版不支持 MySQL |
| API 401 | Key 是否完整、是否已更换/删除，代理是否转发 X-API-Key |
| API 404 / 返回 HTML | 确认启用了新插件，地址为 personal-api-v2；保留博客安装子目录 |
| Node 409 | 同一 Key 下名称重复，或功能配置与注册不一致；检查 node_id 和配置后重启 |
| 注册后没有数据 | 注册后默认空闲；先用客户端/测试脚本订阅所需 ID，再次查询；检查 enabled 和对应 Key |
| 数据过期但 Node 在运行 | 检查采集耗时、上游超时、本机时钟和上报错误 |
| 新浪金价 HTTP 403 | 运行 node.py --diagnose-gold 及加 --direct 的对照；确认实际文件路径、Node 版本及该机器的出口访问；与 ApiV2 Key 无关 |
| API 503 | 数据库被占用；稍后重试，避免过多节点高频写入同一个博客 SQLite |
| 后台保存失败 | 刷新页面以更新登录/CSRF 状态，确认选中的 Key，检查时间格式 |
| 月报小时不符合直觉 | 每个完整日固定扣一小时，跨日不合并；缺卡不参与平均 |
| API 请求统计暂时不可用 | 更新到 1.2 后重新启用插件以创建 usage 表 |
| Ctrl+C 后仍是旧行为 | 确认替换了 node.py、workers.py 等全部新程序文件，并从终端运行最新入口 |

没有历史监控存储，不能从最新结果恢复过去数据。Key 删除是应用层数据库记录删除，不承诺擦除 SQLite 空闲页或已有备份。

## 7. 验证和后续开发

1.3.1 节点概览验证：`tests/run.php` 在两个 SQLite 适配器共 258 项断言通过，两个适配器共 202 项真实 HTTP/后台/并发检查通过，`test_api_tester.py` 的 5 项测试通过。新增覆盖只读查询不改变订阅、完整能力不受数据筛选影响、首次上报前能力可见、后台能力列以及菜单 18 的无额外参数查询和文字概览。

1.3 日记新增验证：`php tests/diary.php /path/to/typecho-1.3.0`，使用两个真实 SQLite 适配器，包含北京时间午夜边界、只读历史、管理员删除、重复请求、版本冲突、分页、用户隔离与删除。`tests/integration.py` 同时验证五个日记接口、真实管理员日/月/年查询、CSRF、总数、历史删除和 IP 统计；`api_tester.py` 的 **13—17** 菜单可交互测试日记接口。

详见 [docs/Development.md](docs/Development.md)。基本命令：

```sh
python -m unittest discover -s tests -p 'test_*.py' -v
php tests/run.php /path/to/typecho-1.3.0
python tests/integration.py --php /path/to/php --typecho /path/to/typecho-1.3.0 --adapter SQLite
python tests/integration.py --php /path/to/php --typecho /path/to/typecho-1.3.0 --adapter Pdo_SQLite
```

PHP 测试需要 sqlite3、pdo_sqlite 扩展；集成测试还需 mbstring、Python httpx、本机回环网络和子进程权限。可用 `--php-ini /path/to/php.ini` 指定验证配置。测试使用独立临时站点和数据库，仅监听 127.0.0.1，不读取来源目录的 config.inc.php，不调用线上服务。失败时保留 `.tools/integration-*` 诊断目录。

1.3 实测：PHP 8.4.27 x64 + 官方 Typecho 1.3.0，两种 SQLite 适配器共 309 项业务/API/日记断言、188 项真实 HTTP/后台/并发检查，以及 16 个 Python 离线测试通过。包含十四个接口的成功/失败计数、日记当日规则、后台查询/历史删除、IPv6 归一化、Key 隔离/轮换/删除、四进程 80 次统计递增、统计锁失败不影响 API，以及子进程 SIGINT 中断注册/轮询/采集/关闭/真实 HTTP 卡住的五种场景。保留原有表升级、订阅、调度和真实 Node 采集回归。没有实际运行 PHP 8.1 或 Nginx/Apache，也没有在线调用第三方金价/天气数据源。

部署包可在本目录执行 `python package.py` 生成，输出为 `dist/PersonalApiV2-plugin.zip`、`dist/PersonalApiV2-node.zip` 和 SHA256SUMS.txt。打包按源码白名单进行，不包含真实 config.json、测试站点、PHP 工具或缓存。插件包解压后仅将其中 PersonalApiV2 文件夹上传至 usr/plugins。

部署自己的站点后仍应检查一次插件启用、后台 Key、Node 上报和客户端 Header 转发。

## 8. 小日记接口与规则

入口仍为 `/index.php/action/personal-api-v2`；所有请求携带 `X-API-Key: YOUR_KEY`。写接口正文为 JSON，设置 `Content-Type: application/json`。

| 方法 | 查询参数 | 正文 / 结果 |
| --- | --- | --- |
| GET | `group=diary&type=month&year=2026&month=10` | 返回 `year/month/count/days`；每天含 `date/count/preview`，最多三条预览，每条前 100 字 |
| GET | `group=diary&type=day&date=2026-10-29` | 返回 `date/count/items`，按创建时间及插入顺序展示全部记录 |
| POST | `group=diary&type=create` | `{"id":"client-generated-id","date":"2026-10-29","content":"发生的小事"}` |
| POST | `group=diary&type=update` | `{"id":"client-generated-id","version":1,"content":"修改后的内容"}` |
| POST | `group=diary&type=delete` | `{"id":"client-generated-id","version":2}` |

日期示例需替换为实际日期。年份支持 1970—9999。写操作的 `date` 及目标记录日期必须是 Server 判定的北京时间自然日；不能通过客户端时间戳、额外参数或修改 date 来补写/挪动历史条目。`update/delete` 根据已保存日期检查，不采信正文中的 date。

响应为 `{"ok":true,"data":{...}}`，data 总是包含 `timezone:"Asia/Shanghai"`、`today`、`server_time`（Unix 秒）和 `total_count`（当前用户全部日期未删除条目的数量）。总数不是历史累计新增次数；删除即减少。月历 `count` 为该月数量，日期 `count` 为当天数量。

每条 item 含 `id/date/content/created_at/updated_at/version`。正文纯文本、最多 2000 个 Unicode 字符。`id` 为 1—64 位字母数字/点/下划线/短横线，首位为字母数字；推荐 UUID 或加字母前缀的 nanoid。相同新增重试必须复用相同 ID 和原正文，不要每次重试生成新 ID。

新增重复请求不会生成第二条；相同 ID 携带不同初始正文返回 409。更新采用 version 乐观锁，成功后版本加一；相同更新/删除的紧接重试可以安全重放，版本冲突返回 `409 entry_conflict`。只允许当天写入，跨午夜重试前一天的写操作仍返回 `403 day_read_only`。未知/他人记录返回 404。

删除清除正文并保留最小去重墓碑，避免失败重试将已删除记录重新创建；墓碑不进入列表、预览及总数。删除用户会物理清除该用户全部日记及墓碑，轮换 Key 保留数据。后台管理员删除历史是独立会话权限，不暴露为普通 API 参数。

本功能没有 Node 采集、订阅或常驻网关。助手插件仅按需读取，记录不写入客户端本地文件；后台删除后客户端刷新即可同步。新增五个 API 自动计入当前用户的 IP 请求统计。
