<script setup>
// PROD-19 首次引导 + 快捷键帮助弹层：同一组件两种模式（onboard / shortcuts）。
// 引导只在首次登录后出现一次（localStorage）；快捷键清单与 App.vue 的键盘处理共用 help.js。
import { computed, nextTick, ref, watch } from "vue";
import { ONBOARDING_STEPS, SHORTCUTS } from "../ui/help.js";

const props = defineProps({
  open: Boolean,
  mode: { type: String, default: "shortcuts" },
});
const emit = defineEmits(["close", "finish-onboard"]);

const step = ref(0);
const closeButton = ref(null);
const steps = ONBOARDING_STEPS;
const isOnboard = computed(() => props.mode === "onboard");
const current = computed(() => steps[Math.min(step.value, steps.length - 1)]);
const isLast = computed(() => step.value >= steps.length - 1);

watch(() => [props.open, props.mode], async ([open]) => {
  if (!open) return;
  step.value = 0;
  await nextTick();
  if (closeButton.value) closeButton.value.focus();
});

function next() {
  if (isLast.value) emit("finish-onboard");
  else step.value += 1;
}
function prev() {
  if (step.value > 0) step.value -= 1;
}
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="help-scrim" @click.self="emit('close')">
      <section class="help-panel" role="dialog" aria-modal="true" aria-labelledby="help-title" :data-mode="mode">
        <header class="help-head">
          <div>
            <p class="help-kicker">{{ isOnboard ? "首次引导" : "快捷键帮助" }}</p>
            <h2 id="help-title">{{ isOnboard ? current.title : "快捷键" }}</h2>
          </div>
          <button ref="closeButton" type="button" class="icon-btn help-close" aria-label="关闭" title="关闭 (Esc)" @click="emit('close')">×</button>
        </header>

        <template v-if="isOnboard">
          <p class="help-body">{{ current.body }}</p>
          <ol class="help-steps" aria-label="引导步骤">
            <li v-for="(item, index) in steps" :key="item.key" :class="{ on: index === step, done: index < step }">
              <button type="button" :aria-label="`第 ${index + 1} 步：${item.title}`" :aria-current="index === step ? 'step' : undefined" @click="step = index">{{ index + 1 }}</button>
            </li>
          </ol>
          <p class="help-tip muted">按键盘 <kbd>?</kbd> 可随时打开快捷键帮助。</p>
          <footer class="help-foot">
            <button type="button" class="ghost" @click="emit('close')">跳过</button>
            <span class="grow"></span>
            <button v-if="step > 0" type="button" class="ghost" @click="prev">上一步</button>
            <button type="button" class="primary" @click="next">{{ isLast ? "开始值班" : "下一步" }}</button>
          </footer>
        </template>

        <template v-else>
          <p class="help-lead muted">在值班台里按下面这些键更快；输入框聚焦时不触发「?」帮助。</p>
          <ul class="help-list" aria-label="快捷键列表">
            <li v-for="item in SHORTCUTS" :key="item.id" class="help-row">
              <span class="help-keys"><kbd v-for="key in item.keys" :key="key">{{ key }}</kbd></span>
              <span class="help-tt"><strong>{{ item.label }}</strong><small>{{ item.hint }}</small></span>
            </li>
          </ul>
          <footer class="help-foot">
            <span class="muted small">按 <kbd>?</kbd> 再次打开 · <kbd>Esc</kbd> 关闭</span>
            <span class="grow"></span>
            <button type="button" class="primary" @click="emit('close')">知道了</button>
          </footer>
        </template>
      </section>
    </div>
  </Teleport>
</template>
