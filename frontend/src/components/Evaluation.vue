<script setup>
import { computed, onMounted, ref } from 'vue'

const data = ref(null)
const missing = ref(false)
const setIndex = ref(0)
const target = ref(0.9)

onMounted(async () => {
  try {
    const response = await fetch(`${import.meta.env.BASE_URL}results.json`)
    if (!response.ok) throw new Error('missing')
    data.value = await response.json()
    target.value = data.value.default_target
  } catch {
    missing.value = true
  }
})

const current = computed(() => data.value?.sets[setIndex.value])
const targets = computed(() => current.value?.gate.map((g) => g.target) ?? [])
const rowFor = (set, t) => set.gate.find((g) => g.target === t) ?? set.gate[0]
const selected = computed(() => current.value && rowFor(current.value, target.value))
const pct = (k, n) => `${Math.round((100 * k) / n)}%`
</script>

<template>
  <p v-if="missing" class="card muted">
    No results file yet. From the backend folder run
    <code>python -m scripts.export_results</code>, then reload.
  </p>
  <p v-else-if="!data" class="card muted">Loading results…</p>

  <div v-else class="eval">
    <section class="card">
      <div class="examples">
        <button v-for="(s, i) in data.sets" :key="s.label" type="button" class="chip"
                :aria-pressed="i === setIndex" :class="{ on: i === setIndex }"
                @click="setIndex = i">{{ s.label }}</button>
      </div>
      <p class="muted">{{ current.note }}</p>

      <label for="eval-target">Strictness (reliability target): {{ Math.round(target * 100) }}%</label>
      <div class="examples">
        <button v-for="t in targets" :key="t" type="button" class="chip"
                :class="{ on: t === target }" @click="target = t">{{ Math.round(t * 100) }}%</button>
      </div>

      <div class="tiles">
        <div class="tile"><span class="muted">Always small</span>
          <strong>{{ pct(current.always_small.correct, current.n) }} right</strong>
          <span class="muted">{{ current.always_small.cost }}% cost</span></div>
        <div class="tile"><span class="muted">Always large</span>
          <strong>{{ pct(current.always_large.correct, current.n) }} right</strong>
          <span class="muted">100% cost</span></div>
        <div class="tile accent"><span class="muted">NeuroRoute at {{ Math.round(target * 100) }}%</span>
          <strong>{{ selected.correct }}/{{ selected.n }} right</strong>
          <span class="muted">{{ selected.cost }}% cost</span></div>
      </div>
      <p class="muted">
        Of {{ selected.n }} questions: {{ selected.small_accepted }} answered by the small
        model, {{ selected.escalated }} escalated to the large model,
        {{ selected.skipped }} sent straight to large. Wrong small answers accepted:
        {{ selected.wrong_accepted }}.
      </p>
    </section>

    <section class="card">
      <h2>All targets</h2>
      <table>
        <thead><tr><th>Target</th><th>Correct</th><th>Cost</th><th>Small</th><th>Escal.</th>
          <th>Skipped</th><th>Wrong acc.</th></tr></thead>
        <tbody>
          <tr v-for="g in current.gate" :key="g.target" :class="{ on: g.target === target }">
            <td>{{ Math.round(g.target * 100) }}%</td><td>{{ g.correct }}/{{ g.n }}</td>
            <td>
              <span class="bar" :style="{ width: Math.min(g.cost, 100) + '%' }" />
              {{ g.cost }}%
            </td>
            <td>{{ g.small_accepted }}</td><td>{{ g.escalated }}</td>
            <td>{{ g.skipped }}</td><td>{{ g.wrong_accepted }}</td>
          </tr>
        </tbody>
      </table>
      <p class="muted">Cost is relative to always using the large model (small tokens + 2 × large tokens).</p>

      <template v-if="current.groups">
        <h2>By topic</h2>
        <table>
          <thead><tr><th>Group</th><th>Questions</th><th>Correct</th><th>Cost</th><th>Wrong acc.</th></tr></thead>
          <tbody>
            <tr v-for="g in current.groups" :key="g.label">
              <td>{{ g.label }}</td><td>{{ g.n }}</td>
              <td>{{ rowFor(g, target).correct }}/{{ g.n }}</td>
              <td>{{ rowFor(g, target).cost }}%</td><td>{{ rowFor(g, target).wrong_accepted }}</td>
            </tr>
          </tbody>
        </table>
        <p class="muted">Groups are small: treat a difference of one or two questions as noise.</p>
      </template>
    </section>

    <section class="card">
      <h2>Why a small answer is accepted</h2>
      <p class="muted">
        A small answer is accepted when the lower end of a 95% interval on how often that model
        was right, for answers with this much evidence, reaches your target. This is a routing
        heuristic, not a guarantee: the interval counts every calibration question as an
        independent trial, but they come from only 10 problem types, so it is too optimistic
        for a new kind of question. Counting problem types instead, the bound is much lower
        (small model, fully checked answers: 0.95 by question, about 0.62 by problem type).
      </p>
      <table>
        <thead><tr><th>Model</th><th>Evidence</th><th>Right</th><th>Lower bound</th></tr></thead>
        <tbody>
          <tr v-for="c in data.calibration" :key="c.model + c.evidence">
            <td>{{ c.model }}</td><td>{{ c.evidence.replace('_', ' ') }}</td>
            <td>{{ c.correct }}/{{ c.n }}</td><td>{{ c.lower_bound }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="card">
      <h2>What these results do not show</h2>
      <ul class="limits"><li v-for="l in data.limits" :key="l">{{ l }}</li></ul>
      <p class="muted">Generated {{ data.generated }}<span v-if="data.commit"> at commit {{ data.commit }}</span>.</p>
    </section>
  </div>
</template>
