# Assistant Panel

个人助手面板工具集，基于 Tauri v2 + Vue3 + Rust。从屏幕右侧滑出的侧边面板。

## 技术栈

- **桌面运行时**: Tauri v2 (Rust)
- **前端**: Vue 3 + TypeScript + Vite 8（具体版本见 package.json 与锁文件）
- **UI**: shadcn-vue + TailwindCSS v4（紧凑扁平设计，圆角使用主题 tokens）
- **状态管理**: Pinia + Tauri Store (JSON 持久化)
- **图标**: lucide-vue-next
- **窗口**: 4 个 Tauri 窗口 (main, floating, close-btn, alert)

## 功能

### 已实现
- [x] 面板滑出/收起 (Ctrl+Shift+` 热键 + ESC)
- [x] 独立悬浮窗 (从左侧滑出)
- [x] 插件系统 (静态注册，Compact + 可选 FloatingView)
- [x] 设置系统 (类 VSCode JSON 配置 + 快捷键录制)
- [x] 日志系统 (system.log + 插件日志)
- [x] 端口转发 (TCP 转发 + 实时统计 + 暂停/恢复 + 持久化)
- [x] 网络流量（逐接口每秒采样、监听累计、默认显示一条或全部置顶项、多行高亮）
- [x] 窗口置顶 (Ctrl+Alt+` + 蓝色边框 + 开关)
- [x] 主题切换 (亮/暗)
- [x] 卡片拖拽排序 (持久化)
- [x] 待办事项（两级任务、行内编辑、完成联动与可靠本地持久化）
- [x] API 面板（PersonalApiV2 金价订阅、采集时间与阈值提醒）
- [x] 小日记（当天记录、月历预览、历史查询，数据存储于 PersonalApiV2）
- [x] 退出按钮 (确认弹窗) + Alt+F4 屏蔽

## 开发

```bash
# 前置: Windows、Rust (rustup)、兼容 Vite 8 的 Node.js、pnpm、MSVC Build Tools
pnpm install

# 方式一 (推荐)
# 终端1:
pnpm dev
# 终端2:
cargo run --manifest-path src-tauri/Cargo.toml

# 方式二
pnpm tauri dev  # 可能需要先杀旧进程

# 构建
pnpm tauri build
```

Tauri 开发模式通过 `beforeDevCommand` 启动 Vite（端口 1420）。正式构建先执行 `pnpm build`（`vue-tsc --noEmit` + Vite），将前端写入 `dist/`，再编译 Rust 并生成安装包。默认 Rust 产物在 `src-tauri/target/`，安装包在 `src-tauri/target/release/bundle/`；这些产物不纳入 Git。

## 进程管理恢复与验证日志

进程定义读取、内存恢复、自动启动/重连均在创建 WebView 之前完成。未恢复或读取失败时，列表命令返回明确错误，禁止用空列表覆盖配置；保存失败时界面显示“未保存”，可点击“重试保存”。

在应用“日志”中选择 `process-manager`（`system` 也包含同样记录）。正常启动应依次看到 `PROCESS_RESTORE_BEGIN windows=0`、`PROCESS_RESTORE_OK count=N`、`PROCESS_INIT_READY count=N windows=0`，随后是 `PROCESS_WINDOWS_BEGIN` 和 `PROCESS_LIST_OK window=main ready=true count=N`。前端应用列表后记录 `PROCESS_VIEW_APPLIED visible_count=N backend_count=N match=true`。这些记录还包含其他字段；N 应与实际保存的条目数量一致。

`PROCESS_LIST_BLOCKED` 表示列表请求发生在未就绪或恢复失败时，`PROCESS_RESTORE_FAILED` 记录读取错误，`PROCESS_SAVE_BEGIN/OK/FAILED` 记录保存数量和结果。普通日志文件位于 `%LOCALAPPDATA%\com.administrator.assistant-panel\logs\启动时间\process-manager.log`；日志页面会排除 `diagnostics` 目录，避免把诊断目录误当作最新运行日志。

进程列表命令和工作目录按可用宽度省略，每列悬停显示完整内容。操作列固定预留宽度，启动/停止、编辑、删除按钮优先显示；窄面板也可直接操作。

进程管理前端回归测试：`node --test src/plugins/process-manager/composables/useProcessManager.test.mjs`。

