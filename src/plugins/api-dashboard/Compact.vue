<script setup lang="ts">
import { Badge } from "@/components/ui/badge";
import { Globe } from "lucide-vue-next";
import { useGold } from "./composables/useGold";
import MarketData from "./MarketData.vue";

const { rows, hasData, stale, lastError, updatedAtText, exchangeRate, exchangeRateText, exchangeRateUpdatedAtText, exchangeRateStale } = useGold();
</script>

<template>
  <div class="w-full min-w-0 space-y-1">
    <div class="flex items-center justify-between gap-1 px-1.5 py-0.5">
      <div class="flex items-center gap-1.5">
        <Globe class="h-3.5 w-3.5 text-muted-foreground" />
        <span class="text-xs text-muted-foreground font-medium">金价与汇率 · V2</span>
      </div>
      <Badge variant="outline" class="shrink-0 text-[10px] px-1 py-0 h-4" :class="stale || lastError ? 'text-yellow-600 dark:text-yellow-500 border-yellow-500/50' : ''">
        {{ stale ? "数据异常" : lastError ? "部分异常" : hasData ? "在线" : "等待" }}
      </Badge>
    </div>
    <p class="px-1.5 text-[10px] text-muted-foreground tabular-nums" title="节点采集时间，按本地时区显示">采集更新：{{ updatedAtText }}</p>
    <p v-if="lastError" class="px-1.5 text-[10px] text-yellow-600 dark:text-yellow-500 break-words">{{ lastError }}</p>
    <MarketData :rows="rows" :exchange-rate="exchangeRate" :exchange-rate-text="exchangeRateText"
      :exchange-rate-updated-at-text="exchangeRateUpdatedAtText" :exchange-rate-stale="exchangeRateStale" />
  </div>
</template>
