/**
 * InfoPanel Dashboard — 前端逻辑
 * 定期轮询 /api/nodes，渲染仪表盘。
 * 支持多节点 system 数据切换、gold 容错。
 */

const API = '/api/nodes';
const REFRESH_INTERVAL = 5000;
const SYSTEM_CYCLE_INTERVAL = 30000;

const $ = (sel) => document.querySelector(sel);
const dashboard = $('#dashboard');
const lastUpdateEl = $('#last-update');
const nodeCountEl = $('#node-count');
const refreshBtn = $('#refresh-btn');

const ICONS = { system: '💻', gold: '🥇', weather: '🌤️', port: '🔌' };
const COLLECTOR_TITLES = { system: '系统资源', gold: '黄金金价', weather: '天气信息', port: '端口检测' };

// ── 全局状态 ──
let allNodes = {};
let systemNodes = [];          // 有 system 数据的节点列表 [{id, name, data, online}]
let currentSystemIdx = 0;      // 当前显示的 system 节点索引
let lockedSystemIdx = -1;      // 固定显示的索引，-1 表示未固定
let autoCycleTimer = null;
let goldLastData = {};         // 每个节点最后成功的 gold 数据
let goldStale = {};            // 每个节点 gold 是否过期

// ── 主循环 ──
async function fetchAndRender() {
    try {
        const resp = await fetch(API);
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        allNodes = data;
        render(data);
    } catch (err) {
        dashboard.innerHTML = `
            <div class="loading">
                <p style="color: var(--red);">⚠ 连接失败: ${err.message}</p>
                <p>请确认 server 已启动</p>
            </div>`;
    }
}

// ── 渲染入口 ──
function render(nodes) {
    if (!nodes || typeof nodes !== 'object') {
        dashboard.innerHTML = `<div class="loading"><p>⚠ 无效数据</p></div>`;
        return;
    }
    const keys = Object.keys(nodes);
    nodeCountEl.textContent = `${keys.length} 节点`;
    lastUpdateEl.textContent = `更新: ${new Date().toLocaleTimeString()}`;

    if (keys.length === 0) {
        dashboard.innerHTML = `<div class="loading"><p>📡 等待节点连接...</p></div>`;
        return;
    }

    // 收集所有有 system 数据的节点
    const prevLocked = lockedSystemIdx;
    systemNodes = [];
    for (const [id, node] of Object.entries(nodes)) {
        const sys = node.collectors && node.collectors.system;
        if (sys && sys.status === 'ok' && sys.data) {
            systemNodes.push({
                id: id,
                name: node.meta?.node_name || id,
                data: sys.data,
                online: node.online,
            });
        }
    }

    // 更新 gold 缓存
    for (const [id, node] of Object.entries(nodes)) {
        const g = node.collectors && node.collectors.gold;
        if (g && g.status === 'ok' && g.data) {
            goldLastData[id] = g.data;
            goldStale[id] = false;
        } else if (goldLastData[id]) {
            goldStale[id] = true;
        }
    }

    // 确保 currentSystemIdx 有效
    if (systemNodes.length > 0) {
        if (currentSystemIdx >= systemNodes.length) currentSystemIdx = 0;
    }

    // 构建 HTML
    let html = '';

    // ── System 卡片（合并多节点）──
    if (systemNodes.length > 0) {
        html += renderSystemSection();
    }

    // ── 其他卡片：取第一个有数据的节点 ──
    const firstNode = nodes[keys[0]];
    if (firstNode && firstNode.collectors) {
        const order = ['gold', 'weather', 'port'];
        for (const cname of order) {
            const entry = firstNode.collectors[cname];
            if (!entry) continue;
            if (cname === 'gold') {
                // gold 取缓存数据
                const gid = keys[0];
                const gdata = goldLastData[gid];
                if (gdata) {
                    html += renderGoldCard(gdata, goldStale[gid]);
                } else if (entry.status === 'error') {
                    html += renderErrorCard(cname, entry.error);
                } else if (entry.data) {
                    html += renderGoldCard(entry.data, false);
                }
            } else if (entry.status === 'error' || !entry.data) {
                html += renderErrorCard(cname, entry.error);
            } else {
                html += renderCard(cname, entry.data);
            }
        }
    }

    dashboard.innerHTML = html;
    startAutoCycle();
}