进程标准输出通过专用管道分别捕获 `stdout` 和 `stderr`，不会转发到启动面板的开发控制台。Python 的 `logging` 默认写入 `stderr`，展开进程条目或打开输出悬浮窗即可查看。Python 自动使用无缓冲和 UTF-8 输出；其他程序若自行缓存输出，需要在程序中刷新缓冲区。这是后台任务输出面板，不提供交互终端输入。

每次启动都在执行用户代码前加入 Windows Job Object，状态监控和定期核对均查询整个进程组；启动器退出但其子进程仍运行时保持运行状态。停止、删除和修改命令会终止整个进程组。运行实例使用独立对象标识，旧监控线程不能覆盖新一次启动的状态，也不会因单次状态查询失败自动重复启动。新增、手动启动和编辑后重启都会更新 PID 映射。

更新后需停止并重新启动原来的 Node 任务，让新版本创建并接管输出管道。重连一个已在运行的旧进程只能监控状态，无法补取或接管它原来的标准输出，会在输出区显示说明；历史输出只保存在当前应用运行期间的内存中。

原生捕获和生命周期测试：`cargo test --manifest-path src-tauri/Cargo.toml --lib modules::process_runtime::tests -- --include-ignored`。该命令需要本机 Python，实际 `node.py` 测试还需要 `httpx`、`psutil`；可设置 `PROCESS_TEST_PYTHON` 指定解释器。测试启动真实子进程验证中文 stdout/stderr、带空格的参数与目录、启动器退出后的子进程、整组终止，并让仓库中的 Node 向本地模拟接口注册和回报，使用临时配置和测试 Key，不连接线上服务。

## 端口转发规则恢复

监听地址可直接输入，也可展开右侧下拉框选择；每次展开都会重新枚举接口，包含面板启动后新增的接口，并显示接口名称。枚举失败时保留上次列表并提示，可继续手动输入。编辑运行中的规则会重新绑定；绑定失败时尝试恢复原规则，保留原配置。

规则保存在应用数据目录的 `settings.json`，键为 `port-forward.rules`。重启后即使端口被占用或监听 IP 不可用，规则仍保留在列表中，显示“启动失败”和原因，可点击播放按钮重试；暂停规则保持暂停。

加载完成前禁止修改规则；配置文件损坏或读取失败时显示错误并允许重试，不以空列表覆盖配置。保存失败时显示“规则未保存”，保留当前运行状态并提供“重试保存”；成功保存前禁止继续修改，避免重复新增或覆盖待保存的更改。未保存的更改在退出应用后可能丢失。

端口转发回归测试：`node --test src/plugins/port-forward/composables/usePortForward.test.mjs`；配置解析测试：`cargo test --manifest-path src-tauri/Cargo.toml commands::port_forward::tests`。

## 网络流量

“网络流量”作为独立插件显示，表格为接口、速度、流量、操作。速度和流量均以 `↑` 发送、`↓` 接收，上下两行展示，格式与端口转发一致。

- 使用 Windows IP Helper API，全应用只有一个每秒采样任务；包括物理、虚拟、VPN、回环及未连接接口，不按有无 IP 过滤。此模块需要 Windows 10 1703 或更新版本（无统计接口枚举模式）。
- 流量是本次监听期间的累计字节，不是开机以来的系统计数。首样本建立基线，应用重启从零累计。面板隐藏或表格折叠时继续统计，插件禁用时停止；同次运行重新启用保留已累计量，但不补计停用期间流量。
- 表格默认收起：无置顶项时显示筛选后的第一条；有置顶项时只显示全部置顶项，置顶几条就显示几条。置顶项背景略深，可与高亮叠加。底部可展开筛选后的全部接口或收起，展开按钮标明剩余条数。标题显示当前筛选后的接口数量。
- 默认隐藏 Windows 标记为过滤模块的接口（如 WFP、QoS、Npcap 等驱动层），正文“显示过滤接口 / 隐藏过滤接口”按钮可切换。真实网卡、WSL/VMware/TAP/TUN 等非过滤接口继续显示；按系统 `FilterInterface` 属性识别，不按名字或是否有流量猜测。标题数量显示筛选后总数，正文列出全部及隐藏数量。先筛选，再应用折叠显示规则；显示开关不跨重启保存。
- 隐藏只影响展示，所有接口继续采样；隐藏过滤项的置顶、高亮及累计仍保留，显示后恢复原顺序。小于 1KB/s 的速度最多一位小数并去掉末尾 `.0`，例如 `414.1B/s`、`414B/s`。
- **置顶**支持多个接口：单击置顶按钮将接口升到第一条，已置顶项可单击再次升到首位；双击已置顶项的置顶按钮取消置顶，鼠标悬停显示提示。按系统双击速度区分单击与双击，双击期间不会先重排列表。其余置顶接口仍排在普通接口前，取消最后一个置顶后折叠列表恢复显示第一条；置顶、取消及顺序跨重启保存，不影响累计或采样。
- 旧版移除记录已废弃：新版启动自动恢复全部可发现接口；暂时不存在的接口重新出现后自动纳入，不再提供移除或手动添加。恢复的接口从新基线计数，不补算曾移除期间的历史流量。
- **高亮**可切换并同时标记多行，不改变顺序；同次运行保留，应用重启不保存高亮。
- 不可用/采样失败显示状态，累计冻结，恢复时重建基线；计数重置不会造成负速度或巨大流量。物理和虚拟接口可能反映同一传输，因此不提供简单求和的整机总量。
- 网卡重装产生新 GUID 时视为新接口。网卡字节包含系统接口统计的流量，和端口转发只统计 TCP 转发负载的数值并不等价。
- 若 `settings.json` 或保存的置顶列表损坏，模块会保守停止采样并提示错误，不用空配置覆盖；修复配置文件后重启应用。网络插件启停也不会覆盖这份损坏配置。废弃移除键的值不参与读取校验或接口筛选。

