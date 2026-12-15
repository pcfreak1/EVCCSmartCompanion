import { expect, test } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { join } from 'node:path'

const PHONE = 'http://127.0.0.1:8123'
const capture = process.env.EVCCSC_CAPTURES
if (capture) mkdirSync(capture, { recursive: true })

test('dashboard renders two vehicles, navigates by keyboard and switches theme', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Overzicht' })).toBeVisible()
  await expect(page.getByText('Dacia Spring', { exact: true })).toBeVisible()
  await expect(page.getByText('Peugeot', { exact: true })).toBeVisible()
  await expect(page.getByText('SoC onbekend').first()).toBeVisible()
  if (capture) await page.screenshot({ path: join(capture, 'desktop.png') })
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'EVCC Smart Companion' })).toBeFocused()
  await page.getByRole('button', { name: 'Donker thema' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  if (capture) await page.screenshot({ path: join(capture, 'dark.png') })
  await page.getByRole('link', { name: 'Instellingen' }).click()
  await page.getByLabel('Taal').selectOption('en')
  await expect(page.getByRole('heading', { level: 1, name: 'Settings' })).toBeVisible()
})

test('mobile menu, long labels and setup fit 390 px', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await expect(page.getByText('Dacia Spring', { exact: true })).toBeVisible()
  if (capture) await page.screenshot({ path: join(capture, 'mobile.png') })
  expect(await page.locator('body').evaluate(body => body.scrollWidth)).toBeLessThanOrEqual(390)
  await page.getByRole('button', { name: 'Menu' }).click()
  await page.getByRole('link', { name: 'Voertuigen' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Voertuigen' })).toBeVisible()
  await page.getByLabel('Weergavenaam').first().fill('Eenvoertuigmeteenbewustlangenaamomdeweergavetetestenenomtekunnenterugzien')
  const longHeading = page.getByRole('heading', { level: 2 }).first()
  await expect(longHeading).toContainText('Eenvoertuigmeteenbewustlangenaam')
  expect(await page.locator('body').evaluate(body => body.scrollWidth)).toBeLessThanOrEqual(390)
  await page.goto('/')
  await page.getByRole('button', { name: 'Installatiehulp', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Home Assistant controleren' })).toBeVisible()
  await page.getByRole('button', { name: 'Home Assistant testen' }).click()
  await expect(page.getByText(/2026[.]12[.]0/)).toBeVisible()
})

test('calculate 30 percent of 26.8 kWh from the real mock stack', async ({ page }) => {
  await page.goto('/#diagnostics')
  await page.getByRole('combobox', { name: 'Voertuigen', exact: true }).selectOption('dacia')
  await page.getByLabel('Deadline', { exact: true }).fill('morgen 07:00')
  await page.getByRole('button', { name: 'Berekenen' }).click()
  await expect(page.getByText('8,04 kWh · Aan de laadpaal')).toBeVisible()
  await expect(page.getByText('8,04 kWh · In de accu')).toBeVisible()
  await page.getByLabel('Deadline', { exact: true }).fill('ongeldig')
  await page.getByRole('button', { name: 'Berekenen' }).click()
  await expect(page.getByRole('alert')).toContainText('geldige datum en tijd')
})

test('REST notifications and WebSocket responses complete a mobile dry run', async ({ request }) => {
  type Note = { title?: string; message: string; data?: { actions?: { title: string; action: string }[] } }
  async function noteAction(title: string, button: string, reply?: string) {
    let token: string | undefined
    await expect.poll(async () => {
      const response = await request.get(PHONE + '/mock/notifications')
      const inbox = (await response.json()).mobile_app_alice as Note[] | undefined
      token = inbox?.slice().reverse().find(note => note.title === title)?.data?.actions?.find(choice => choice.title === button)?.action
      return token
    }, { timeout: 12000 }).toMatch(/^EVCCSC_/)
    const result = await request.post(PHONE + '/mock/mobile-action', {
      data: { action: token, user_id: 'alice', reply_text: reply },
    })
    expect((await result.json()).listeners).toBeGreaterThan(0)
  }
  await noteAction('Dacia Spring aangesloten', 'Slimladen')
  await noteAction('Dacia Spring · Slimladen', '+30%')
  await noteAction('Dacia Spring · 30% bijladen', 'Ander tijdstip', 'morgen 07:00')
  await expect.poll(async () => {
    const response = await request.get(PHONE + '/mock/notifications')
    return ((await response.json()).mobile_app_alice as Note[]).map(note => note.title)
  }, { timeout: 12000 }).toContain('Testmodus. EVCC-opdracht gesimuleerd.')
})

test('loading, empty, partial data and permission states are explicit', async ({ page }) => {
  await page.route('**/api/bootstrap', async route => {
    await new Promise(resolve => setTimeout(resolve, 600))
    await route.continue()
  })
  await page.route('**/api/dashboard', route => route.fulfill({ json: {
    evcc: 'unconfigured', ha: 'online', snapshot: null, sessions: [], notifications: [],
    history: [], timezone: 'Europe/Amsterdam',
  } }))
  await page.goto('/')
  await expect(page.getByRole('status')).toContainText('Bezig met verbinden')
  await expect(page.getByText('Er zijn nog geen gebeurtenissen.')).toBeVisible()
  await page.route('**/api/entities', route => route.fulfill({ status: 502, json: { detail: 'ha_unreachable' } }))
  await page.getByRole('link', { name: 'Databronnen' }).click()
  await expect(page.getByText('Home Assistant-entiteiten zijn tijdelijk niet beschikbaar.')).toBeVisible()
  await page.unroute('**/api/bootstrap')
  await page.route('**/api/bootstrap', route => route.fulfill({ status: 403, json: { detail: 'admin_required' } }))
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Toegang geweigerd' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Opnieuw proberen' })).toBeVisible()
})

