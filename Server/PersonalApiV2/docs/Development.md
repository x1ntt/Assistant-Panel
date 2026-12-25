# 开发与维护约定

## 架构边界

本目录是独立插件与采集客户端；原 `Server/PersonalApi`、`Server/mimoclaw_workspace` 不参与运行，不修改其源码或业务表。不要引入旧插件接口兼容、旧插件数据导入、壁纸或常驻 WS 服务。1.1 起 Node 按客户端有效订阅采集，统一调度批量上报；无需求时只低频询问计划。

- `Action.php` 只适配 HTTP，限制请求大小，设置无缓存/安全响应头。
- `Core/Api.php` 显式定义 group/type/方法白名单，认证并分派。禁止由用户参数构造类名、文件路径或任意方法调用。
- `Core/Users.php` 是创建、认证、轮换、删除用户的唯一入口。
- `Core/Usage.php` 负责按用户/IP/方法/接口的累计统计；Api::handle 统一统计所有 dispatch 返回路径，不能在各业务分支重复计数。
- `Core/Database.php` 负责 Typecho SQLite 连接、表名引用、值转义、事务和当前身份校验。
- `Sign/Rules.php` 是无框架纯规则，`Sign/Service.php` 负责存取，`Formatter.php` 负责文本/CSV。
- `Diary/Rules.php` 是日期、纯文本和北京时间规则；`Diary/Service.php` 负责独立条目、预览、总数、去重、版本检查以及管理员查询/删除。时钟可注入，仅供确定性的午夜测试，HTTP 参数不能替换时钟。
- `Node/Service.php` 处理注册能力、合并最新结果、时间戳顺序及过期推断。
- `Node/Demand.php` 负责功能筛选、客户端订阅替换/合并、过期与计划。后台 list() 只查看，不续订。
- `node/scheduler.py` 为独立可测试的单调时钟调度器；同批到期的采集并行执行，完成后合并。poll/report 的返回计划由 node.py 应用。
- `node/workers.py` 使用 Future 接口的 daemon 工作线程，HTTP 串行运行于单独后台线程，主线程每 50ms 检查停止信号。不要换回退出时会自动 join 的 ThreadPoolExecutor。
- `Admin/panel.php` 通过 Typecho 管理员会话鉴权，使用同一业务服务，不能绕过用户检查直接写业务表。
- `node/collectors` 中每个采集器本机执行，服务器不能向 Node 下发 shell 命令或自定义代码。

## 数据表

所有表名为 `Typecho实际前缀 + personal_api_v2_ + 后缀`，标识符双引号引用；使用固定后缀白名单，绝不使用请求参数构造表名。

| 后缀 | 主键/约束 | 内容 |
| --- | --- | --- |
| users | 自增 id；key_hash 唯一 | label、SHA-256 Key 摘要、末八位、创建时间 |
| sign | (user_id, day) | 最早签到、最晚签退、修改时间 |
| nodes | (user_id, node_id)；(user_id, node_name) 唯一 | 名称、版本、启用能力 JSON、首次/最后联系 |
| snapshots | (user_id, node_id, collector_id) | 采集时间、接收时间、原始结果 JSON |
| demands | (user_id, client_id, scope) | collectors_json（null=全部，数组=指定功能），expires_at；scope 空串为全部节点，否则为 node_id |
| usage | (user_id, ip, method, endpoint) | request_count、error_count、last_requested_at；user_id=0 为未识别用户请求 |
| diary | (user_id, entry_id)，索引 (user_id, day, deleted_at) | day、content、create_hash、created_at、updated_at、version、deleted_at |

节点表在 1.1 增加 last_ip、poll_interval、last_report_at；Database::install 在同一事务中通过 PRAGMA table_info 检测并补列，可以重复启用。不要在每次 API 请求中执行 DDL，文件更新后应禁用/启用插件以运行升级。

1.2 启用时新增 usage 表。统计不记录 Key、请求 URL、正文和任意端点字符串；endpoint 只取 Api::METHODS 白名单，其他统一 unknown；HTTP 方法也使用白名单。IPv6 经 inet_pton/inet_ntop 归一化。

user_id 是内部身份；Key 轮换不改变 user_id。AUTOINCREMENT 防止删除后的 ID 被重新使用。业务记录不保存完整 Key。节点名称按 SQLite 默认二进制比较：不同大小写/Unicode 序列视作不同名称。