架构上，`src/plugins/network-traffic/` 只订阅 Tauri 快照和发出操作命令，`src-tauri/src/modules/network_monitor.rs` 负责发现与采样，`commands/network_traffic.rs` 提供 IPC。无 Vue Router，也没有每个窗口独立采样。

置顶交互回归：`node --test src/plugins/network-traffic/PinButton.test.mjs src/plugins/network-traffic/composables/useNetworkTraffic.test.mjs`；取消置顶及保存失败回滚：`cargo test --manifest-path src-tauri/Cargo.toml --lib modules::network_monitor::tests::network_unpin`。

## 待办事项

悬停任务文字可查看原始添加时间（按电脑本地时区显示）；父任务、子任务及已完成任务均支持，编辑不会改变添加时间。

任务文字与输入使用 11px 字号。有子任务的父任务左侧箭头可展开/收起子任务，默认展开；折叠状态保留在本次运行中，重启后恢复展开，不参与任务数据同步。新增子任务会自动展开；折叠前先保存正在编辑的子任务，保存失败时保留展开与草稿。折叠不改变完成计算或级联删除范围。Todo 后端状态在 Builder 阶段注册，不依赖 setup 读取设置完成后才能首次加载。

“待办事项”默认启用，标题徽标是未删除的顶层任务总数。在设置中禁用只隐藏卡片，不清除已保存任务。

- 标题右上角 **+** 在列表末尾新增任务；父任务右侧 **+** 新增子任务，仅支持两级，可在同级内拖拽排序。
- 双击任务文字，或聚焦文字后按 **Enter / F2** 行内编辑。新增草稿按 **Enter** 保存成功后，自动新建并聚焦下一条同级空白草稿，可连续添加顶层任务或同一父任务下的子任务。父任务按 **Shift+Enter** 确认后，自动展开并聚焦其子任务输入框；子任务按 **Shift+Enter** 确认后，返回并聚焦新增父任务输入框。新增和编辑任务时均可使用，仍只支持两级。编辑已有条目按普通 Enter、或任意草稿失焦保存后结束编辑。**Esc** 取消当前草稿且不收起面板；中文输入法组合期间不提交或取消。空白新增取消，空白编辑报错且原任务不变。一次只编辑一个草稿，切换前提交；保存失败保留草稿，可再次提交，版本冲突可点击“刷新”后重试。未提交的非空草稿暂存在本机 WebView，恢复时作为新增，避免覆盖原任务。
- 无子任务的父任务可手动勾选。有子任务时父任务不显示复选框，只有全部未删除子任务完成才完成；完成文字加删除线，不改变顺序。新增子任务默认未完成；删除子任务按剩余子任务重算，删除最后一个子任务保留父任务当时的有效状态并恢复复选框。
- 删除父任务会同时删除全部子任务。未完成父任务需在按钮附近的浮层再次点击“删除”；再次点击原删除按钮、“取消”、**Esc** 或等待 4 秒可取消。确认时任务状态或子任务集合变化会更新提示并要求重新确认。已完成父任务、子任务直接删除。

### 待办在线模式

