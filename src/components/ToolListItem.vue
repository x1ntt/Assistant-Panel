<script setup lang="ts">
import { usePanelStore } from "@/stores/panel";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Maximize2, GripVertical, Plus, EyeOff } from "lucide-vue-next";
import type { PanelPlugin } from "@/plugins/types";
import * as icons from "lucide-vue-next";
import { computed, provide, ref, onMounted } from "vue";
import { LazyStore } from "@tauri-apps/plugin-store";
import { CardHeaderKey, type CardHeaderOptions } from "@/composables/cardHeader";

const props = defineProps<{
  plugin: PanelPlugin;
}>();

const emit = defineEmits<{
  pointerDown: [e: PointerEvent];
}>();

const panel = usePanelStore();
const diaryBlur = ref(false);
const privacyReady = ref(false);
const privacyError = ref("");
const privacyStore = new LazyStore("settings.json");
onMounted(async () => {
  if (props.plugin.id !== "diary") return;
  try { diaryBlur.value = (await privacyStore.get<boolean>("diary.blurOnLeave")) === true; }
  catch { privacyError.value = "无法读取隐私设置"; }
  finally { privacyReady.value = true; }
});
async function toggleDiaryBlur() {
  diaryBlur.value = !diaryBlur.value;
  try {
    await privacyStore.set("diary.blurOnLeave", diaryBlur.value);
    await privacyStore.save();
    privacyError.value = "";
  } catch { privacyError.value = "隐私设置未保存，重启后可能恢复"; }
}

const iconComponent = computed(() => {
  return (icons as Record<string, unknown>)[props.plugin.icon] ?? icons.Circle;
});

// Card header integration: the compact view reports its count badge and
// optional add-action, which we render in this shared title bar.
// Store a getter to avoid ref-in-ref unwrap typing issues.
const countGetter = ref<(() => number) | null>(null);
const cardOnAdd = ref<(() => void) | null>(null);
const displayCount = computed(() => (countGetter.value ? countGetter.value() : null));

provide(CardHeaderKey, {
  register(opts: CardHeaderOptions) {
    countGetter.value = opts.count ? () => opts.count!.value : null;
    cardOnAdd.value = opts.onAdd ?? null;
  },
});
</script>

<template>
  <div class="tool-card border border-border rounded-sm overflow-hidden"
    :class="{ 'diary-private': plugin.id === 'diary' && (!privacyReady || diaryBlur) }">
    <div
      class="flex items-center justify-between px-2 py-1 border-b border-border bg-muted/30 cursor-grab active:cursor-grabbing select-none"
      @pointerdown="emit('pointerDown', $event)"
    >
      <div class="flex items-center gap-1.5 min-w-0">
        <GripVertical class="h-3 w-3 text-muted-foreground/50 shrink-0" />
        <component :is="iconComponent" class="h-3 w-3 text-muted-foreground shrink-0" />
        <span class="text-[10px] text-muted-foreground truncate">{{ plugin.name }}</span>
        <Badge
          v-if="displayCount !== null"
          variant="outline"
          class="text-[8px] px-1 py-0 h-3.5 shrink-0"
        >{{ displayCount }}</Badge>
      </div>
      <div class="flex items-center gap-0.5 shrink-0">
        <Button
          v-if="cardOnAdd"
          :title="'添加' + plugin.name"
          :aria-label="'添加' + plugin.name"
          variant="ghost"
          size="icon"
          class="h-5 w-5"
          @click.stop="cardOnAdd()"
          @pointerdown.stop
        >
          <Plus class="h-3 w-3" />
        </Button>
        <Button v-if="plugin.id === 'diary'" variant="ghost" size="icon" class="h-5 w-5"
          :class="diaryBlur ? 'text-primary bg-primary/10' : ''" :disabled="!privacyReady"
          :title="diaryBlur ? '关闭离开模糊' : '启用离开模糊'"
          :aria-label="diaryBlur ? '关闭离开模糊' : '启用离开模糊'" :aria-pressed="diaryBlur"
          @pointerdown.stop @click.stop="toggleDiaryBlur"><EyeOff class="h-3 w-3" /></Button>
        <Button
          v-if="plugin.floatingView && plugin.showFloatingButton !== false"
          :title="'打开' + plugin.name + '悬浮窗'"
          :aria-label="'打开' + plugin.name + '悬浮窗'"
          variant="ghost"
          size="icon"
          class="h-5 w-5"
          @click.stop="panel.openFloatingPanel(plugin.id)"
          @pointerdown.stop
        >
          <Maximize2 class="h-3 w-3" />
        </Button>
      </div>
    </div>
    <p v-if="privacyError" role="alert" class="px-2 text-[10px] text-destructive">{{ privacyError }}</p>
    <div class="tool-card-content px-2 py-1">
      <component :is="plugin.compactView" />
    </div>
  </div>
</template>

<style scoped>
.diary-private:not(:hover) > .tool-card-content {
  filter: blur(6px);
  user-select: none;
}
</style>