// ── System 区域渲染（含节点切换指示器）──
function renderSystemSection() {
    const node = systemNodes[currentSystemIdx];
    if (!node) return '';

    // 构建指示器
    let indicators = '';
    if (systemNodes.length > 1) {
        indicators = '<span class="sys-indicators">';
        for (let i = 0; i < systemNodes.length; i++) {
            const n = systemNodes[i];
            let cls = 'sys-dot';
            if (i === lockedSystemIdx) cls += ' locked';
            else if (i === currentSystemIdx) cls += ' active';
            indicators += `<span class="${cls}" data-idx="${i}" title="${esc(n.name)}"></span>`;
        }
        indicators += '</span>';
    }

    const title = `<div class="card-title" style="display:flex;justify-content:space-between;align-items:center">
        <span><span class="icon">💻</span> ${esc(node.name)}</span>
        ${indicators}
    </div>`;

    const d = node.data;
    let html = `<div class="card">${title}`;

    // CPU
    const cpuColor = d.cpu_percent > 80 ? 'red' : d.cpu_percent > 50 ? 'orange' : 'green';
    html += `<div class="metric"><span class="metric-label">CPU</span><span class="metric-value">${d.cpu_percent || 0}%</span></div>`;
    html += `<div class="progress-bar"><div class="progress-fill ${cpuColor}" style="width:${d.cpu_percent || 0}%"></div></div>`;

    // 内存
    const mem = d.memory || {};
    const memColor = (mem.percent || 0) > 80 ? 'red' : (mem.percent || 0) > 50 ? 'orange' : 'green';
    html += `<div class="metric"><span class="metric-label">MEM</span><span class="metric-value">${mem.used_gb || 0} / ${mem.total_gb || 0} GB</span></div>`;
    html += `<div class="progress-bar"><div class="progress-fill ${memColor}" style="width:${mem.percent || 0}%"></div></div>`;

    // 磁盘
    if (d.partitions && d.partitions.length) {
        html += `<div class="metric" style="margin-top:8px"><span class="metric-label">DISK</span><span class="metric-value"></span></div>`;
        for (const p of d.partitions) {
            const c = diskColor(p.percent || 0);
            const r = p.read_mb_s || 0, w = p.write_mb_s || 0;
            const ioInfo = `(R${r.toFixed(2)}/${w.toFixed(2)}MB/s)`;
            const busy = p.busy_percent != null ? `[${p.busy_percent}%]` : '';
            html += `<div style="display:flex;align-items:center;gap:6px;font-size:0.85em;margin-bottom:4px">
                <span style="flex:0 0 80px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.mountpoint)}</span>
                <div style="flex:1;height:6px;background:rgba(255,255,255,0.08);border-radius:3px;overflow:hidden">
                    <div class="progress-fill ${c}" style="width:${p.percent || 0}%;height:100%"></div>
                </div>
                <span style="flex:0 0 auto;color:var(--text-muted)">${ioInfo}${busy} ${p.percent || 0}%</span>
            </div>`;
        }
    } else if (d.disk_root) {
        const dc = diskColor(d.disk_root.percent || 0);
        html += `<div class="metric"><span class="metric-label">磁盘</span><span class="metric-value">${d.disk_root.used_gb}/${d.disk_root.total_gb}GB ${d.disk_root.percent}%</span></div>`;
        html += `<div class="progress-bar"><div class="progress-fill ${dc}" style="width:${d.disk_root.percent || 0}%"></div></div>`;
    }

    // 负载
    if (d.load_avg) {
        html += `<div class="metric" style="margin-top:8px"><span class="metric-label">LOAD</span><span class="metric-value">${d.load_avg['1m'] ?? '-'} / ${d.load_avg['5m'] ?? '-'} / ${d.load_avg['15m'] ?? '-'}</span></div>`;
    }

    html += `<div class="metric"><span class="metric-label">PROC</span><span class="metric-value">${d.process_count || '-'}</span></div>`;
    html += `<div class="metric"><span class="metric-label">UP</span><span class="metric-value">${formatUptime(d.uptime_hours || 0)}</span></div>`;

    // 网络
    if (d.network_ifaces && d.network_ifaces.length) {
        for (const iface of d.network_ifaces) {
            const name = iface.name.length > 14 ? iface.name.slice(0, 14) : iface.name;
            html += `<div class="metric"><span class="metric-label">${esc(name)}</span><span class="metric-value">↑${fmtBytes(iface.up_bytes_s || 0)} ↓${fmtBytes(iface.down_bytes_s || 0)}</span></div>`;
        }
    } else if (d.network) {
        html += `<div class="metric"><span class="metric-label">NET</span><span class="metric-value">${d.network.bytes_sent_mb || 0} / ${d.network.bytes_recv_mb || 0} MB</span></div>`;
    }

    html += `</div>`;
    return html;
}