test('offers local EVCC add-on discovery and connects after confirmation', async ({ page, request }) => {
  const url = 'http://localhost:7070'
  await page.route('**/api/settings', async route => {
    if (route.request().method() !== 'GET') return await route.continue()
    const response = await route.fetch()
    const settings = await response.json()
    settings.connection = { url: '', auth: 'none', secret: '', browser_url: '' }
    return await route.fulfill({ json: settings })
  })
  await page.route('**/api/discover', route => route.fulfill({ json: [{
    slug: '49686a9f_evcc', name: 'EVCC', status: 'available', url, version: '0.321.0', writable: true,
  }] }))

  const discovery = page.waitForRequest('**/api/discover')
  await page.goto('/#connections')
  await discovery
  await expect(page.getByLabel('EVCC-server-URL')).toHaveValue('')
  await expect(page.getByRole('heading', { name: 'Handmatige verbinding' })).toBeVisible()
  await page.getByRole('button', { name: 'Automatisch verbinden' }).click()
  await expect(page.getByText('Verbonden met de EVCC-add-on.')).toBeVisible()
  const saved = await request.get('/api/settings')
  expect((await saved.json()).connection).toMatchObject({ url, auth: 'none', secret: '' })
})

test('links and unlinks individual vehicle users on mobile', async ({ page, request }) => {
  const previous = await (await request.get('/api/settings')).json()
  previous.vehicles.dacia.users = ['alice']
  await page.route('**/api/settings', async route => {
    if (route.request().method() !== 'GET') return await route.continue()
    return await route.fulfill({ json: previous })
  }, { times: 1 })

  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#vehicles')
  const vehicle = page.locator('section.form-panel').filter({
    has: page.getByRole('heading', { name: /Dacia Spring$/ }),
  })
  const users = vehicle.getByRole('group', { name: 'Gebruikers', exact: true })
  const linkedUsers = users.getByRole('listitem')
  const chooser = users.getByRole('combobox', { name: 'Gebruiker toevoegen' })
  await expect(linkedUsers).toHaveCount(1)
  await expect(linkedUsers.first()).toContainText('Alice')
  await expect(chooser.getByRole('option', { name: 'Alice', exact: true })).toHaveCount(0)
  expect(await page.locator('body').evaluate(body => body.scrollWidth)).toBeLessThanOrEqual(390)

  await chooser.selectOption({ label: 'Bob' })
  await users.getByRole('button', { name: 'Gebruiker toevoegen', exact: true }).click()
  await expect(linkedUsers).toHaveCount(2)
  await users.getByRole('button', { name: 'Ontkoppelen · Alice' }).click()
  await expect(linkedUsers).toHaveCount(1)
  await expect(linkedUsers.first()).toContainText('Bob')
  await expect(chooser.getByRole('option', { name: 'Alice', exact: true })).toHaveCount(1)

  await page.getByRole('button', { name: 'Opslaan', exact: true }).click()
  await expect(page.getByText('Instellingen opgeslagen.', { exact: true })).toBeVisible()
  await page.reload()
  await expect(linkedUsers).toHaveCount(1)
  await expect(linkedUsers.first()).toContainText('Bob')
  const saved = await (await request.get('/api/settings')).json()
  expect(saved.vehicles.dacia.users).toEqual(['bob'])
  expect(saved.vehicles.peugeot.users).toEqual(previous.vehicles.peugeot.users)
  expect(saved.users.alice).toEqual(previous.users.alice)
})

