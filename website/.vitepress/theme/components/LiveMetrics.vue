<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { activity, stats, type Stats } from '../demo'

const ranges = [
  { hours: 24, label: '24 hours' },
  { hours: 168, label: '7 days' },
  { hours: 720, label: '30 days' },
]
const hours = ref(168)
const data = ref<Stats | null>(null)
const error = ref('')
let timer: number | undefined

async function load() {
  try {
    data.value = await stats(hours.value)
    error.value = ''
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  }
}

function pick(h: number) {
  hours.value = h
  load()
}

let soon: number | undefined
watch(activity, () => {
  clearTimeout(soon)
  soon = window.setTimeout(load, 2500)
})

onMounted(() => {
  load()
  timer = window.setInterval(load, 30000)
})
onUnmounted(() => {
  clearInterval(timer)
  clearTimeout(soon)
})

const peak = computed(() => Math.max(1, ...(data.value?.per_hour.map((h) => h.decisions) ?? [1])))
const total = computed(() => Object.values(data.value?.verdicts ?? {}).reduce((a, b) => a + b, 0))
const share = (v: string) => (total.value ? ((data.value?.verdicts[v] ?? 0) / total.value) * 100 : 0)
const name = (q: Stats['questions'][number]) => q.question_id ?? q.calibration_key
</script>

<template>
  <div class="gc-card met">
    <div class="top">
      <strong>Live traffic on the demo server</strong>
      <div class="rng">
        <button v-for="r in ranges" :key="r.hours" :class="{ on: r.hours === hours }" @click="pick(r.hours)">{{ r.label }}</button>
      </div>
    </div>
    <p v-if="error" class="gc-note">The metrics are not available right now: {{ error }}</p>
    <p v-else-if="!data" class="gc-note">Loading…</p>
    <template v-else>
      <p v-if="!data.decisions" class="gc-note">No decisions logged in this window yet. Run the demo above and they show up here.</p>
      <template v-else>
        <div class="kpis">
          <div><b>{{ data.decisions }}</b><span>decisions</span></div>
          <div><b>{{ data.latency_ms.p50 ?? '–' }} ms</b><span>median inference</span></div>
          <div><b>{{ data.latency_ms.p95 ?? '–' }} ms</b><span>95th percentile</span></div>
        </div>

        <p class="lbl">Decisions per hour (UTC)</p>
        <div class="bars" role="img" :aria-label="`${data.per_hour.length} hours with traffic`">
          <i v-for="h in data.per_hour" :key="h.hour" :style="{ height: (h.decisions / peak) * 100 + '%' }" :title="`${h.hour}: ${h.decisions}`" />
        </div>

        <p class="lbl">Verdicts</p>
        <div class="split">
          <span v-for="v in ['act', 'review', 'escalate']" :key="v" :class="v" :style="{ width: share(v) + '%' }" :title="`${v}: ${data.verdicts[v] ?? 0}`" />
        </div>
        <p class="gc-note legend">
          <template v-for="v in ['act', 'review', 'escalate']" :key="v"><span class="gc-badge" :class="v">{{ v }}</span> {{ data.verdicts[v] ?? 0 }}&nbsp;&nbsp;</template>
        </p>

        <table class="qs">
          <thead><tr><th>question</th><th>answers</th><th>labels from visitors</th><th>accuracy on those labels</th></tr></thead>
          <tbody>
            <tr v-for="q in data.questions" :key="q.calibration_key">
              <td>{{ name(q) }}</td>
              <td>{{ q.answers }}</td>
              <td>{{ q.feedback }}</td>
              <td>{{ q.accuracy === null ? '–' : (q.accuracy * 100).toFixed(0) + '%' }}</td>
            </tr>
          </tbody>
        </table>
      </template>
    </template>
    <p class="gc-note">Straight from <code>GET /v1/stats</code> on the demo server: counts and timings only, no text. Labels come from visitors marking answers right or wrong, so treat the accuracy column as a small anonymous sample.</p>
  </div>
</template>

<style scoped>
.top { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.rng { display: flex; gap: 6px; }
.rng button { padding: 4px 10px; border-radius: 999px; border: 1px solid var(--gc-border); background: transparent; color: var(--vp-c-text-2); cursor: pointer; font-size: 13px; }
.rng button.on { background: var(--vp-c-brand-soft); border-color: var(--vp-c-brand-1); color: var(--vp-c-brand-1); }
.kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 14px 0; }
.kpis div { display: flex; flex-direction: column; }
.kpis b { font-size: 24px; }
.kpis span { font-size: 12px; color: var(--vp-c-text-2); }
.lbl { font: 600 11px var(--vp-font-family-mono); text-transform: uppercase; letter-spacing: .08em; color: var(--vp-c-text-3); margin: 14px 0 6px; }
.bars { display: flex; align-items: flex-end; gap: 2px; height: 70px; }
.bars i { flex: 1; min-width: 2px; background: var(--vp-c-brand-1); border-radius: 2px 2px 0 0; min-height: 2px; }
.split { display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: var(--vp-c-default-soft); }
.split .act { background: var(--gc-act); }
.split .review { background: var(--gc-review); }
.split .escalate { background: var(--gc-escalate); }
.legend { margin: 8px 0 0; }
.qs { width: 100%; font-size: 13px; margin: 14px 0 8px; border-collapse: collapse; display: table; }
.qs th, .qs td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--gc-border); }
</style>