`snapshots` 只有最新结果，不写历史。每项原始结果保存一次；API 中 raw 与展开字段来自同一 JSON。禁用功能重新注册时删除其旧 snapshot；未上报的启用功能返回 pending。重复/较旧报告不制造多条记录。

## 并发与用户隔离：必须保持的不变量

1. 所有业务查询都包含认证用户的 user_id；节点 ID 本身不能授予访问权。
2. 业务写入必须在 `BEGIN IMMEDIATE` 内重新 `requireUser(identity)`，包括核对认证时的 key_hash。Key 在认证后、写入前轮换或删除时，旧身份仍不能落库。
3. 后台使用 `['id'=>选中用户]` 调用相同服务；管理员权限和 CSRF 校验必须先完成。
4. 删除用户在同一事务中删除 usage/demands/snapshots/nodes/sign/diary，最后删除 users。不依赖连接是否开启 SQLite foreign_keys。统计在业务完成后执行，事务内仍需检查父用户存在，避免并发删除后留下孤儿统计。
5. 新增用户关联业务表时，必须同时加入 `Users::delete` 的删除范围和隔离/删除回归测试，否则不得交付。
6. 事务内不执行 HTTP、采集、渲染和文件 IO；保持写锁短。忙错误返回 503，客户端可重试。
7. 节点上报按采集器更新；不得读出整节点 JSON 后整体回写，防止不同线程互相覆盖。
8. 同一节点身份不能同时用于两台机器，复制配置时生成新 UUID。当前协议不会识别持同一 ID/Key 的克隆进程。

## 签到规则与后台修正

普通打卡是原子的同日 MIN(first_in)/MAX(last_out)，不会清除另一侧。DateTimeImmutable 使用明确的 Asia/Shanghai，不依赖博客时区。支持时间戳范围沿用纯规则；月报 year 从 1970 开始。

后台修正是精确替换两侧，包括留空清除；空两侧删除当天行。`input type=time` 可能提交 HH:mm 或 HH:mm:ss，服务均接受并严格验证。之后收到普通打卡仍会按最早/最晚规则合并，管理员修正不锁定该日；修复历史数据后不要让旧客户端再次补传同一错误值。

不要把后台修正暴露为普通 Key 的任意用户修改接口。JSON 中的合法零工时是 0，缺卡是 null，不可混同。

## 日记维护约束（1.3）

- 所有 Key 写入在事务内以服务端当前北京时间检查日期。create 明确要求 date，跨午夜保留原日期并拒绝，禁止静默归入今天；update/delete 只检查数据库中的 day，不允许移动记录日期。
- 历史条目只能通过 `Admin/panel.php` 的管理员登录、CSRF、选中 user_id 与确认流程调用 `adminDelete`。Api 白名单绝不能接受 `adminDelete` 或客户端传入的“管理员”标志。后台没有补写或历史更新入口。
- create_hash 固定为最初 date + NUL + content 的 SHA256，更新不能改它。重复 create 返回当前版本，不能回滚已编辑内容。删除清空 content 并保留墓碑，防止同 ID 再创建；统计、查询必须排除 deleted_at 非空行。
- 更新和删除要求 version。相同更新的紧接重放可返回已提交结果，其他旧版本一律 409；不默默覆盖其他客户端。事务重查 requireUser，Key 轮换与删除用户不留在途写入漏洞。
- 单日列表按 created_at、rowid 排序；后台按日/月/年查询每页 50 条。月历仅取每天三条、每条前 100 个字符的预览，避免发送整月全文。总数是该 user_id 所有有效记录，不是本月数量，也不是累计新增次数。
- 启用时新增 diary 表与日期索引，schemaVersion=4；API 请求不执行 DDL。新增文件必须同时登记 bootstrap.php，发布前重新打包。
- 客户端 `modules/personal_api.rs` 提供独立的按需命令；共用原 api-dashboard.connection 设置以保留已有配置，保存仍通过 gold_monitor 的事务式设置路径，发 personal-api:connection-changed 事件。日记内容只存在服务端和 UI 内存，不写本地 Tauri Store 或日志。
- 客户端通过 generation 丢弃连接切换后的旧响应，通过请求序号避免快速切日期回填旧列表。跨窗口只广播无正文 diary:changed；禁用后不发新请求，已发送请求不能假装已取消。前端普通时钟只用于日期显示，服务端是写权限的最终依据。
- 回归：`php tests/diary.php TYPECHO_SOURCE`、现有 `tests/run.php`、两个适配器的 `tests/integration.py`。前端可运行 diary/model.test.mjs 与 tests/diary-ui 浏览器验证，详见客户端 README。