test('discovers and imports a Home Assistant user with the linked phone', async ({ page, request }) => {
  const previous = await (await request.get('/api/settings')).json()
  await page.route('**/api/settings', async route => {
    if (route.request().method() !== 'GET') return await route.continue()
    return await route.fulfill({ json: { ...previous, users: {} } })
  })

  await page.goto('/#users')
  const directory = page.getByRole('region', { name: 'Home Assistant-gebruikers' })
  const alice = directory.getByRole('listitem').filter({ hasText: 'Alice' })
  const bob = directory.getByRole('listitem').filter({ hasText: 'Bob' })
  await expect(alice).toContainText('notify.mobile_app_alice')
  await expect(bob).toContainText('notify.mobile_app_bob')
  await alice.getByRole('button', { name: 'Gebruiker toevoegen' }).click()
  await expect(alice).toContainText('Toegevoegd')
  const saved = await (await request.get('/api/settings')).json()
  expect(Object.values(saved.users)).toMatchObject([
    { name: 'Alice', ha_user_id: 'alice', targets: ['notify.mobile_app_alice'] },
  ])
})

test('hiding a load point persists and excludes it from dashboard totals', async ({ page, request }) => {
  const previous = await (await request.get('/api/settings')).json()
  delete previous.loadpoints['2']
  await page.route('**/api/settings', async route => {
    if (route.request().method() !== 'GET') return await route.continue()
    return await route.fulfill({ json: previous })
  }, { times: 1 })
  const dashboardRows = page.locator('.point-row')
  const connected = page.locator('.metric').filter({ hasText: 'Voertuigen aangesloten' }).locator('strong')
  await page.goto('/')
  await expect(dashboardRows).toHaveCount(2)
  await expect(connected).toHaveText('2')

  await page.getByRole('link', { name: 'Laadpunten', exact: true }).first().click()
  const garage = page.locator('section.form-panel').filter({
    has: page.getByRole('heading', { name: 'Garage', exact: true }),
  })
  const hidden = garage.getByRole('checkbox', { name: 'Verbergen op het dashboard en uitsluiten van tellingen' })
  await hidden.check()
  await page.getByRole('button', { name: 'Opslaan', exact: true }).click()
  await expect(page.getByText('Instellingen opgeslagen.', { exact: true })).toBeVisible()
  await page.goto('/#dashboard')
  await expect(dashboardRows).toHaveCount(1)
  await expect(dashboardRows.first()).toContainText('Oprit')
  await expect(connected).toHaveText('1')

  await page.goto('/#loadpoints')
  await page.reload()
  await expect(hidden).toBeChecked()
  await hidden.uncheck()
  await page.getByRole('button', { name: 'Opslaan', exact: true }).click()
  await expect(page.getByText('Instellingen opgeslagen.', { exact: true })).toBeVisible()
  await page.goto('/#dashboard')
  await expect(dashboardRows).toHaveCount(2)
  await expect(connected).toHaveText('2')
})

