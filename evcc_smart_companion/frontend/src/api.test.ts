import { expect, test } from 'vitest'
import { endpoint, newVehicle, numberOrDash, parseList } from './api'
import { translate } from './i18n'

test('API paths are relative to the Ingress mount', () => {
  expect(endpoint('settings', 'https://ha.example/api/hassio_ingress/random/').pathname)
    .toBe('/api/hassio_ingress/random/api/settings')
})

test('phone targets are deduplicated and whitespace is ignored', () => {
  expect(parseList('notify.mobile_app_a, notify.mobile_app_b\nnotify.mobile_app_a'))
    .toEqual(['notify.mobile_app_a', 'notify.mobile_app_b'])
})

test('missing capacity and real zero remain distinct in the UI', () => {
  expect(newVehicle('Dacia').capacity_kwh).toBeNull()
  expect(numberOrDash(null, 'nl')).toBe('—')
  expect(numberOrDash(0, 'nl')).toBe('0')
})

test('notifications and errors are rendered in the selected language', () => {
  expect(translate('nl', 'plan_created')).toBe('Laadplan ingesteld')
  expect(translate('en', 'plan_created')).toBe('Charging plan set')
  expect(translate('nl', 'admin_required')).toContain('beheerder')
})