## 增加功能分组

1. 新建独立业务目录，写纯规则与服务，业务数据都关联 user_id。
2. 在 Database 表白名单/建表流程中添加自己的表；以后改现有结构应加入 schema 版本和明确升级步骤，不只依赖 CREATE TABLE IF NOT EXISTS。
3. 在 Api 的方法白名单及分派中显式添加分组；统一 Header 认证、JSON 错误和响应头。
4. 在控制面板顶部当前身份范围内展示数据，新增管理员修改操作要校验 CSRF 和选中用户。
5. 在用户删除逻辑加入新数据清理。
6. 补充 Readme、面板折叠的 API 说明、隔离/轮换/删除和真实 HTTP 测试。

## 增加采集器

1. 在 `node/collectors/` 实现 `Collector` 子类，注册到 `COLLECTOR_REGISTRY`，使用长期稳定的功能 ID。
2. `collect()` 返回 `data` 及可选 status/error；运行器统一补 collected_at，处理不可序列化值及错误。
3. 将完整配置加入 config.example.json，并在 load_config 中添加必要的严格校验。现有配置需补新字段，--check 会提示缺少功能。
4. 采集器可能耗时，要有超时；同一实例不重叠调用，可保存差分采样状态；暂停后的首次速率可能是暂停期间的平均差分。
5. 服务器允许注册合法新 ID，无需硬编码新采集器类型。能力仅允许上报间隔，不应发送完整本机配置或秘密。
6. 新增离线测试：mock 外部 HTTP/socket，测试中不得探测真实第三方或内网目标。

### 新浪金价与汇率维护（Node 1.4.0）

- `node/collectors/gold.py` 负责获取 XAU/XAG、USD/CNY 与 Decimal 折算。所有 source 模式的 `黄金_9999` 均为 `estimated=true/price_type=derived` 的参考价；名称必须含“参考价/折算”，不得冒充上金所报价。历史1.3.2没有折算字段，当前以此说明为准。
- 保留 metals 原键及 sell_price/unit 契约，新增 `data.exchange_rates.USD_CNY`、`calculated_at`、`partial`。FX 为 base=USD/quote=CNY、每美元的人民币数，读取 fx_susdcny 的 c；禁止换成 CNH、倒数或固定汇率。金衡盎司固定 Decimal("31.1034768")，round half up 到分；不要推算日内 OHLC。
- `_get` 只请求本机代码/配置内 URL，不接受 Server 下发代码。Sina Referer/UA、GB18030、2 MiB 上限、TLS 校验及不跟随重定向保留，PersonalApiV2 Key 绝不发给第三方。use_env_proxy 只影响采集器，不更改全局代理或 ApiV2 认证。
- JSONP 仅严格提取预期 _gold/_fx JSON 包装，不 eval、不执行注释或尾随 JS。XAU/XAG 首条元数据行10列，其余6列；按完整北京时间核对HH:mm并选最新，拒绝空/格式变化/非正/NaN/布尔价格。FX 使用完整 d 时间及 c 值；不能假设新浪其他 symbol 使用相同结构。
- 新配置 minute，缺省默认新浪 URL 也用 minute，自定义 URL 缺省 quote；显式 auto/quote/minute 不改写。旧 tmini 地址仅在内存规范化。auto 对已知默认入口403才跨域回退，单调时钟冷却300秒；quote 保留最多一次同站重试，自定义 URL 不改写。
- 计算和上传在同一次 gold 样本中，参考价引用该样本的金价/汇率时间和数值，不拼接跨周期/跨节点数据。参考价 quoted_at=min(两个输入)，另保留 gold_quoted_at/fx_quoted_at；运行器 collected_at 与 calculated_at 均不能冒充行情时间。超过900秒/超前300秒标记stale。
- FX失败仍返回伦敦金，FX错误对象rate=null；XAU失败仍可返回FX；参考价失败保留estimated/error但不发布价格。二者都失败整体error，不能把只有银成功当成gold成功。Decimal异常不得丢弃其他可用项。
- Server 对collector.data原样存储/返回，不需要新增表、列、collector ID或API。PHP tests/run.php与真实Typecho tests/integration.py验证嵌套值、bool、null、原始回报、时间、筛选与用户隔离；API测试脚本现有gold查询可检查全部字段。
- Panel gold_monitor.rs 解析同份节点JSON中的两种金价与FX，按传输新鲜度、有效状态、未过期输入数量、完整度、采样时间排序；禁止从不同节点拼价。每项行情独立900秒有效期，过期源不触发提醒；UI计时器覆盖轮询间隙，网络失败保留整份旧样本并标异常，连接/Key切换全部清空。前端 MarketData.vue 供主卡片和悬浮窗复用。
- `--diagnose-gold [--direct] [--gold-source minute|auto|quote]` 必须在load_config前分派，不读身份/Key，不连接ApiV2；代理只输出名称。独立 gold_9999_estimator.py 仍为标准库工具，JSON输出协议与Node不同，不依赖Node配置。