test('plain and interactive notifications work with the charging flow paused', async ({ page, request }) => {
  const { csrf } = await (await request.get('/api/bootstrap')).json()
  const previous = await (await request.get('/api/settings')).json()
  const headers = { 'x-csrf-token': csrf }
  const paused = await request.put('/api/settings', { headers, data: { ...previous, enabled: false } })
  expect(paused.ok()).toBe(true)

  try {
    await page.goto('/#notifications')
    const form = page.locator('form').filter({ has: page.getByRole('heading', { name: 'Testnotificatie', exact: true }) })
    await form.getByLabel('Mobiele notificatietargets').fill('notify.mobile_app_bob')
    await form.getByRole('button', { name: 'Tekstmelding testen' }).click()
    await expect(page.getByText('Home Assistant heeft de testnotificatie geaccepteerd.')).toBeVisible()
    const plainInbox = await (await request.get(PHONE + '/mock/notifications')).json()
    expect(plainInbox.mobile_app_bob.at(-1)).toEqual({
      title: 'EVCC Smart Companion', message: 'Testnotificatie ontvangen.',
    })

    await form.getByRole('button', { name: 'Knoppen testen' }).click()
    await expect(form.getByRole('status')).toHaveText('Wachten op een keuze op je telefoon…')
    const interactiveInbox = await (await request.get(PHONE + '/mock/notifications')).json()
    const note = interactiveInbox.mobile_app_bob.at(-1)
    expect(note.data.actions).toMatchObject([
      { title: 'Keuze A', action: expect.stringMatching(/^EVCCSC_TEST_/) },
      { title: 'Keuze B', action: expect.stringMatching(/^EVCCSC_TEST_/) },
    ])
    await page.reload()
    const response = await request.post(PHONE + '/mock/mobile-action', {
      data: { action: note.data.actions[1].action, user_id: 'bob' },
    })
    expect((await response.json()).listeners).toBeGreaterThan(0)
    await expect(form.getByRole('status')).toHaveText('Keuze B ontvangen.', { timeout: 10000 })
  } finally {
    expect((await request.put('/api/settings', { headers, data: previous })).ok()).toBe(true)
  }
})

