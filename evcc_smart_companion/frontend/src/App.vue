<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Activity, ArrowRight, Bell, CarFront, Check, ChevronRight, CircleAlert, Clock3, Database, FlaskConical, Gauge, History as HistoryIcon, LayoutDashboard, Menu, Moon, Network, PlugZap, Settings as SettingsIcon, Sun, Users, Workflow, X, Zap } from 'lucide-vue-next'
import { api, ApiError, newVehicle, numberOrDash, parseList } from './api'
import type { Connection, Dashboard, DetectedEVCC, Directory, DirectoryUser, History, Language, NotificationTestStatus, Point, Settings, Snapshot, User } from './api'
import { translate } from './i18n'
import RoutingFields from './RoutingFields.vue'
import NotificationPlanner from './NotificationPlanner.vue'
import VehicleUsers from './VehicleUsers.vue'

const navigation = [
  { title: 'overview', pages: [{ id: 'dashboard', icon: LayoutDashboard }, { id: 'connections', icon: Network }, { id: 'vehicles', icon: CarFront }, { id: 'loadpoints', icon: PlugZap }] },
  { title: 'automation', pages: [{ id: 'users', icon: Users }, { id: 'groups', icon: Users }, { id: 'notifications', icon: Bell }, { id: 'flows', icon: Workflow }, { id: 'profiles', icon: Clock3 }] },
  { title: 'system', pages: [{ id: 'sources', icon: Database }, { id: 'history', icon: HistoryIcon }, { id: 'diagnostics', icon: FlaskConical }, { id: 'settings', icon: SettingsIcon }] },
]
const pages = new Set(navigation.flatMap(section => section.pages.map(page => page.id)))
const walkthrough = [
  ['setupHa', 'connections'], ['setupEvcc', 'connections'], ['setupImport', 'vehicles'],
  ['setupTargets', 'users'], ['setupUsers', 'groups'], ['setupCapacity', 'vehicles'],
  ['setupPreferences', 'profiles'], ['setupTest', 'notifications'], ['setupActivate', 'flows'],
]
const lang = ref<Language>(localStorage.getItem('evccsc-lang') === 'en' ? 'en' : 'nl')
const t = (key: string) => translate(lang.value, key)
const theme = ref(localStorage.getItem('evccsc-theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'))
watch(theme, (value) => {
  document.documentElement.dataset.theme = value
  localStorage.setItem('evccsc-theme', value)
}, { immediate: true })
watch(lang, (value) => {
  document.documentElement.lang = value
  localStorage.setItem('evccsc-lang', value)
}, { immediate: true })

const settings = ref<Settings>()
const dashboard = ref<Dashboard>()
const directory = ref<Directory>()
const loadingDirectory = ref(false)
const directoryError = ref('')
const unlinkedTargets = computed(() => {
  const found = directory.value
  if (!found) return []
  const linked = new Set(found.users.flatMap(user => user.targets))
  return found.targets.filter(target => !linked.has(target))
})
const history = ref<History[]>([])
const traces = ref<Array<{ system: string; method: string; operation: string; status: number | null }>>([])
type Entity = { entity_id: string; state: string; attributes: Record<string, unknown>; last_updated: string }
const entities = ref<Entity[]>([])
const entitiesUnavailable = ref(false)
const sourceSearch = ref('')
const csrf = ref('')
const accessError = ref('')
const staleError = ref('')
const error = ref('')
const notice = ref('')
const busy = ref(false)
const page = ref('dashboard')
const plannerReference = ref('')
let lastPlanFromUrl = ''
const wizard = ref(-1)
const menu = ref(false)
const newVehicleId = ref('')
const newUserName = ref('')
const newGroupName = ref('')
const testTarget = ref('')
const testFlowVehicle = ref('')
const notificationTestKey = 'evccsc-notification-test'
const notificationTest = ref<{ id: string; result: NotificationTestStatus | { status: 'unavailable' } }>()
const notificationTestError = ref('')
const previousTestId = sessionStorage.getItem(notificationTestKey)
if (previousTestId) notificationTest.value = { id: previousTestId, result: { status: 'waiting' } }
const notificationTestStatus = computed(() => {
  const result = notificationTest.value?.result
  if (!result) return ''
  return t(result.status === 'answered' ? `notification_test_answered_${result.choice}` : `notification_test_${result.status}`)
})
const discovery = ref<DetectedEVCC[]>()
const discovering = ref(false)
const discoveryError = ref('')
const evccProbe = ref('')
const haProbe = ref('')
const inputs = ref({ vehicle_id: '', loadpoint_id: '', amount: '30', deadline: '' })
type Calculation = {
  goal: number; stored?: number | null; deadline: string; kind: string; feasibility: boolean | null;
  capacity_kwh?: number | null; loss_percent?: number | null;
}
const calculation = ref<Calculation>()
const simulation = ref<unknown>()
let poll: number | undefined
const points = computed(() => Object.values(dashboard.value?.snapshot?.loadpoints ?? {}))
const visiblePoints = computed(() => points.value.filter(point => !settings.value?.loadpoints[point.id]?.hidden))
const available = computed(() => dashboard.value?.snapshot?.vehicles ?? {})
const plans = computed(() => visiblePoints.value.filter(point => {
  const vehicle = point.vehicle_id ? available.value[point.vehicle_id] : null
  return Boolean(point.effective_plan_time || point.plan_time || vehicle?.plan_time)
}))
const liveTargets = computed(() => [...new Set([...(directory.value?.targets ?? []),
  ...Object.values(settings.value?.users ?? {}).flatMap(user => user.targets),
  ...Object.values(settings.value?.groups ?? {}).flatMap(group => group.targets)])].sort())
const filteredSources = computed(() => Object.entries(dashboard.value?.snapshot ?? {})
  .filter(([key, value]) => JSON.stringify([key, value]).toLowerCase().includes(sourceSearch.value.toLowerCase())))
const filteredEntities = computed(() => entities.value.filter(entity =>
  [entity.entity_id, entity.state, entity.attributes?.friendly_name].join(' ')
    .toLowerCase().includes(sourceSearch.value.toLowerCase())).slice(0, 100))