1.4.0 已验证61项Python测试、264项两适配器业务断言、210项真实HTTP/后台/并发检查；Panel有15项Rust及10项状态测试、构建和独立Edge交互验证。本机实际采集三个新浪入口HTTP200；远程Linux只在此前确认过XAU的curl，不能据此承诺其他出口或长期可用性。打包只包含白名单文件，config.json不入包，config.example.json的Key强制替换为占位符。

## 安全与错误输出

新 API 只接受 X-API-Key；后台不在下拉框、页面脚本或文档 URL 嵌入完整 Key。Key 使用安全随机数生成，高熵密钥摘要 SHA-256 不等同于用户口令哈希方案。后台显示原始 JSON 必须转义，不能拼为 innerHTML。

API 内部错误只记录固定错误代码；不得记录 SQL、密钥、完整请求 URL 或上报正文。生产 display_errors=Off，其他插件提前输出可能污染 API，需要在具体站点检查。没有 CORS 和 API Key 细粒度权限：持有用户 Key 即可读写该用户全部对外业务。

## 验证

```sh
# 项目根目录（Server/PersonalApiV2）执行
python -m unittest discover -s tests -p 'test_*.py' -v
php tests/run.php /path/to/official-typecho-1.3.0
python tests/integration.py --php /path/to/php --typecho /path/to/official-typecho-1.3.0 --adapter SQLite
python tests/integration.py --php /path/to/php --typecho /path/to/official-typecho-1.3.0 --adapter Pdo_SQLite
```

run.php 直接使用官方 Typecho Db 与真实 SQLite 文件，不 mock 数据库。integration.py 在 `.tools/integration-*` 目录安装一次性 Typecho，复制官方 var/admin/install/themes 和插件代码，不读取来源 config.inc.php。通过真实登录/管理员面板创建 Key、修正、导出、轮换、删除；另启动四个独立 PHP 进程竞争写入，并使用发行 NodeClient 对接真实 HTTP。仅监听 127.0.0.1，退出关闭测试进程，成功清理临时站点，失败保留诊断。

本地工具和临时站点不属于发行源码。不要把 tests 或 .tools 部署到生产。

1.3 已在 Windows、Python 3.13、PHP 8.4.27 x64 与官方 Typecho 1.3.0 上实测：两个适配器共 309 项业务/API/日记断言、188 项 HTTP/管理员/并发检查、16 个 Python 离线测试通过。每个适配器包含四个独立 PHP 进程共 160 次打卡写入和 80 次 API 统计递增；独立 Node 实测空闲不采集、查询激活、释放后停止但继续轮询。新增日记测试使用注入时钟验证午夜，HTTP 测试在一次性数据库内植入历史条目以验证后台删除，没有为生产接口提供改时钟或补写参数。另验证旧插件可以同时调用，删除新用户不影响旧签到记录。SQLite 压力检查在同时运行浏览器冷启动时曾出现统计锁超时漏计，独立复跑通过；这符合统计仅尽力记录的既有约定，不应视为计费保证。

test_shutdown.py 启动独立子进程，由 _thread.interrupt_main(SIGINT) 触发与 Ctrl+C 相同的 Python 信号处理路径，覆盖注册等待、轮询等待、采集器等待、close 等待和真实 socket HTTP 无响应五种情况。每个子进程要求正常返回 0、恢复原信号处理器并在限时内退出，能检测线程池 atexit 等待导致的挂住；不是浏览器或人工按键测试。