test('the simulated mobile charging flow works without an EVCC connection', async ({ page, request }) => {
  const { csrf } = await (await request.get('/api/bootstrap')).json()
  const previous = await (await request.get('/api/settings')).json()
  const headers = { 'x-csrf-token': csrf }
  const fixture = { ...previous, enabled: false, connection: { ...previous.connection, url: '' } }
  expect((await request.put('/api/settings', { headers, data: fixture })).ok()).toBe(true)

  type Button = { title: string; action: string }
  type Note = { title?: string; message: string; data?: { actions?: Button[]; tag?: string } }
  const inbox = async (): Promise<Note[]> => (await (await request.get(PHONE + '/mock/notifications')).json()).mobile_app_bob ?? []
  async function find(title: string): Promise<Note> {
    let note: Note | undefined
    await expect.poll(async () => {
      note = (await inbox()).reverse().find(message => message.title === title)
      return note?.title
    }).toBe(title)
    return note!
  }
  async function press(note: Note, label: string) {
    const action = note.data?.actions?.find(button => button.title === label)?.action
    expect(action).toMatch(/^EVCCSC_SIM_/)
    const result = await request.post(PHONE + '/mock/mobile-action', { data: { action, user_id: 'bob' } })
    expect((await result.json()).listeners).toBeGreaterThan(0)
  }

  try {
    await page.goto('/#notifications')
    await page.getByLabel('Mobiele notificatietargets').fill('notify.mobile_app_bob')
    await page.getByRole('button', { name: 'Laadflow testen', exact: true }).click()
    await expect(page.getByText('Testlaadflow gestart. Open de melding op je telefoon.')).toBeVisible()

    const mode = await find('Test · Voorbeeldauto aangesloten')
    await press(mode, 'Slimladen')
    const amount = await find('Test · Voorbeeldauto · Slimladen')
    expect(amount.data?.actions?.map(button => button.title)).toEqual(['+30%', '+60%', '+90%'])
    await press(amount, '+30%')
    const deadline = await find('Test · Voorbeeldauto · 30% bijladen')
    expect(deadline.data?.actions?.map(button => button.title)).toEqual([
      expect.stringContaining('07:00'), expect.stringContaining('12:00'), expect.stringContaining('18:00'),
    ])
    await press(deadline, deadline.data!.actions![1].title)
    const confirmation = await find('Test · Laadplan ingesteld')
    expect(confirmation.message).toContain('8.04 kWh aan de laadpaal')
    expect(confirmation.message).toContain('12:00')
    const messages = await inbox()
    const cleared = messages.findIndex(note => note.message === 'clear_notification' && note.data?.tag === deadline.data?.tag)
    expect(cleared).toBeGreaterThanOrEqual(0)
    expect(cleared).toBeLessThan(messages.findIndex(note => note.title === confirmation.title))
    await press(confirmation, 'Annuleren')
    await find('Test · Laadplan geannuleerd')
  } finally {
    expect((await request.put('/api/settings', { headers, data: previous })).ok()).toBe(true)
  }
})

test('tapping a charging notification opens both choices in the Home Assistant app panel', async ({ page, request }) => {
  const inbox = async () => (await (await request.get(PHONE + '/mock/notifications')).json()).mobile_app_bob
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#notifications')
  await page.getByLabel('Mobiele notificatietargets').fill('notify.mobile_app_bob')
  await page.getByRole('button', { name: 'Laadflow testen', exact: true }).click()
  await expect(page.getByText('Testlaadflow gestart. Open de melding op je telefoon.')).toBeVisible()
  const note = (await inbox()).at(-1)
  expect(note.data.clickAction).toMatch(/^\/\?evccsc_plan=test-/)
  expect(note.data.url).toBe(note.data.clickAction)
  const link = new URL(note.data.clickAction, 'http://127.0.0.1:8099')
  link.pathname = '/app/mock_evcc_smart_companion'

  await page.route(/\/app\/mock_evcc_smart_companion\?/, route => route.fulfill({
    contentType: 'text/html',
    body: '<!doctype html><meta name="viewport" content="width=device-width"><iframe title="EVCC" src="/" style="border: 0; width: 100%; height: 95vh"></iframe>',
  }))
  await page.goto(link.href)
  const planner = page.frameLocator('iframe[title="EVCC"]')
  await expect(planner.getByRole('heading', { name: 'Laadplan maken' })).toBeVisible()
  await planner.getByRole('combobox', { name: 'Hoeveelheid', exact: true }).selectOption('30')
  await planner.getByRole('combobox', { name: /^Deadline/ }).selectOption({ index: 2 })
  await planner.getByRole('button', { name: 'Laadplan instellen' }).click()
  await expect(planner.getByRole('status')).toContainText('Laadplan ingesteld')
  await expect(planner.getByRole('status')).toContainText('8,04')
  await expect.poll(async () => (await inbox()).at(-1)).toEqual({
    message: 'clear_notification', data: { tag: note.data.tag },
  })
  await page.reload()
  await expect(planner.getByRole('alert')).toContainText('Deze melding is verlopen')
})
