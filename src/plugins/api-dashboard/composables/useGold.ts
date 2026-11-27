import { computed, ref, onMounted, onUnmounted } from "vue";
import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { LazyStore } from "@tauri-apps/plugin-store";

export interface MetalInfo {
  id: string;
  name: string;
  sellPrice: number | null;
  highPrice: number | null;
  lowPrice: number | null;
  unit: string;
  estimated?: boolean;
  quotedAt?: number | null;
  expiresAt?: number | null;
  stale?: boolean;
  error?: string | null;
}

export interface ExchangeRateInfo {
  base: string;
  quote: string;
  rate: number | null;
  quotedAt: number | null;
  expiresAt: number | null;
  stale: boolean;
  error: string | null;
}

export interface MarketRow extends MetalInfo {
  quotedAtText: string;
  breached: boolean;
}

export interface GoldSnapshot {
  ok: boolean;
  stale: boolean;
  nodeName: string | null;
  metals: MetalInfo[];
  exchangeRate?: ExchangeRateInfo | null;
  collectedAt: number | null;
  expiresAt: number | null;
  error: string | null;
}

export interface GoldConnection {
  endpoint: string;
  apiKey: string;
  clientId: string;
}

export interface Threshold {
  max: number | null;
  min: number | null;
}
export type Thresholds = Record<string, Threshold>;
const STORE_KEY = "api-dashboard.thresholds";
export const METAL_META = [
  { id: "gold9999", name: "黄金 9999" },
  { id: "londonGold", name: "伦敦金(现货)" },
] as const;

function formatTime(timestamp: number | null | undefined): string {
  if (timestamp == null) return "时间未知";
  const date = new Date(timestamp * 1000);
  if (!Number.isFinite(date.getTime())) return "时间未知";
  return date.toLocaleString("zh-CN", {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  });
}

export function useGold() {
  const metals = ref<MetalInfo[]>([]);
  const exchangeRate = ref<ExchangeRateInfo | null>(null);
  const nodeName = ref<string | null>(null);
  const collectedAt = ref<number | null>(null);
  const expiresAt = ref<number | null>(null);
  const snapshotStale = ref(false);
  const snapshotError = ref<string | null>(null);
  const now = ref(Date.now());
  const thresholds = ref<Thresholds>({});
  const expired = computed(() => expiresAt.value !== null && now.value / 1000 > expiresAt.value);
  function sourceOld(value: { stale?: boolean; expiresAt?: number | null }): boolean {
    return !!value.stale || (value.expiresAt != null && now.value / 1000 > value.expiresAt);
  }
  const hasData = computed(() => metals.value.some(m => m.sellPrice != null) || exchangeRate.value?.rate != null);
  const allSourcesOld = computed(() => {
    const valid = [
      ...metals.value.filter(m => m.sellPrice != null),
      ...(exchangeRate.value?.rate != null ? [exchangeRate.value] : []),
    ];
    return valid.length > 0 && valid.every(sourceOld);
  });
  const stale = computed(() => snapshotStale.value || expired.value || allSourcesOld.value);
  const lastError = computed(() => snapshotError.value ?? (
    expired.value ? "采集数据已过期，等待新的采集回报" :
    allSourcesOld.value ? "上游行情已过期，等待行情更新" : null
  ));
  const updatedAtText = computed(() => collectedAt.value === null && !hasData.value ? "暂无数据" : formatTime(collectedAt.value));
  const exchangeRateText = computed(() => exchangeRate.value?.rate == null ? "--" : exchangeRate.value.rate.toLocaleString("zh-CN", { minimumFractionDigits: 4, maximumFractionDigits: 6 }));
  const exchangeRateUpdatedAtText = computed(() => formatTime(exchangeRate.value?.quotedAt));
  const exchangeRateStale = computed(() => stale.value || !!exchangeRate.value && sourceOld(exchangeRate.value));
  const rows = computed<MarketRow[]>(() => METAL_META.map(meta => {
    const metal = metals.value.find(m => m.id === meta.id);
    const price = metal?.sellPrice ?? null;
    const old = stale.value || !!metal && sourceOld(metal);
    const threshold = getThreshold(meta.id);
    return {
      ...meta, ...metal,
      name: metal?.estimated ? "9999参考价" : meta.name,
      sellPrice: price, highPrice: metal?.highPrice ?? null, lowPrice: metal?.lowPrice ?? null,
      unit: metal?.unit || (meta.id === "gold9999" ? "元/克" : "美元/盎司"),
      stale: old, quotedAtText: formatTime(metal?.quotedAt),
      breached: !old && price !== null && ((threshold.max != null && price > threshold.max) || (threshold.min != null && price < threshold.min)),
    };
  }));
  let unlisten: UnlistenFn | null = null;
  let clock: ReturnType<typeof setInterval> | null = null;
  let disposed = false;
  let eventRevision = 0;
  const store = new LazyStore("settings.json");

  async function loadThresholds() {
    try {
      const saved = await store.get<Thresholds>(STORE_KEY);
      if (saved) thresholds.value = saved;
    } catch (_) {}
  }
  async function saveThresholds() {
    await store.set(STORE_KEY, thresholds.value);
    await store.save();
  }
  function getThreshold(id: string): Threshold {
    return thresholds.value[id] ?? { max: null, min: null };
  }
  function setThreshold(id: string, t: Threshold) {
    thresholds.value = { ...thresholds.value, [id]: t };
  }
  function applySnapshot(snap: GoldSnapshot) {
    // Apply a complete, coherent node sample; key changes clear every value.
    metals.value = snap.metals;
    exchangeRate.value = snap.exchangeRate ?? null;
    nodeName.value = snap.nodeName;
    collectedAt.value = snap.collectedAt;
    expiresAt.value = snap.expiresAt;
    snapshotStale.value = !snap.ok || snap.stale;
    snapshotError.value = snap.error;
    now.value = Date.now();
  }
  onMounted(async () => {
    clock = setInterval(() => { now.value = Date.now(); }, 1000);
    try {
      // Subscribe first so a delayed cache read cannot overwrite a newer event.
      unlisten = await listen<GoldSnapshot>("gold:data", (event) => {
        if (disposed) return;
        eventRevision++;
        applySnapshot(event.payload);
      });
      if (disposed) { unlisten(); return; }
      const revision = eventRevision;
      const snap = await invoke<GoldSnapshot | null>("get_gold_snapshot");
      if (!disposed && revision === eventRevision && snap) applySnapshot(snap);
    } catch (_) {
      if (!disposed) {
        snapshotStale.value = true;
        snapshotError.value = "无法读取行情监控状态";
      }
    }
    if (!disposed) await loadThresholds();
  });
  onUnmounted(() => {
    disposed = true;
    if (clock) clearInterval(clock);
    unlisten?.();
  });
  return {
    metals, rows, hasData, nodeName, collectedAt, updatedAtText, stale, lastError,
    exchangeRate, exchangeRateText, exchangeRateUpdatedAtText, exchangeRateStale,
    thresholds, getThreshold, setThreshold, saveThresholds, loadThresholds,
  };
}
