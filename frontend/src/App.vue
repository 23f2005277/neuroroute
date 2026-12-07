<script setup>
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { solve, warmUp } from './api'
import examples from './examples'
import ResultPanel from './components/ResultPanel.vue'
import RouteGraph from './components/RouteGraph.vue'
import Evaluation from './components/Evaluation.vue'

const view = ref('solve')

const form = reactive({ question: '', fields: [{ name: '', unit: '' }], target: 0.9 })
const result = ref(null)
const failure = ref(null)
const busy = ref(false)
const slow = ref(false)
let slowTimer

onMounted(warmUp)
onBeforeUnmount(() => clearTimeout(slowTimer))

function load(example) {
  form.question = example.question
  form.fields = example.fields.map((f) => ({ ...f }))
  result.value = failure.value = null
}

async function submit() {
  busy.value = true
  slow.value = false
  clearTimeout(slowTimer)
  slowTimer = setTimeout(() => { slow.value = true }, 6000)
  result.value = failure.value = null
  try {
    // Empty rows are ignored; half-filled rows are reported by the backend.
    const fields = form.fields
      .map((f) => ({ name: f.name.trim(), unit: f.unit.trim() }))
      .filter((f) => f.name || f.unit)
    if (fields.some((f) => !f.name || !f.unit)) {
      throw { message: 'Give every requested answer both a name and a unit.' }
    }
    result.value = await solve({
      question: form.question.trim(),
      answer_fields: fields,
      reliability_target: Number(form.target),
    })
  } catch (error) {
    failure.value = { message: error.message || 'Something went wrong.', route: error.route }
  } finally {
    clearTimeout(slowTimer)
    busy.value = false
  }
}
</script>

<template>
  <header>
    <h1>NeuroRoute</h1>
    <p>Starts with a small model, checks its work, and escalates only when needed.</p>
  </header>

  <nav class="tabs" aria-label="Pages">
    <button type="button" class="chip" :class="{ on: view === 'solve' }" @click="view = 'solve'">Solve</button>
    <button type="button" class="chip" :class="{ on: view === 'eval' }" @click="view = 'eval'">Evaluation</button>
  </nav>

  <Evaluation v-if="view === 'eval'" />
  <main v-else>
    <section class="card">
      <div class="examples">
        <span class="muted">Try:</span>
        <button v-for="e in examples" :key="e.label" type="button" class="chip"
                :disabled="busy" @click="load(e)">{{ e.label }}</button>
      </div>

      <form @submit.prevent="submit">
        <label for="question">Physics or maths question</label>
        <textarea id="question" v-model="form.question" rows="5" required maxlength="4000" />

        <fieldset>
          <legend>Requested answers</legend>
          <div v-for="(field, i) in form.fields" :key="i" class="field-row">
            <input v-model="field.name" :aria-label="`Answer ${i + 1} name`" placeholder="name, e.g. speed" />
            <input v-model="field.unit" :aria-label="`Answer ${i + 1} unit`" placeholder="unit, e.g. m/s" />
            <button type="button" class="chip" :aria-label="`Remove answer ${i + 1}`"
                    @click="form.fields.splice(i, 1)">✕</button>
          </div>
          <button type="button" class="chip" @click="form.fields.push({ name: '', unit: '' })">
            + Add answer
          </button>
          <p v-if="!form.fields.length" class="muted">
            Without a unit, a passing answer is marked “likely”, not “checked”.
          </p>
        </fieldset>

        <label for="target">Strictness (reliability target): {{ Math.round(form.target * 100) }}%</label>
        <input id="target" v-model="form.target" type="range" min="0.5" max="0.99" step="0.01" />
        <p class="muted">
          A small-model answer is accepted only if its kind of evidence (checked units and
          arithmetic, arithmetic only, or none) has been right often enough on past
          questions to reach this target; otherwise it goes to the large model. This is a
          routing setting, not a guarantee: the past questions come from only 10 problem
          types, so a new kind of question can be less reliable than the target suggests.
        </p>

        <button class="primary" :disabled="busy || !form.question.trim()">
          {{ busy ? 'Routing…' : 'Solve' }}
        </button>
      </form>
    </section>

    <section aria-live="polite">
      <p v-if="busy" class="card muted">
        {{ slow
          ? 'Still working. The server may be waking up from sleep, which can take up to a minute, and rate limits can add a pause.'
          : 'Waiting for the models. Rate limits can add a pause.' }}
      </p>
      <div v-else-if="failure" class="card error" role="alert">{{ failure.message }}</div>
      <ResultPanel v-else-if="result" :result="result" />
      <p v-else class="card muted">The answer and its route will appear here.</p>
      <RouteGraph v-if="result?.route || failure?.route" :route="result?.route || failure.route" />
    </section>
  </main>
</template>
