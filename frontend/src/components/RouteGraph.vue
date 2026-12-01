<script setup>
import { computed } from 'vue'
import { duration } from '../format'

const props = defineProps({ route: { type: Array, required: true } })

const titles = { small_solver: 'Small model', large_solver: 'Large model',
                 second_solver: 'Second opinion' }
const labels = { format: 'Format', dimensions: 'Units', recompute: 'Recompute',
                 bounds: 'Bounds' }
const marks = { pass: '✓', fail: '✕', not_applicable: '–', ok: '✓', error: '!' }

// One stage per model call, followed by the checks run on its answer.
const stages = computed(() => {
  const out = []
  for (const step of props.route) {
    if (step.node.endsWith('_solver')) out.push({ solver: step, checks: [], repair: null })
    else if (step.node === 'calculator_repair') out.at(-1).repair = step
    else out.at(-1).checks.push(step)
  }
  return out
})
const problems = (stage) => stage.checks.filter((c) => c.result !== 'pass' && c.detail)
</script>

<template>
  <div class="route">
    <h2>Route taken</h2>
    <ol>
      <li v-for="(stage, i) in stages" :key="i">
        <div v-if="i" class="link">↓ escalated</div>
        <div class="node" :class="stage.solver.result">
          <div class="node-head">
            <strong>{{ titles[stage.solver.node] }}</strong>
            <span v-if="stage.solver.cached" class="badge">cached</span>
          </div>
          <div class="muted">{{ stage.solver.detail }}</div>
          <div v-if="stage.solver.tokens" class="muted">
            {{ stage.solver.tokens }} tokens · {{ duration(stage.solver.latency_ms) }}
          </div>
          <ul v-if="stage.checks.length" class="checks">
            <li v-for="(c, j) in stage.checks" :key="j" class="check" :class="c.result"
                :title="c.detail">
              <span aria-hidden="true">{{ marks[c.result] }}</span>
              {{ labels[c.node] || c.node }}
              <span class="sr-only">{{ c.result.replace('_', ' ') }}</span>
            </li>
          </ul>
          <p v-for="(c, j) in problems(stage)" :key="'p' + j" class="problem">
            {{ labels[c.node] || c.node }}: {{ c.detail }}
          </p>
        </div>
        <div v-if="stage.repair" class="node repair">
          <strong>Calculator repair · 0 tokens</strong>
          <div class="muted">{{ stage.repair.detail }}</div>
        </div>
      </li>
    </ol>
  </div>
</template>