function message(reason: unknown) {
  if (!(reason instanceof Error)) return t('request_failed')
  const description = t(reason.message)
  return reason instanceof ApiError && reason.fields.length ? description + ' (' + reason.fields.join(', ') + ')' : description
}

const read = <T>(path: string) => api<T>(path)
const write = <T>(path: string, value?: unknown, method = 'POST') => api<T>(path, csrf.value, method, value)

async function refreshDashboard() {
  try {
    dashboard.value = await read<Dashboard>('dashboard')
    staleError.value = ''
  } catch (reason) { staleError.value = message(reason) }
}

async function start() {
  accessError.value = ''
  try {
    csrf.value = (await read<{ csrf: string }>('bootstrap')).csrf
    settings.value = await read<Settings>('settings')
    lang.value = settings.value.language
    await refreshDashboard()
    await refreshPage()
  } catch (reason) {
    settings.value = undefined
    accessError.value = message(reason)
  }
}

async function refreshPage() {
  if (!csrf.value) return
  try {
    if (page.value === 'history') history.value = await read<History[]>('history')
    if (page.value === 'diagnostics') traces.value = await read<typeof traces.value>('diagnostics')
    if (page.value === 'notifications') await refreshNotificationTest()
    if (page.value === 'sources') {
      entitiesUnavailable.value = false
      try { entities.value = await read<Entity[]>('entities') }
      catch { entitiesUnavailable.value = true }
    }
  } catch (reason) { error.value = message(reason) }
}

function fromHash() {
  const candidate = location.hash.slice(1)
  plannerReference.value = candidate.match(/^plan\/((?:test-)?[A-Za-z0-9_-]{32})$/)?.[1] ?? ''
  page.value = plannerReference.value ? 'notificationPlan' : pages.has(candidate) ? candidate : 'dashboard'
  void refreshPage()
}

function openPlanFromUrl() {
  let reference = new URLSearchParams(location.search).get('evccsc_plan')
  if (!reference && window.parent !== window) {
    try { reference = new URLSearchParams(window.parent.location.search).get('evccsc_plan') }
    catch { /* The add-on can be shown outside its Home Assistant origin. */ }
  }
  if (!reference || !/^(?:test-)?[A-Za-z0-9_-]{32}$/.test(reference)) {
    lastPlanFromUrl = ''
    return
  }
  if (reference !== lastPlanFromUrl) {
    lastPlanFromUrl = reference
    location.hash = 'plan/' + reference
    fromHash()
  }
}

onMounted(() => {
  openPlanFromUrl()
  fromHash()
  addEventListener('hashchange', fromHash)
  void start()
  poll = window.setInterval(() => {
    openPlanFromUrl()
    if (!settings.value) return
    void refreshDashboard()
    if (page.value === 'notifications') void refreshNotificationTest()
  }, 5000)
})
onUnmounted(() => {
  removeEventListener('hashchange', fromHash)
  window.clearInterval(poll)
})