// ── 自动轮换 ──
function startAutoCycle() {
    if (autoCycleTimer) clearInterval(autoCycleTimer);
    if (systemNodes.length <= 1 || lockedSystemIdx >= 0) return;
    autoCycleTimer = setInterval(() => {
        if (lockedSystemIdx >= 0) return;
        currentSystemIdx = (currentSystemIdx + 1) % systemNodes.length;
        render(allNodes);
    }, SYSTEM_CYCLE_INTERVAL);
}

// ── 指示器点击事件（事件委托）──
dashboard.addEventListener('click', function(e) {
    const dot = e.target.closest('.sys-dot');
    if (!dot) return;
    const idx = parseInt(dot.dataset.idx);
    if (isNaN(idx)) return;
    currentSystemIdx = idx;
    render(allNodes);
});

dashboard.addEventListener('dblclick', function(e) {
    const dot = e.target.closest('.sys-dot');
    if (!dot) return;
    e.preventDefault();
    const idx = parseInt(dot.dataset.idx);
    if (isNaN(idx)) return;
    if (lockedSystemIdx === idx) {
        lockedSystemIdx = -1;
    } else {
        lockedSystemIdx = idx;
        currentSystemIdx = idx;
    }
    render(allNodes);
});

// ── 卡片渲染 ──
function renderErrorCard(cname, error) {
    return `<div class="card error">
        <div class="card-title"><span class="icon">${ICONS[cname] || '❓'}</span> ${COLLECTOR_TITLES[cname] || cname}</div>
        <div class="error-msg">❌ ${esc(error || '未知错误')}</div>
    </div>`;
}

function renderCard(cname, data) {
    switch (cname) {
        case 'system': return renderSystemCard(data);
        case 'gold':   return renderGoldCard(data, false);
        case 'weather': return renderWeatherCard(data);
        case 'port':   return renderPortCard(data);
        default:       return renderGenericCard(cname, data);
    }
}

function diskColor(pct) { return pct > 90 ? 'red' : pct > 70 ? 'orange' : 'green'; }

function renderSystemCard(d) { return ''; }

// ── Gold 卡片（支持过期数据红色显示）──
function renderMetalRow(label, m, stale) {
    if (!m) return '';
    const priceColor = stale ? 'var(--red)' : 'var(--orange)';
    const opacity = stale ? 'opacity:0.6;' : '';
    return `
    <div style="margin-bottom:10px;padding-bottom:8px;border-bottom:1px solid rgba(255,255,255,0.08);${opacity}">
        <div style="font-size:0.85em;color:var(--text-muted);margin-bottom:4px">${esc(label)}${stale ? ' <span style="color:var(--red);font-size:0.8em">⚠ 未更新</span>' : ''}</div>
        <div class="metric">
            <span class="metric-label">卖出价</span>
            <span class="metric-value" style="color:${priceColor};font-size:1.2em">${m.sell_price || '-'} ${esc(m.unit)}</span>
        </div>
        <div class="metric">
            <span class="metric-label">今日价</span>
            <span class="metric-value">${m.today_price || '-'}</span>
        </div>
        <div class="metric">
            <span class="metric-label">最高 / 最低</span>
            <span class="metric-value" style="color:${stale ? 'var(--red)' : 'var(--green)'}">${m.high_price || '-'}</span> / <span class="metric-value" style="color:var(--red)">${m.low_price || '-'}</span>
        </div>
        ${m.updated ? `<div style="font-size:0.75em;color:var(--text-muted)">更新: ${esc(m.updated)}</div>` : ''}
    </div>`;
}