- 首次启动按 WebView 的 navigator.onLine 初始化「设置 → PersonalApiV2 连接 → 待办在线模式」。以后只随手动设置变化。局域网连接也可能判定在线，接口连接失败仍可离线保存。
- 部署 PersonalApiV2 1.4.0，填写共享接口地址及 Key。本机有记录时先核对账号和条数，点击卡片「确认合并」。本机为空会直接下载。点击同步状态可重试。保存、获焦、恢复网络及定时检查都会触发同步。断网或关闭在线模式只影响同步，已经发出的提交可能完成。
- 首次合并前读写 Tauri 应用数据目录下的 todo.json。首次绑定后保留原文件作为迁移备份，改为原子写入同目录 todo-sync.json，包含最新本地任务、同步基线、待确认提交和冲突副本。不要删除同步文件或回退旧程序后继续编辑旧文件。退出应用后可备份两个文件。本地文件含明文任务。
- 同一安装绑定一个云端清单。Key 轮换后仍可同步原清单。更换用户或重建清单会暂停同步，原清单仍可在本机访问。关闭在线模式不会清空本机数据，重新开启会合并离线修改。共享电脑请使用独立 Windows 用户。
- 两端同 ID 的文字和勾选分开合并。同字段并发改名保留云端值，本机版本在冲突列表中可另存或舍弃。删除优先，受影响的修改可逐条另存。父项不存在时另存为顶层。双方同时排序采用云端顺序。不同 ID 同名不去重。服务端单次请求上限 512 KiB，超过后保留本机记录。
- [部署、构建、回归与验收](todo-sync.md)

待办交互与数据回归：`node --test src/plugins/todo/*.test.mjs src/plugins/todo/components/*.test.mjs`。

待办与小日记刷新时会保留已有内容。待办的上次同步时间可悬停查看。运行 `node tests/diary-ui/run.mjs` 可在 Windows 无头 Edge 中检查刷新时的卡片高度、任务透明度、输入焦点和同步后的显示结果。测试使用模拟接口和独立浏览器目录。

## 小日记

卡片标题栏的“离开模糊”开关位于悬浮窗按钮左侧，状态保存在 `diary.blurOnLeave`。启用后，鼠标离开整张卡片会模糊内容，移回卡片（包括标题栏）恢复显示。

初次加载与刷新重叠的相同读取会合并；临时网络错误或 HTTP 500/502/503/504 的读取最多尝试三次，写入不自动重试。应用日志的 `diary` 页签（以及 `system`）记录请求编号、操作、尝试次数、HTTP 状态、服务端错误码/消息和耗时；不记录原始响应正文、日记正文或 Key。非 JSON 错误响应也会保留 HTTP 状态，便于区分服务端 500 与接口格式错误。

两个窗口的小日记 HTTP 请求共用队列，避免打开月历时 month/day 并发访问服务端；等待期间切换账号或禁用插件，会在发送前重新核对设置。非 JSON 错误新增 `content_type` 与 `response_hint`，例如 `typecho_database_query_error` 表示识别出 Typecho 默认数据库查询错误页。若持续出现 HTML 500，可参考 Server/PersonalApiV2/Readme.md 的 SQLite 初始化锁等待配置；面板的队列与重试不能替代服务端初始化修复。

先将 Server 中的 PersonalApiV2 更新到 **1.3.0**，在 Typecho 后台禁用后重新启用，以创建日记表并保留现有数据。进入助手面板「设置 → PersonalApiV2 连接」，填写接口地址和用户 Key。与 API 面板共用现有 `api-dashboard.connection` 配置，不需要重复生成 Key；API 面板禁用时，小日记仍可独立使用。