function navigate(target: string) {
  page.value = target
  location.hash = target
  menu.value = false
  error.value = ''
  notice.value = ''
  window.scrollTo({ top: 0 })
}
function launchSetup() { wizard.value = 0; navigate(walkthrough[0][1]) }
async function run(operation: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  notice.value = ''
  error.value = ''
  try { await operation() }
  catch (reason) { error.value = message(reason) }
  finally { busy.value = false }
}
async function storeSettings(connection?: Connection, users?: Settings['users']) {
  if (!settings.value) return
  const updated = { ...settings.value, connection: connection ?? settings.value.connection, users: users ?? settings.value.users }
  await write('settings', updated, 'PUT')
  if (connection) settings.value.connection = connection
  if (users) settings.value.users = users
  settings.value.connection.secret = ''
  lang.value = settings.value.language
  notice.value = t('saved')
  await refreshDashboard()
}
function save() { void run(storeSettings) }
async function changeStep(delta: number) {
  await run(async () => {
    if (delta > 0) await storeSettings()
    const next = wizard.value + delta
    if (next >= walkthrough.length) {
      wizard.value = -1
      navigate('dashboard')
      notice.value = t('saved')
    } else {
      wizard.value = Math.max(0, next)
      navigate(walkthrough[wizard.value][1])
    }
  })
}
function testEvcc() {
  void run(async () => {
    if (!settings.value) return
    const result = await write<{ snapshot: Snapshot }>('test/evcc', { connection: settings.value.connection })
    evccProbe.value = [result.snapshot.version ?? 'EVCC', t(result.snapshot.writable ? 'online' : 'read_only')].join(' · ')
  })
}
function testHa() {
  void run(async () => {
    const info = await write<{ version: string; timezone: string }>('test/ha')
    haProbe.value = [info.version, info.timezone].filter(Boolean).join(' · ')
    await refreshDashboard()
  })
}
async function discover() {
  if (discovering.value) return
  discovering.value = true
  discoveryError.value = ''
  try { discovery.value = await write<DetectedEVCC[]>('discover') }
  catch (reason) { discoveryError.value = message(reason) }
  finally { discovering.value = false }
}
watch([page, () => Boolean(settings.value)], ([currentPage, loaded]) => {
  if (currentPage === 'connections' && loaded && !discovery.value && !discoveryError.value) void discover()
})
function connectDetected(item: DetectedEVCC) {
  void run(async () => {
    if (!settings.value || !item.url || item.status !== 'available') return
    const connection: Connection = { ...settings.value.connection, url: item.url, auth: 'none', secret: '' }
    const result = await write<{ snapshot: Snapshot }>('test/evcc', { connection })
    await storeSettings(connection)
    evccProbe.value = [result.snapshot.version ?? 'EVCC', t(result.snapshot.writable ? 'online' : 'read_only')].join(' · ')
    notice.value = t('autoConnected')
  })
}
function useDetectedAddress(item: DetectedEVCC) {
  if (!settings.value || !item.url) return
  const connection = settings.value.connection
  if (connection.url !== item.url) connection.secret = ''
  connection.url = item.url
  if (connection.auth === 'none') connection.auth = 'password'
}
function importProfiles() {
  void run(async () => {
    if (!settings.value) return
    const result = await write<{ snapshot: Snapshot }>('test/evcc', { connection: settings.value.connection })
    for (const [id, vehicle] of Object.entries(result.snapshot.vehicles)) {
      settings.value.vehicles[id] ??= newVehicle(vehicle.name)
    }
    addLoadpointProfiles(Object.values(result.snapshot.loadpoints))
    await storeSettings()
    notice.value = t('imported')
  })
}
function addLoadpointProfiles(observed: Point[]) {
  const config = settings.value
  if (!config) return
  for (const point of observed) {
    config.loadpoints[point.id] ??= { name: point.name, hidden: false, enabled: true, users: [], groups: [] }
  }
}
watch([page, points, () => Boolean(settings.value)], ([currentPage, observed]) => {
  if (currentPage === 'loadpoints') addLoadpointProfiles(observed)
})
async function fetchDirectory() {
  if (loadingDirectory.value) return
  loadingDirectory.value = true
  directoryError.value = ''
  try {
    directory.value = await read<Directory>('directory')
    if (page.value === 'notifications' && !directory.value.targets_available) notice.value = t('directoryPartial')
  } catch (reason) { directoryError.value = message(reason) }
  finally { loadingDirectory.value = false }
}
watch([page, () => Boolean(settings.value)], ([currentPage, loaded]) => {
  if (currentPage === 'users' && loaded && !directory.value) void fetchDirectory()
})
function createVehicle() {
  const id = newVehicleId.value.trim()
  if (!settings.value) return
  if (!/^[a-zA-Z0-9_.:-]{1,100}$/.test(id)) { error.value = t('invalid_id'); return }
  settings.value.vehicles[id] ??= newVehicle(available.value[id]?.name ?? id)
  newVehicleId.value = ''
}
const createId = () => Array.from(crypto.getRandomValues(new Uint32Array(2)), part => part.toString(36)).join('-')
function newUser(name: string): User {
  return { name, ha_user_id: null, language: lang.value, enabled: true,
    targets: [], quiet_from: null, quiet_until: null, actions: ['solar', 'direct', 'plan', 'cancel'] }
}
function createUser() {
  if (!settings.value || !newUserName.value.trim()) return
  settings.value.users[createId()] = newUser(newUserName.value.trim())
  newUserName.value = ''
}
function linkedProfile(account: DirectoryUser) {
  return Object.values(settings.value?.users ?? {}).find(user => user.ha_user_id === account.id)
}
function canAddLinkedPhones(account: DirectoryUser) {
  const profile = linkedProfile(account)
  return !!profile && account.targets.some(target => !profile.targets.includes(target))
}
function addDirectoryAccount(account: DirectoryUser) {
  void run(async () => {
    const config = settings.value
    if (!config) return
    const entry = Object.entries(config.users).find(([, user]) => user.ha_user_id === account.id)
    const id = entry?.[0] ?? createId()
    const profile = entry?.[1] ?? { ...newUser(account.name.slice(0, 100)), ha_user_id: account.id }
    const targets = [...new Set([...profile.targets, ...account.targets])]
    await storeSettings(undefined, { ...config.users, [id]: { ...profile, targets } })
  })
}
function createGroup() {
  if (!settings.value || !newGroupName.value.trim()) return
  settings.value.groups[createId()] = { name: newGroupName.value.trim(), users: [], targets: [] }
  newGroupName.value = ''
}
function addPhone(targets: string[], event: Event) {
  const select = event.target as HTMLSelectElement
  if (select.value && !targets.includes(select.value)) targets.push(select.value)
  select.value = ''
}
function changeTargets(owner: { targets: string[] }, event: Event) {
  owner.targets = parseList((event.target as HTMLTextAreaElement).value)
}
async function refreshNotificationTest() {
  const active = notificationTest.value
  if (!active || active.result.status !== 'waiting') return
  try {
    const result = await read<NotificationTestStatus>(`test/notification/${encodeURIComponent(active.id)}`)
    if (notificationTest.value !== active) return
    active.result = result
    notificationTestError.value = ''
  } catch (reason) {
    if (notificationTest.value !== active) return
    if (reason instanceof ApiError && reason.message === 'notification_test_not_found') {
      active.result = { status: 'unavailable' }
      notificationTestError.value = ''
      sessionStorage.removeItem(notificationTestKey)
    } else {
      notificationTestError.value = message(reason)
    }
  }
}
function testNotify(event: SubmitEvent) {
  const test = event.submitter?.getAttribute('value')
  void run(async () => {
    const target = testTarget.value.trim()
    if (test === 'charging-flow') {
      const { sent } = await write<{ sent: boolean }>('test/charging-flow', { target, vehicle_id: testFlowVehicle.value || null })
      notice.value = t(sent ? 'testFlowSent' : 'testFlowQueued')
      return
    }
    const result = await write<{ test_id?: string }>('test/notification', { target, interactive: test === 'interactive' })
    if (result.test_id) {
      notificationTest.value = { id: result.test_id, result: { status: 'waiting' } }
      notificationTestError.value = ''
      sessionStorage.setItem(notificationTestKey, result.test_id)
    } else {
      notice.value = t('sent')
    }
  })
}
function calculate() {
  void run(async () => {
    calculation.value = await write<Calculation>('preview', {
      ...inputs.value, vehicle_id: inputs.value.vehicle_id || null,
      loadpoint_id: Number(inputs.value.loadpoint_id) || null,
    })
  })
}
function simulate() {
  void run(async () => {
    simulation.value = await write('simulate', {
      vehicle_id: inputs.value.vehicle_id || null, loadpoint_id: Number(inputs.value.loadpoint_id) || 1,
    })
  })
}
function time(value: string | number | null | undefined) {
  if (value == null) return '—'
  const date = typeof value === 'number' ? new Date(value * 1000) : new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat(lang.value, { dateStyle: 'short', timeStyle: 'short',
    timeZone: dashboard.value?.timezone ?? settings.value?.timezone })
    .format(date)
}
const n = (value: number | null | undefined, digits = 2) => numberOrDash(value, lang.value, digits)
const status = (value?: string) => t(value && ['online', 'read_only', 'waiting', 'unconfigured'].includes(value) ? value : 'offline')
</script>
<template>
  <div class="shell">
    <aside class="sidebar" :class="{ 'menu-open': menu }">
      <a class="brand" href="#dashboard" @click="navigate('dashboard')">
        <span class="brand-icon"><Zap :size="23" fill="currentColor" /></span>
        <span><strong>EVCC Smart</strong><small>Companion</small></span>
      </a>
      <nav :aria-label="t('menu')">
        <div v-for="section in navigation" :key="section.title" class="nav-group">
          <span class="nav-label">{{ t(section.title) }}</span>
          <a v-for="link in section.pages" :key="link.id" :href="'#' + link.id"
            :aria-current="page === link.id ? 'page' : undefined" @click.prevent="navigate(link.id)">
            <component :is="link.icon" :size="17" />{{ t(link.id) }}
          </a>
        </div>
      </nav>
      <button class="sidebar-theme" @click="theme = theme === 'dark' ? 'light' : 'dark'">
        <Sun v-if="theme === 'dark'" :size="17" /><Moon v-else :size="17" />{{ t(theme === 'dark' ? 'light' : 'dark') }}
      </button>
    </aside>
    <button v-if="menu" class="overlay" :aria-label="t('menu')" @click="menu = false"></button>
    <main>
      <header class="topbar">
        <button class="icon-button mobile-menu" :aria-label="t('menu')" :aria-expanded="menu" @click="menu = !menu"><Menu :size="21" /></button>
        <span class="top-location">EVCC Smart Companion <ChevronRight :size="14" /> <b>{{ t(page) }}</b></span>
        <div v-if="settings" class="top-status">
          <span class="status-pill" :class="settings.enabled ? 'ok' : 'neutral'"><i></i>{{ t(settings.enabled ? 'enabled' : 'disabled') }}</span>
          <span v-if="settings.dry_run" class="status-pill caution"><FlaskConical :size="14" />{{ t('dryRun') }}</span>
        </div>
      </header>

      <div class="content">
        <section v-if="accessError" class="panel empty" role="alert">
          <CircleAlert :size="30" /><h1>{{ t('denied') }}</h1><p>{{ accessError }}</p>
          <button @click="start">{{ t('retry') }}</button>
        </section>
        <section v-else-if="!settings" class="panel empty" aria-busy="true" role="status">
          <Activity :size="30" /><p>{{ t('waiting') }}</p>
        </section>
        <template v-else>
          <header class="pagehead">
            <div><h1>{{ t(page) }}</h1><p v-if="page === 'dashboard'">{{ t('pageDescription') }}</p></div>
            <button v-if="page === 'dashboard'" class="secondary" @click="launchSetup"><SettingsIcon :size="16" />{{ t('setupTitle') }}</button>
            <button v-else-if="['connections', 'vehicles', 'loadpoints', 'users', 'groups', 'profiles', 'notifications', 'flows', 'settings'].includes(page)"
              class="primary" :disabled="busy" @click="save"><Check :size="16" />{{ t('save') }}</button>
          </header>

          <section v-if="wizard >= 0" class="wizard panel" aria-live="polite">
            <div><small>{{ t('setupTitle') }} · {{ wizard + 1 }}/{{ walkthrough.length }}</small><h2>{{ t(walkthrough[wizard][0]) }}</h2></div>
            <div class="toolbar">
              <button v-if="wizard > 0" :disabled="busy" @click="changeStep(-1)">{{ t('back') }}</button>
              <button class="primary" :disabled="busy" @click="changeStep(1)">{{ t(wizard === walkthrough.length - 1 ? 'finish' : 'next') }}<ArrowRight :size="15" /></button>
              <button class="icon-button" :aria-label="t('exitSetup')" @click="wizard = -1"><X :size="18" /></button>
            </div>
          </section>
          <div v-if="error || staleError" class="feedback error" role="alert"><CircleAlert :size="18" />{{ error || staleError }}</div>
          <div v-if="notice" class="feedback success" role="status"><Check :size="18" />{{ notice }}</div>
          <div v-if="busy" class="sr-only" role="status">{{ t('busy') }}</div>

          <NotificationPlanner v-if="page === 'notificationPlan'" :key="plannerReference" :reference="plannerReference"
            :csrf="csrf" :lang="lang" :t="t" />
          <template v-else-if="page === 'dashboard'">
            <section v-if="!settings.connection.url" class="setup-callout">
              <div class="setup-icon"><PlugZap :size="28" /></div>
              <div><h2>{{ t('setupTitle') }}</h2><p>{{ t('setupDescription') }}</p></div>
              <button class="primary" @click="launchSetup">{{ t('setup') }}<ArrowRight :size="16" /></button>
            </section>
            <div class="status-grid">
              <section class="panel status-card">
                <span class="tile-icon ev"><Zap :size="21" /></span>
                <div><h2>EVCC</h2><p>{{ dashboard?.snapshot?.version ? 'v' + dashboard.snapshot.version : t('connections') }} · {{ t(dashboard?.evcc_websocket ? 'realtime' : 'polling') }}</p></div>
                <span class="status-pill" :class="dashboard?.evcc === 'online' ? 'ok' : 'neutral'"><i></i>{{ status(dashboard?.evcc) }}</span>
              </section>
              <section class="panel status-card">
                <span class="tile-icon ha"><Network :size="20" /></span>
                <div><h2>Home Assistant</h2><p>{{ t(dashboard?.ha_websocket ? 'realtime' : 'eventOffline') }}</p></div>
                <span class="status-pill" :class="dashboard?.ha === 'online' ? 'ok' : 'neutral'"><i></i>{{ status(dashboard?.ha) }}</span>
              </section>
            </div>
            <div class="metrics">
              <section class="panel metric"><CarFront :size="20" /><strong>{{ visiblePoints.filter(point => point.connected).length }}</strong><span>{{ t('connectedCars') }}</span></section>
              <section class="panel metric"><Clock3 :size="20" /><strong>{{ plans.length }}</strong><span>{{ t('activePlans') }}</span></section>
              <section class="panel metric"><Bell :size="20" /><strong>{{ dashboard?.notifications.length ?? 0 }}</strong><span>{{ t('pending') }}</span></section>
            </div>
            <div class="dashboard-grid">
              <section class="panel">
                <div class="panel-head"><h2><PlugZap :size="19" />{{ t('loadpoints') }}</h2><a href="#loadpoints" @click.prevent="navigate('loadpoints')">{{ t('loadpoints') }}<ChevronRight :size="15" /></a></div>
                <p v-if="!visiblePoints.length" class="empty-note">{{ points.length ? t('noVisiblePoints') : settings.connection.url ? t('noSnapshot') : t('noPoints') }}</p>
                <div v-for="point in visiblePoints" :key="point.id" class="point-row">
                  <div class="point-icon"><CarFront :size="23" /></div>
                  <div class="point-name">
                    <strong>{{ settings.loadpoints[point.id]?.name ?? point.name }}</strong>
                    <span>{{ point.connected ? (point.vehicle_id && settings.vehicles[point.vehicle_id]?.name)
                      || point.vehicle_name || t('unknownVehicle') : t('noVehicle') }}</span>
                  </div>
                  <div class="point-energy"><strong>{{ point.power_w == null ? '—' : n(point.power_w / 1000, 1) + ' kW' }}</strong><span>{{ point.soc == null ? t('socUnknown') : n(point.soc) + ' % SoC' }}</span></div>
                  <span class="status-pill" :class="point.connected ? 'ok' : 'neutral'"><i></i>{{ t(point.charging ? 'charging' : point.connected ? 'connected' : point.connected == null ? 'unknown' : 'idle') }}</span>
                  <div v-if="plans.includes(point)" class="point-plan"><Clock3 :size="14" />
                    {{ point.plan_energy ? n(point.plan_energy) + ' kWh · ' : '' }}{{ time(point.effective_plan_time || point.plan_time || (point.vehicle_id ? available[point.vehicle_id]?.plan_time : null)) }}
                  </div>
                </div>
                <div class="energy-strip" v-if="dashboard?.snapshot">
                  <div><Sun :size="17" /><span>{{ t('solarPower') }}</span><strong>{{ n(dashboard.snapshot.pv_power_w, 0) }} W</strong></div>
                  <div><Activity :size="17" /><span>{{ t('gridPower') }}</span><strong>{{ n(dashboard.snapshot.grid_power_w, 0) }} W</strong></div>
                  <div><Gauge :size="17" /><span>{{ t('housePower') }}</span><strong>{{ n(dashboard.snapshot.house_power_w, 0) }} W</strong></div>
                </div>
              </section>
              <section class="panel">
                <div class="panel-head"><h2><Activity :size="19" />{{ t('activity') }}</h2><a href="#history" @click.prevent="navigate('history')">{{ t('history') }}<ChevronRight :size="15" /></a></div>
                <p v-if="!dashboard?.history.length" class="empty-note">{{ t('noActivity') }}</p>
                <ul v-else class="activity">
                  <li v-for="row in dashboard.history.slice(0, 6)" :key="row.id"><i></i><div><strong>{{ t(row.event) }}</strong><small>{{ time(row.time) }}</small></div></li>
                </ul>
              </section>
            </div>
          </template>
          <div v-else-if="page === 'connections'" class="two-col">
            <section class="panel form-panel">
              <h2><Network :size="20" /> Home Assistant</h2>
              <p>{{ status(dashboard?.ha) }} · {{ t(dashboard?.ha_websocket ? 'realtime' : 'eventOffline') }}</p>
              <button :disabled="busy" @click="testHa">{{ t('checkHa') }}</button>
              <p v-if="haProbe" role="status">{{ haProbe }}</p>
            </section>
            <form class="panel form-panel" @submit.prevent="testEvcc">
              <h2><Zap :size="20" />EVCC</h2>
              <div class="toolbar">
                <button type="button" :disabled="discovering" @click="discover">{{ t('discover') }}</button>
                <small v-if="discovering" role="status">{{ t('discovering') }}</small>
              </div>
              <p v-if="discoveryError" role="alert">{{ discoveryError }}</p>
              <p v-else-if="!discovering && discovery?.length === 0" role="status">{{ t('discoveryEmpty') }}</p>
              <ul v-if="discovery?.length" class="discovery">
                <li v-for="item in discovery" :key="item.slug">
                  <div>
                    <strong>{{ item.name }}<span v-if="item.version"> · {{ item.version }}</span></strong>
                    <p>{{ t('addon_' + item.status) }}<span v-if="item.writable === false"> · {{ t('read_only') }}</span></p>
                  </div>
                  <button v-if="item.status === 'available'" class="primary" type="button" :disabled="busy" @click="connectDetected(item)">{{ t('autoConnect') }}</button>
                  <button v-else-if="item.status === 'auth_required'" type="button" :disabled="busy" @click="useDetectedAddress(item)">{{ t('useAddress') }}</button>
                </li>
              </ul>
              <h3>{{ t('manualConnection') }}</h3>
              <label>{{ t('connection_url') }}<input v-model="settings.connection.url" type="url" required placeholder="http://evcc.local:7070"></label>
              <label>{{ t('browser_url') }}<input v-model="settings.connection.browser_url" type="url"></label>
              <label>{{ t('authentication') }}<select v-model="settings.connection.auth"><option v-for="kind in ['none', 'api_key', 'password']" :key="kind" :value="kind">{{ t('auth_' + kind) }}</option></select></label>
              <label v-if="settings.connection.auth !== 'none'">{{ t('auth_' + settings.connection.auth) }}
                <input v-model="settings.connection.secret" type="password" autocomplete="new-password"><small>{{ t('secretKeep') }}</small>
              </label>
              <button :disabled="busy" type="submit">{{ t('test') }}</button>
              <p v-if="evccProbe" role="status">{{ evccProbe }}</p>
            </form>
          </div>

          <template v-else-if="page === 'vehicles'">
            <div class="toolbar action-bar">
              <button :disabled="busy" @click="importProfiles">{{ t('import') }}</button>
              <form class="toolbar" @submit.prevent="createVehicle">
                <input v-model="newVehicleId" :aria-label="t('id')" required placeholder="EVCC ID"><button>{{ t('addVehicle') }}</button>
              </form>
            </div>
            <p v-if="!Object.keys(settings.vehicles).length" class="panel empty-note">{{ t('noProfiles') }}</p>
            <section v-for="(vehicle, id) in settings.vehicles" :key="id" class="panel form-panel">
              <div class="section-title"><h2>{{ vehicle.icon }} {{ vehicle.name }}</h2><small>{{ id }}</small></div>
              <div class="field-grid">
                <label>{{ t('name') }}<input v-model="vehicle.name" maxlength="100"></label>
                <label>{{ t('icon') }}<input v-model="vehicle.icon" maxlength="12"></label>
                <label>{{ t('capacity') }}<input :value="vehicle.capacity_kwh ?? ''" type="number" step="0.01" min="0.01" max="500" @input="vehicle.capacity_kwh = Number(($event.target as HTMLInputElement).value) || null">
                  <small v-if="available[id]?.capacity_kwh">EVCC · {{ n(available[id].capacity_kwh) }} kWh</small></label>
                <label>{{ t('preferredMode') }}
                  <select v-model="vehicle.preferred_mode">
                    <option value="solar">{{ t('solar') }}</option><option value="smart">{{ t('plan') }}</option><option value="direct">{{ t('direct') }}</option>
                  </select>
                </label>
                <label>{{ t('loss') }}<input v-model.number="vehicle.loss_percent" type="number" step="0.1" min="0" max="50"></label>
                <label>{{ t('preset1') }}<input v-model.number="vehicle.percentages[0]" type="number" step="0.1" min="0.1" max="100"></label>
                <label>{{ t('preset2') }}<input v-model.number="vehicle.percentages[1]" type="number" step="0.1" min="0.1" max="100"></label>
                <label>{{ t('preset3') }}
                  <input :value="vehicle.third_percentage ?? ''" type="number" step="0.1" min="0.1" max="100"
                    @input="vehicle.third_percentage = Number(($event.target as HTMLInputElement).value) || null">
                  <small>{{ t('preset3Help') }}</small>
                </label>
              </div>
              <div class="check-list">
                <label><input v-model="vehicle.use_evcc_capacity" type="checkbox">{{ t('useEvcc') }}</label>
                <label><input v-model="vehicle.energy_plans" type="checkbox">{{ t('energyPlans') }}</label>
                <label><input v-model="vehicle.soc_plans" type="checkbox">{{ t('socPlans') }}</label>
              </div>
              <RoutingFields :routing="vehicle" :users="settings.users" :groups="settings.groups" :t="t">
                <template #users><VehicleUsers v-model="vehicle.users" :users="settings.users" :t="t" /></template>
              </RoutingFields>
              <button class="remove" @click="delete settings.vehicles[id]">{{ t('remove') }}</button>
            </section>
          </template>

          <template v-else-if="page === 'loadpoints'">
            <div class="toolbar action-bar"><button :disabled="busy" @click="importProfiles">{{ t('import') }}</button></div>
            <p v-if="!Object.keys(settings.loadpoints).length" class="panel empty-note">{{ t('noPoints') }}</p>
            <section v-for="(point, id) in settings.loadpoints" :key="id" class="panel form-panel">
              <div class="section-title"><h2>{{ point.name }}</h2><small>#{{ id }}</small></div>
              <label>{{ t('name') }}<input v-model="point.name" maxlength="100"></label>
              <label class="check"><input v-model="point.hidden" type="checkbox">{{ t('hidePoint') }}</label>
              <label class="check"><input v-model="point.enabled" type="checkbox">{{ t('automatePoint') }}</label>
              <RoutingFields :routing="point" :users="settings.users" :groups="settings.groups" :t="t" />
            </section>
          </template>

          <template v-else-if="page === 'users'">
            <div class="toolbar action-bar"><button :disabled="loadingDirectory" @click="fetchDirectory">{{ t('loadDirectory') }}</button>
              <form class="toolbar" @submit.prevent="createUser"><input v-model="newUserName" :aria-label="t('name')" required maxlength="100"><button>{{ t('addUser') }}</button></form>
            </div>
            <p v-if="loadingDirectory" role="status">{{ t('loadingDirectory') }}</p>
            <p v-if="directoryError" role="alert">{{ directoryError }}</p>
            <section v-if="directory" class="panel form-panel" aria-labelledby="ha-directory-heading">
              <h2 id="ha-directory-heading">{{ t('haDirectory') }}</h2>
              <p v-if="!directory.users_available || !directory.targets_available || !directory.links_available">
                {{ t('directoryPartial') }}
              </p>
              <p v-if="directory.users_available && !directory.users.length">{{ t('noHaUsers') }}</p>
              <ul v-if="directory.users.length" class="discovery">
                <li v-for="account in directory.users" :key="account.id">
                  <div>
                    <strong>{{ account.name }}</strong>
                    <p v-for="target in account.targets" :key="target"><code>{{ target }}</code></p>
                    <p v-if="directory.links_available && !account.targets.length">{{ t('noLinkedPhone') }}</p>
                  </div>
                  <button v-if="!linkedProfile(account)" :disabled="busy" @click="addDirectoryAccount(account)">{{ t('addUser') }}</button>
                  <button v-else-if="canAddLinkedPhones(account)" :disabled="busy" @click="addDirectoryAccount(account)">{{ t('addLinkedPhones') }}</button>
                  <span v-else>{{ t('profileAdded') }}</span>
                </li>
              </ul>
              <template v-if="unlinkedTargets.length">
                <h3>{{ t('unlinkedPhones') }}</h3>
                <ul><li v-for="target in unlinkedTargets" :key="target"><code>{{ target }}</code></li></ul>
              </template>
            </section>
            <p v-if="!Object.keys(settings.users).length" class="panel empty-note">{{ t('noProfiles') }}</p>
            <section v-for="(user, id) in settings.users" :key="id" class="panel form-panel">
              <h2>{{ user.name }}</h2>
              <div class="field-grid">
                <label>{{ t('name') }}<input v-model="user.name" maxlength="100"></label>
                <label>{{ t('linkedAccount') }}<input :value="user.ha_user_id ?? ''" list="ha-users" @input="user.ha_user_id = ($event.target as HTMLInputElement).value || null"></label>
                <label>{{ t('language') }}<select v-model="user.language"><option value="nl">Nederlands</option><option value="en">English</option></select></label>
                <label>{{ t('quietFrom') }}<input type="time" :value="user.quiet_from ?? ''" @input="user.quiet_from = ($event.target as HTMLInputElement).value || null"></label>
                <label>{{ t('quietUntil') }}<input type="time" :value="user.quiet_until ?? ''" @input="user.quiet_until = ($event.target as HTMLInputElement).value || null"></label>
                <label>{{ t('addTarget') }}<select @change="addPhone(user.targets, $event)"><option value="">{{ t('choose') }}</option><option v-for="target in liveTargets" :key="target">{{ target }}</option></select></label>
              </div>
              <label>{{ t('phoneTargets') }}<textarea :value="user.targets.join('\n')" @change="changeTargets(user, $event)" rows="2"></textarea><small>{{ t('targetHint') }}</small></label>
              <label class="check"><input v-model="user.enabled" type="checkbox">{{ t('notificationsOn') }}</label>
              <fieldset><legend>{{ t('allowActions') }}</legend><div class="check-list"><label v-for="action in ['solar', 'direct', 'plan', 'cancel']" :key="action"><input v-model="user.actions" type="checkbox" :value="action">{{ t(action) }}</label></div></fieldset>
              <button class="remove" @click="delete settings.users[id]">{{ t('remove') }}</button>
            </section>
            <datalist id="ha-users"><option v-for="account in directory?.users ?? []" :key="account.id" :value="account.id">{{ account.name }}</option></datalist>
          </template>

          <template v-else-if="page === 'groups'">
            <form class="toolbar action-bar" @submit.prevent="createGroup"><input v-model="newGroupName" :aria-label="t('name')" required maxlength="100"><button>{{ t('addGroup') }}</button></form>
            <p v-if="!Object.keys(settings.groups).length" class="panel empty-note">{{ t('noProfiles') }}</p>
            <section v-for="(group, id) in settings.groups" :key="id" class="panel form-panel">
              <h2>{{ group.name }}</h2>
              <label>{{ t('name') }}<input v-model="group.name" maxlength="100"></label>
              <label>{{ t('users') }}<select v-model="group.users" multiple><option v-for="(user, key) in settings.users" :key="key" :value="key">{{ user.name }}</option></select></label>
              <label>{{ t('phoneTargets') }}<textarea :value="group.targets.join('\n')" @change="changeTargets(group, $event)" rows="2"></textarea><small>{{ t('targetHint') }}</small></label>
              <button class="remove" @click="delete settings.groups[id]">{{ t('remove') }}</button>
            </section>
          </template>
          <div v-else-if="page === 'notifications'" class="two-col">
            <section class="panel form-panel">
              <h2>{{ t('defaultRouting') }}</h2><p>{{ t('defaultRoutingHelp') }}</p>
              <RoutingFields :routing="settings.default_routing" :users="settings.users" :groups="settings.groups" :t="t" />
              <label>{{ t('promptTimeout') }}<input v-model.number="settings.prompt_minutes" type="number" min="1" max="720"></label>
            </section>
            <form class="panel form-panel" @submit.prevent="testNotify">
              <h2>{{ t('testPhone') }}</h2>
              <button type="button" :disabled="loadingDirectory" @click="fetchDirectory">{{ t('loadDirectory') }}</button>
              <p v-if="directoryError" role="alert">{{ directoryError }}</p>
              <label>{{ t('phoneTargets') }}<input v-model="testTarget" list="phone-targets" required placeholder="notify.mobile_app_…"></label>
              <datalist id="phone-targets"><option v-for="target in liveTargets" :key="target">{{ target }}</option></datalist>
              <div class="toolbar">
                <button type="submit" :disabled="busy">{{ t('textTest') }}</button>
                <button type="submit" value="interactive" :disabled="busy">{{ t('interactiveTest') }}</button>
              </div>
              <p v-if="notificationTestStatus" role="status">{{ notificationTestStatus }}</p>
              <p v-if="notificationTestError" role="alert">{{ notificationTestError }}</p>
              <label>{{ t('testFlowVehicle') }}
                <select v-model="testFlowVehicle">
                  <option value="">{{ t('exampleVehicle') }}</option>
                  <option v-for="(vehicle, id) in settings.vehicles" :key="id" :value="id">{{ vehicle.name }}</option>
                </select>
                <small>{{ t('testFlowHelp') }}</small>
              </label>
              <button type="submit" value="charging-flow" :disabled="busy">{{ t('testChargingFlow') }}</button>
            </form>
          </div>

          <div v-else-if="page === 'flows'" class="two-col">
            <section class="panel form-panel">
              <h2>{{ t('flowSteps') }}</h2><p>{{ t('flowText') }}</p>
              <ol class="steps"><li v-for="step in ['mode', 'amount', 'deadline', 'confirm']" :key="step">{{ t(step) }}</li></ol>
              <label class="check"><input v-model="settings.enabled" type="checkbox">{{ t('enableFlow') }}</label>
              <label class="check"><input v-model="settings.dry_run" type="checkbox">{{ t('dryRun') }}</label><p>{{ t('dryHelp') }}</p>
            </section>
            <section class="panel form-panel">
              <h2>{{ t('activeFlows') }}</h2>
              <p v-if="!dashboard?.notifications.length">{{ t('noSteps') }}</p>
              <div v-for="step in dashboard?.notifications" :key="step.id" class="flow-step"><strong>{{ t(step.stage) }}</strong><span>{{ time(step.expires) }}</span></div>
            </section>
          </div>

          <template v-else-if="page === 'profiles'">
            <p>{{ t('deadlineHelp') }}</p>
            <p v-if="!Object.keys(settings.vehicles).length" class="panel empty-note">{{ t('noProfiles') }}</p>
            <section v-for="(profile, id) in settings.vehicles" :key="id" class="panel form-panel">
              <h2>{{ profile.name }}</h2>
              <div class="field-grid"><label>{{ t('first') }}<input v-model="profile.deadlines[0]" type="time" required></label>
                <label>{{ t('second') }}<input v-model="profile.deadlines[1]" type="time" required></label>
                <label>{{ t('third') }}
                  <input :value="profile.third_deadline ?? ''" type="time"
                    @input="profile.third_deadline = ($event.target as HTMLInputElement).value || null">
                  <small>{{ t('thirdDeadlineHelp') }}</small>
                </label>
              </div>
            </section>
          </template>

          <template v-else-if="page === 'history'">
            <section class="panel form-panel"><button @click="refreshPage">{{ t('refresh') }}</button>
              <p v-if="!history.length">{{ t('noActivity') }}</p>
              <div v-for="row in history" :key="row.id" class="history-entry">
                <details><summary><strong>{{ t(row.event) }}</strong><small>{{ time(row.time) }}</small></summary><pre>{{ JSON.stringify(row.data, null, 2) }}</pre></details>
              </div>
            </section>
          </template>

          <template v-else-if="page === 'sources'">
            <div class="toolbar action-bar"><input v-model="sourceSearch" :aria-label="t('search')" :placeholder="t('search')" type="search"><button @click="refreshPage">{{ t('refresh') }}</button></div>
            <div class="two-col">
              <section class="panel form-panel"><h2>EVCC</h2><p v-if="!filteredSources.length">{{ t('noSources') }}</p>
                <details v-for="[key, value] in filteredSources" :key="key"><summary>{{ key }}</summary><pre>{{ JSON.stringify(value, null, 2) }}</pre></details>
              </section>
              <section class="panel form-panel"><h2>Home Assistant</h2><p v-if="entitiesUnavailable" class="feedback error">{{ t('partialHa') }}</p>
                <p v-else-if="!filteredEntities.length">{{ t('noSources') }}</p>
                <details v-for="entity in filteredEntities" :key="entity.entity_id"><summary>{{ entity.attributes.friendly_name ?? entity.entity_id }} · {{ entity.state }} {{ entity.attributes.unit_of_measurement ?? '' }}</summary>
                  <small>{{ entity.entity_id }} · {{ time(entity.last_updated) }}</small><pre>{{ JSON.stringify(entity.attributes, null, 2) }}</pre></details>
              </section>
            </div>
          </template>

          <template v-else-if="page === 'diagnostics'">
            <div class="two-col">
              <form class="panel form-panel" @submit.prevent="calculate">
                <h2>{{ t('calculation') }}</h2>
                <label>{{ t('vehicles') }}<select v-model="inputs.vehicle_id"><option value="">{{ t('choose') }}</option><option v-for="(vehicle, id) in settings.vehicles" :key="id" :value="id">{{ vehicle.name }}</option></select></label>
                <label>{{ t('loadpoints') }}<select v-model="inputs.loadpoint_id"><option value="">{{ t('choose') }}</option><option v-for="point in points" :key="point.id" :value="point.id">{{ point.name }}</option></select></label>
                <label>{{ t('amount') }}<input v-model="inputs.amount" required :placeholder="t('amountHint')"></label>
                <label>{{ t('deadline') }}<input v-model="inputs.deadline" required :placeholder="t('deadlineHint')"></label>
                <button :disabled="busy">{{ t('calculate') }}</button>
                <div v-if="calculation" class="feedback success" role="status">
                  <div>
                    <strong>{{ n(calculation.goal) }} {{ calculation.kind === 'soc' ? '% SoC' : 'kWh · ' + t('metered') }}</strong>
                    <p v-if="calculation.stored != null">{{ n(calculation.stored, 3) }} kWh · {{ t('stored') }}</p>
                    <p v-if="calculation.capacity_kwh != null">{{ t('capacity') }} {{ n(calculation.capacity_kwh) }} · {{ t('loss') }} {{ n(calculation.loss_percent) }}</p>
                    <p>{{ time(calculation.deadline) }} · {{ t(calculation.feasibility === null ? 'untestedFeasibility' : calculation.feasibility ? 'feasible' : 'infeasible') }}</p>
                  </div>
                </div>
              </form>
              <section class="panel form-panel"><h2>{{ t('simulation') }}</h2><p>{{ t('simulationHelp') }}</p>
                <button :disabled="busy" @click="simulate">{{ t('simulation') }}</button><pre v-if="simulation">{{ JSON.stringify(simulation, null, 2) }}</pre>
              </section>
            </div>
            <section class="panel form-panel"><div class="section-title"><h2>{{ t('calls') }}</h2><button @click="refreshPage">{{ t('refresh') }}</button></div>
              <div v-for="(request, index) in traces" :key="index" class="trace">
                <strong>{{ request.system.toUpperCase() }}</strong><code>{{ request.method }} · {{ request.operation }}</code><span>{{ request.status ?? '—' }}</span>
              </div>
            </section>
          </template>

          <section v-else-if="page === 'settings'" class="panel form-panel">
            <h2>{{ t('settings') }}</h2>
            <div class="field-grid">
              <label>{{ t('language') }}<select v-model="settings.language" @change="lang = settings.language"><option value="nl">Nederlands</option><option value="en">English</option></select></label>
              <label>{{ t('timezone') }}<input v-model="settings.timezone"><small>{{ t('liveZone') }} · {{ dashboard?.timezone }}</small></label>
              <label>{{ t('pollRate') }}<input v-model.number="settings.poll_seconds" type="number" min="2" max="120"></label>
              <label>{{ t('identifyRate') }}<input v-model.number="settings.identify_seconds" type="number" min="0" max="120"></label>
              <label>{{ t('identifyTimeout') }}<input v-model.number="settings.identify_timeout" type="number" min="2" max="900"></label>
            </div>
            <div class="check-list">
              <label><input v-model="settings.allow_unknown" type="checkbox">{{ t('allowUnknown') }}</label>
              <label><input v-model="settings.events" type="checkbox">{{ t('emitEvents') }}</label>
              <label><input v-model="settings.dry_run" type="checkbox">{{ t('dryRun') }}</label>
            </div>
          </section>
        </template>
      </div>
    </main>
  </div>
</template>