## 统计与停止行为

- Core/Api::handle 先取得 dispatch 结果，再统计一次，包括签到/CSV 的提前返回、HEAD/方法错误、参数错误、认证失败、413 和未知接口。Action 仅限制输入读取大小，不能绕过 Api 单独处理 413。
- 统计与业务事务分开，统计写入有独立短事务和 100ms 锁等待；失败只记录固定 usage_write_failed，不修改已产生的业务响应，最后恢复 3000ms busy_timeout。数据库故障或插件入口之前被拒绝的请求无法保证计数。
- 有效身份归属 user_id，更换 Key 不丢统计；身份未识别用 0，全插件匿名区独立展示。身份已经被删除则跳过统计，不重新写入旧 user_id。
- POST node/report 中多个采集器只记一次 HTTP 请求。后台展示不访问 API，不增加统计。不要把任意 URL/Key 放入 endpoint 字段，也不要将统计接口本身再递归统计。
- Node 的所有同步 HTTP 调用通过 InterruptibleClient 在后台执行，不允许阻塞主线程。停止不强杀工作线程，而是取消未开始的任务并让 daemon 工作不阻止进程退出；因此采集器应只做可中断的读操作，不在采集线程维护必须落盘的业务数据。
- 保持 SIGINT、SIGTERM、Windows SIGBREAK 的处理及退出后恢复原处理器；不得吞掉停止信号后继续重试。HTTP close 不得在其他线程正在读同一连接时直接并发执行，须串行排队并限时等待。

## 订阅/调度维护要点

- GET list/detail 默认 subscribe=1，会续订并返回缓存；1.3.1 增加显式 subscribe=0 只读模式，不能调用 Demand::renew，不新增/续订/释放/清理订阅，即使 collectors='' 也不释放。不接受 0/1 以外的值。后台本来就直接调用 Service::list，不经过 API 续订。无缓存头必需，不能经 CDN 缓存此入口。HEAD 不续订。
- 节点对象的 capabilities 来自完整 collectors_json 注册能力，必须在 collectors 返回数据过滤之外生成；省略数据、未上报、无有效需求都不能隐藏能力。capabilities 的功能 ID 及 interval 与节点本地 enabled 配置一致，空值保持 JSON 对象 {}，不能改成数组。后台节点列表和测试脚本概览都使用此字段。
- 菜单 18 固定请求 `GET group=node&type=list&subscribe=0`，打印原始 URL/Headers/JSON 后调用 print_node_overview。不要复用默认会续订的 selection()；不硬编码采集 ID，也不要为了能力发现调用注册、轮询或上报接口。1.3.1 验证：两适配器 258 项 PHP 断言、202 项真实 HTTP/后台检查及 5 项测试脚本用例通过。
- 同一用户的不同 client_id/查询范围需求取并集。功能筛选是返回投影，不能影响不属于本客户端的需求。
- expired 行无需后台定时器，读取计划始终检查 expires_at；续订时清理本用户过期行，最多 128 项活跃订阅。用户删除必须清理 demands。
- 计划 TTL 是剩余有效时间，Node 用请求开始时的 monotonic 时间保守换算本地截止，轮询/回报不自动续订；网络断开也不能永久继续采集。
- 本地 enabled 是能力上限，不接受远程命令或配置。取消需求后丢弃未发送的结果，允许已发送在途数据落库。
- 调度共享 epoch，按 interval 整数倍计算下一到期点，错过周期不补发历史，禁止每次请求结束后 sleep(interval) 导致漂移。同批任务并行，慢任务不阻塞后续其他功能批次。
- ip 只来自 REMOTE_ADDR，忽略不可信转发头与正文；last_seen 含轮询，last_report_at 只含数据回报。
- api_tester.py 根据用户明确要求完整打印实际请求头（包括 Key），仅用于本机交互测试，不作为后台或 API 日志逻辑复用。

没有实际运行 PHP 8.1、Linux/macOS、Nginx/Apache、天气服务在线测试或浏览器视觉自动化；新浪金价在线验证见上文。测试不代表已经部署到线上。

发行包通过 `python package.py` 生成。源码白名单不得包含 config.json、.tools、tests 或 __pycache__；示例配置中的 Key 在打包时固定替换为 YOUR_NEW_API_KEY，防止本机自定义模板泄露凭证。每次改动后重新生成，避免交付过期包。