- 卡片显示北京时间当天日期、星期和记录；日期行右侧 **+** 添加。新增记录按 **Enter** 或 **Shift+Enter**，Server 确认后继续聚焦下一条；没有子任务。双击记录或按 **Enter / F2** 行内编辑；编辑回车、草稿失焦均保存后结束，**Esc** 取消草稿。输入法确认不提交。
- 标题右侧悬浮窗按钮打开月历。今天有强调标记，有记录的日期显示小点；悬停显示最多三条、每条前 100 字的预览。点击日期在下方显示完整列表；顶部可输入 `YYYY-MM-DD`，支持月份翻页及返回今天。底部显示本月数量及当前用户的总条数；删除后数量减少。
- 新增、修改、删除均以 Server 的 **Asia/Shanghai** 当天为准。历史只读，无补写入口。跨日自动切换当天，前一天的未提交草稿保留并提示，可复制后取消，不会自动改归新的一天。单条最多 2000 个 Unicode 字符，按纯文本展示。
- 记录仅保存在 Server 数据库。本地内存保留当前展示与未提交草稿，退出后不保存草稿；只有接口地址、Key 等设置写入本地。失败保留草稿并允许重试。响应丢失后复用记录 ID，避免重复新增；版本冲突不会覆盖其他客户端的修改，可先复制草稿，取消编辑、刷新后再编辑。
- 两个窗口通过无正文的事件同步；打开、窗口获焦、切换日期和保存时按需读取，没有日记后台轮询。服务端后台删除后，点击刷新或重新聚焦窗口获取更新。设置中关闭“小日记”立即隐藏卡片、关闭对应悬浮窗并停止新请求，保留服务端数据；已发送的写请求仍可能完成。
- 更换共享地址或 Key 会清空旧用户展示数据和草稿；旧连接的在途响应不会填入新用户界面。Key 轮换不改变 Server 用户；删除 Server 用户会清除其全部日记。

Typecho「PersonalApiV2 控制面板 → 小日记」按顶部 Key 区分用户，始终显示总条数。选择某天、某月、某年并输入相应格式后查询，每页 50 条；管理员可确认删除任意日期的单条记录，这是普通客户端“历史只读”规则的唯一例外，不提供历史编辑或补写。

实现入口：`src/plugins/diary/`（视图、日期规则、内存请求状态），`src-tauri/src/modules/personal_api.rs`（按需 HTTP 与共享配置命令），以及 `Server/PersonalApiV2/PersonalApiV2/Diary/`（服务端规则与存取）。输入框复用 Todo 的无数据状态组件 `TodoDraft.vue`，不依赖 Todo 插件启用。

验证命令：

```sh
node --test src/plugins/diary/model.test.mjs src/plugins/todo/components/TodoDraft.test.mjs
cargo test --manifest-path src-tauri/Cargo.toml --lib personal_api::tests --offline
```

Windows 浏览器交互回归使用独立 Edge 无头进程、模拟 Tauri/Server 响应，不读取真实配置或连接线上 API。在项目根目录先运行 `node node_modules/vite/bin/vite.js --config tests/diary-ui/vite.config.mjs`，另一个终端运行 `node tests/diary-ui/browser.mjs`。需要默认安装位置的 Microsoft Edge；截图及隔离浏览器配置写入忽略的 `target/diary-ui/`。服务端的真实 Typecho HTTP/SQLite 测试见 Server 的 Readme。

## 窗口置顶

卡片正文仅一行启用开关与快捷键录制框。保留快捷键置顶/取消当前窗口的功能，取消置顶仍可通过同一快捷键操作；不再显示窗口列表、批量取消按钮或快捷键提示文案。关闭开关后仍可设置下次启用时使用的快捷键。

## API 面板：PersonalApiV2

点击“API 面板”卡片的悬浮窗按钮，在“PersonalApiV2 连接设置”中填写新插件后台创建的用户 Key，保存即可连接，无需重启。默认地址为 `https://xint.top/index.php/action/personal-api-v2`，可改为自己的插件地址，地址不带查询参数。Key 不沿用旧服务，在本机 `settings.json` 的 `api-dashboard.connection` 中保存；输入框以密码形式显示。清空 Key 后保存会停止请求并清空显示的数据。

后台统一请求 `GET <接口地址>?group=node&type=list&collectors=gold&client_id=<本机客户端ID>&ttl=120`，通过 `X-API-Key` 请求头认证，每轮完成后间隔 30 秒再次请求。配置保存后立即请求，也可点击“刷新”。只订阅 `gold`，不触发其他功能采集；即使面板收起仍续订，退出应用后订阅最多 120 秒自然过期。首次订阅可能需要等待 Node 下次轮询与采集，手动刷新只是重新读取服务端快照。Node 必须使用同一用户 Key 并启用 gold。

主卡片、详情页及悬浮窗显示 9999参考价、伦敦金和美元兑人民币（每1美元对应人民币，保留至少4位小数）。Node 1.4.0 的9999为 `伦敦金 × USD/CNY ÷ 31.1034768` 的折算值，标注“参考价/折算”，不包含国内溢价和费用。沿用 `api-dashboard.thresholds`；旧Node缺少汇率时明确显示等待，不复用其他来源汇率。

