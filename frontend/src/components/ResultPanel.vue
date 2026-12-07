<script setup>
import { computed } from 'vue'
import { choiceLetter, duration, number, usd } from '../format'

const props = defineProps({ result: { type: Object, required: true } })

const repaired = computed(() => props.result.route.some((s) => s.node === 'calculator_repair'))
const allCached = computed(() =>
  props.result.route.filter((s) => s.node.endsWith('_solver') && s.result !== 'error')
    .every((s) => s.cached))
const meaning = {
  checked: 'Passed every check that applied. This is not proof of correctness.',
  likely: 'Accepted with weaker evidence, such as a repair or agreement between models.',
  unverified: 'The checks could not confirm this answer. Do not rely on it.',
}
</script>

<template>
  <div class="card">
    <span class="badge" :class="result.status">{{ result.status }}</span>
    <span v-if="repaired" class="badge likely">repaired by calculator</span>
    <p class="muted">{{ meaning[result.status] }}</p>

    <p v-if="!result.answers.length">No answer was produced.</p>
    <div v-for="a in result.answers" :key="a.name" class="answer">
      <div class="muted">{{ a.name.replaceAll('_', ' ') }}</div>
      <template v-if="choiceLetter(a)">
        <div class="value">Option {{ choiceLetter(a) }}</div>
        <p class="muted">
          A multiple-choice answer. NeuroRoute's checks work on numbers with units, so
          they could not verify it; the badge reflects the models' agreement only.
        </p>
      </template>
      <template v-else>
        <div class="value">{{ number(a.value) }}
          <small v-if="a.unit !== 'dimensionless'">{{ a.unit }}</small>
        </div>
        <code>{{ a.expression }}</code>
      </template>
      <div class="muted">
        <span v-for="v in a.variables" :key="v.name" class="variable">
          {{ v.name }} = {{ number(v.value) }} {{ v.unit === 'dimensionless' ? '' : v.unit }}
        </span>
      </div>
    </div>

    <dl class="totals">
      <div><dt>Tokens</dt><dd>{{ result.totals.tokens }}</dd></div>
      <div><dt>Latency</dt><dd>{{ duration(result.totals.latency_ms) }}</dd></div>
      <div><dt>Est. list cost</dt><dd>{{ usd(result.totals.est_cost_usd) }}</dd></div>
    </dl>
    <p v-if="allCached" class="muted">
      Replayed from cache: no new tokens were used. Figures are from the original calls.
    </p>
  </div>
</template>