function renderGoldCard(d, stale) {
    const metals = d.metals || d;
    const dateStr = d.date ? `(${esc(d.date)})` : '';
    const staleTag = stale ? ' <span style="color:var(--red);font-size:0.8em">⚠ 数据未刷新</span>' : '';
    let html = `<div class="card"${stale ? ' style="border-color:var(--red)"' : ''}>
        <div class="card-title"><span class="icon">🥇</span> 贵金属行情 ${dateStr}${staleTag}</div>`;
    html += renderMetalRow('黄金 9999', metals['黄金_9999'] || metals.gold9999, stale);
    html += renderMetalRow('伦敦金 (现货黄金)', metals['伦敦金(现货黄金)'] || metals.london_gold, stale);
    html += renderMetalRow('白银', metals['白银价格'] || metals.silver, stale);
    html += `<div class="metric"><span class="metric-label">数据源</span><span class="metric-value">${esc(d.source || '-')}</span></div></div>`;
    return html;
}

function renderWeatherCard(d) {
    return `<div class="card">
        <div class="card-title"><span class="icon">🌤️</span> 天气 — ${esc(d.city || '')}</div>
        <div class="weather-main">
            <span class="weather-temp">${d.temperature_c || '-'}°C</span>
            <div>
                <div class="weather-desc">${esc(d.description || '')}</div>
                <div style="font-size:0.85em;color:var(--text-muted)">体感 ${d.feels_like_c || '-'}°C</div>
            </div>
        </div>
        <div class="metric"><span class="metric-label">湿度</span><span class="metric-value">${d.humidity || '-'}%</span></div>
        <div class="metric"><span class="metric-label">风速</span><span class="metric-value">${d.wind_kmph || '-'} km/h ${esc(d.wind_dir || '')}</span></div>
        <div class="metric"><span class="metric-label">能见度</span><span class="metric-value">${d.visibility_km || '-'} km</span></div>
        <div class="metric"><span class="metric-label">紫外线</span><span class="metric-value">${d.uv_index || '-'}</span></div>
        <div class="metric"><span class="metric-label">气压</span><span class="metric-value">${d.pressure_mb || '-'} hPa</span></div>
    </div>`;
}

function renderPortCard(d) {
    let rows = '';
    for (const t of (d.targets || [])) {
        const status = t.reachable ? 'up' : 'down';
        const label = t.reachable ? '✅ 可达' : '❌ 不可达';
        const latency = t.latency_ms != null ? ` (${t.latency_ms}ms)` : '';
        rows += `<tr>
            <td>${esc(t.name || t.host)}<br><span style="font-size:0.8em;color:var(--text-muted)">${esc(t.host || '')}:${t.port || ''}</span></td>
            <td><span class="port-status ${status}">${label}${latency}</span></td>
        </tr>`;
    }
    const s = d.summary || {};
    return `<div class="card">
        <div class="card-title"><span class="icon">🔌</span> 端口检测</div>
        <div class="metric" style="margin-bottom:8px">
            <span class="metric-label">汇总</span>
            <span class="metric-value">
                <span style="color:var(--green)">${s.reachable || 0} 可达</span> /
                <span style="color:var(--red)">${s.unreachable || 0} 不可达</span> /
                共 ${s.total || 0}
            </span>
        </div>
        <table class="port-table">${rows}</table>
    </div>`;
}

function renderGenericCard(cname, data) {
    return `<div class="card">
        <div class="card-title"><span class="icon">❓</span> ${esc(cname)}</div>
        <pre style="font-size:0.85em;white-space:pre-wrap;color:var(--text-muted)">${esc(JSON.stringify(data, null, 2))}</pre>
    </div>`;
}

// ── 工具函数 ──
function esc(s) { if (s == null) return ''; const d = document.createElement('div'); d.textContent = String(s); return d.innerHTML; }
function timeAgo(ts) {
    const diff = (Date.now() / 1000) - ts;
    if (diff < 10) return '刚刚';
    if (diff < 60) return `${Math.floor(diff)}秒前`;
    if (diff < 3600) return `${Math.floor(diff / 60)}分钟前`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}小时前`;
    return `${Math.floor(diff / 86400)}天前`;
}
function formatUptime(hours) {
    if (hours < 1) return `${Math.round(hours * 60)}分钟`;
    if (hours < 24) return `${hours.toFixed(1)}小时`;
    return `${(hours / 24).toFixed(1)}天`;
}
function fmtBytes(b) {
    if (b >= 1048576) return (b / 1048576).toFixed(1) + ' MB/s';
    if (b >= 1024) return (b / 1024).toFixed(0) + ' KB/s';
    return b + ' B/s';
}

// ── 启动 ──
refreshBtn.addEventListener('click', fetchAndRender);
fetchAndRender();
setInterval(fetchAndRender, REFRESH_INTERVAL);