“采集更新”显示 V2 collected_at，行内“行情”显示上游 quoted_at，均按电脑本地时区。折算行采用金价/汇率中较早时间。行情超过15分钟或明显超前时标异常，金价与汇率分别判定；过期的参考价不会触发阈值提醒，仍可显示有效的伦敦金。不会使用刷新时间冒充行情时间或推算每日高低值。

多节点时优先在线且未过期的结果，再比较有效状态、未过期输入数量、完整度和采集时间，始终保留同一份节点样本。HTTP失败保留整份上一快照和原时间并标异常；FX部分失败不沿用旧FX补算。切换地址或Key会清空金价、汇率、时间与提醒状态。Server现有JSON转发已支持新增字段，无需修改表或升级插件；更新Node和Panel即可。

验证：`node --test src/plugins/api-dashboard/composables/useGold.test.mjs`；`cargo test --manifest-path src-tauri/Cargo.toml --lib modules::gold_monitor::tests --offline`；`pnpm build`。独立界面验证：先运行 `node node_modules/vite/bin/vite.js --config tests/api-dashboard-ui/vite.config.mjs`，另一终端运行 `node tests/api-dashboard-ui/browser.mjs`；使用默认路径的Edge无头进程与模拟Tauri响应，验证主卡片/悬浮窗、汇率、时间、窄布局、部分失败和Key清空，截图写入 `target/api-dashboard-ui/`。不读真实Key、不连接生产API。

## 项目结构

```
assistant-panel/
├── src/                          # Vue3 前端
│   ├── components/               # PanelShell, ToolList, BottomBar, FloatingContent...
│   ├── components/ui/            # shadcn-vue 组件
│   ├── composables/              # useTauriCommand, useTheme, usePluginOrder, useHotkeyRecorder
│   ├── plugins/                  # todo, network-traffic, port-forward, window-pin, process-manager, api-dashboard
│   ├── stores/                   # panel.ts
│   └── lib/                      # utils.ts
├── src-tauri/                    # Rust 后端
│   └── src/
│       ├── lib.rs                # 入口 + 全局热键 + 窗口配置
│       ├── state.rs              # AppState, ForwardRule, PinnedWindow
│       ├── logger.rs             # 日志写入
│       ├── commands/             # panel, port_forward, window_pin, settings, log
│       └── modules/              # port_forwarder, window_pinner
├── todo.md                       # 当前进度
├── Record.md                     # 开发记录
└── README.md
```

## 添加新插件

1. 创建 `src/plugins/my-plugin/Compact.vue` (必须)
2. 可选: `Floating.vue` (悬浮窗内容)
3. 在 `src/plugins/registry.ts` 添加注册项

## 启动诊断

所有窗口在配置中设置 `create: false`，由 `setup()` 注册共享状态后再创建 WebView，避免首次 IPC 早于 `AppState` 注册而出现“State not managed”；仅延迟显示窗口不足以阻止 WebView 提前加载。网络 IPC 在状态尚未就绪时返回可重试错误，不触发 panic。辅助窗口在首次渲染前识别类型，避免误加载主面板插件。诊断日志会保留 Tauri“state() called before manage()”错误中的状态类型，其他动态 panic 内容仍省略。目标机启动故障是否完全消除仍需新版运行结果确认。

诊断版在 Tauri 初始化前写启动阶段和 Rust panic 日志，不依赖网络或前端成功加载。若另一台电脑启动卡死后退出，关闭旧实例、安装诊断版并启动一次，然后用 Win+R 打开：

```text
%LOCALAPPDATA%\com.administrator.assistant-panel\logs\diagnostics
```

若该目录不可写，回退位置为 `%TEMP%\assistant-panel-diagnostics`。找到最新 `startup-时间-PID.log`，提供最后约30行，发送前检查并隐藏私人路径。普通日志目录及其写入失败也会记录在诊断日志中，普通日志备用目录为 `%TEMP%\assistant-panel-logs`。

日志只帮助定位，不能捕获 Windows 加载器或所有原生访问异常。如果两个诊断目录均无日志，或日志停在窗口构建之前，请提供事件查看器“Windows日志→应用程序”的故障应用、故障模块和异常代码。不能仅因电脑离线就认定网络请求是崩溃原因。

## 热键

| 功能 | 默认快捷键 | 可自定义 |
|---|---|---|
| 面板收起/展开 | Ctrl+Shift+` | 是 (重启生效) |
| 窗口置顶 | Ctrl+Alt+` | 是 (重启生效) |
| 收起当前窗口 | ESC | 否 |
