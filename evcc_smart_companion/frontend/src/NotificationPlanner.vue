<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { api, ApiError, numberOrDash } from './api'
import type { Language } from './api'

const props = defineProps<{ reference: string; csrf: string; lang: Language; t: (key: string) => string }>()
type Planner = {
  vehicle: string; loadpoint: string; simulation: boolean; dry_run: boolean; timezone: string;
  percentages: number[]; deadlines: string[]; deadline?: string;
  amount?: { kind: 'percent' | 'energy' | 'soc'; value: string };
}
type Result = {
  status: 'saved' | 'dry_run' | 'warning';
  plan: { goal: number; kind: 'energy' | 'soc'; stored?: number | null; deadline: string };
}
const plan = ref<Planner>()
const amountChoice = ref('')
const deadlineChoice = ref('')
const manualAmount = ref('')
const manualDeadline = ref('')
const result = ref<Result>()
const busy = ref(false)
const loading = ref(true)
const error = ref('')
const path = `notification-plan/${encodeURIComponent(props.reference)}`

function showError(reason: unknown) {
  error.value = props.t(reason instanceof ApiError ? reason.message : 'request_failed')
}

function date(value: string) {
  return new Intl.DateTimeFormat(props.lang === 'nl' ? 'nl-NL' : 'en-GB', {
    dateStyle: 'medium', timeStyle: 'short', timeZone: plan.value?.timezone,
  }).format(new Date(value))
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const data = await api<Planner>(path)
    plan.value = data
    if (data.amount) {
      const { kind, value } = data.amount
      if (kind === 'percent' && data.percentages.includes(Number(value))) {
        amountChoice.value = String(Number(value))
      } else {
        amountChoice.value = 'manual'
        manualAmount.value = kind === 'soc' ? `SoC ${value}` : kind === 'energy' ? `${value} kWh` : value
      }
    } else if (!data.percentages.length) {
      amountChoice.value = 'manual'
    }
    if (data.deadline) {
      const selected = data.deadlines.find(value => Date.parse(value) === Date.parse(data.deadline!))
      deadlineChoice.value = selected ?? 'manual'
      if (!selected) manualDeadline.value = data.deadline
    }
  } catch (reason) { showError(reason) }
  finally { loading.value = false }
}

watch([amountChoice, deadlineChoice, manualAmount, manualDeadline], () => {
  if (result.value?.status === 'warning') result.value = undefined
})
onMounted(load)

async function submit(force: boolean) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    result.value = await api<Result>(path, props.csrf, 'POST', {
      amount: (amountChoice.value === 'manual' ? manualAmount.value : amountChoice.value).trim(),
      deadline: (deadlineChoice.value === 'manual' ? manualDeadline.value : deadlineChoice.value).trim(),
      force,
    })
  } catch (reason) { showError(reason) }
  finally { busy.value = false }
}
</script>

<template>
  <section class="panel form-panel">
    <p v-if="loading" role="status">{{ t('waiting') }}</p>
    <div v-if="error" class="feedback error" role="alert">{{ error }}</div>
    <button v-if="!plan && !loading && error" type="button" @click="load">{{ t('retry') }}</button>
    <template v-if="plan">
      <div>
        <h2>{{ plan.vehicle }}</h2>
        <p v-if="plan.simulation">{{ t('plannerSimulation') }}</p>
        <p v-else>{{ plan.loadpoint }}</p>
        <p v-if="plan.dry_run">{{ t('dryHelp') }}</p>
      </div>
      <div v-if="result && result.status !== 'warning'" class="feedback success" role="status">
        <div>
          <strong>{{ t(result.status === 'dry_run' ? 'plannerDryRun' : 'plan_created') }}</strong>
          <p>{{ numberOrDash(result.plan.goal, lang, 3) }} {{ result.plan.kind === 'soc' ? '% SoC' : 'kWh · ' + t('metered') }}</p>
          <p>{{ t('deadline') }} · {{ date(result.plan.deadline) }}</p>
        </div>
      </div>
      <form v-else @submit.prevent="submit(false)" class="planner-form">
        <label>{{ t('amount') }}
          <select v-model="amountChoice" required>
            <option value="" disabled>{{ t('choose') }}</option>
            <option v-for="value in plan.percentages" :key="value" :value="String(value)">+{{ value }}%</option>
            <option value="manual">{{ t('plannerManual') }}</option>
          </select>
        </label>
        <label v-if="amountChoice === 'manual'">{{ t('plannerCustomAmount') }}
          <input v-model="manualAmount" required maxlength="80" :placeholder="t('amountHint')">
        </label>
        <label>{{ t('deadline') }}
          <select v-model="deadlineChoice" required>
            <option value="" disabled>{{ t('choose') }}</option>
            <option v-for="value in plan.deadlines" :key="value" :value="value">{{ date(value) }}</option>
            <option value="manual">{{ t('otherDeadline') }}</option>
          </select>
          <small>{{ plan.timezone }}</small>
        </label>
        <label v-if="deadlineChoice === 'manual'">{{ t('otherDeadline') }}
          <input v-model="manualDeadline" required maxlength="80" :placeholder="t('deadlineHint')">
        </label>
        <p v-if="result?.status === 'warning'" role="status">{{ t('deadline_warning') }}</p>
        <div class="toolbar">
          <button v-if="result?.status === 'warning'" class="primary" type="button" :disabled="busy" @click="submit(true)">{{ t('plannerForce') }}</button>
          <button v-else class="primary" :disabled="busy" type="submit">{{ t('plannerSubmit') }}</button>
        </div>
      </form>
    </template>
  </section>
</template>

<style scoped>
.planner-form { display: grid; width: min(100%, 28rem); gap: 14px; }
</style>
