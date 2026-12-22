import { test } from 'node:test'
import assert from 'node:assert/strict'
import { previewTemplate } from '../src/template.js'

// Shaped like GET /api/layout_fields.
const F = [
  { name: 'hours12', min_width: 2, max_width: 2, example: '9' },
  { name: 'minutes', max_width: 2, example: '5' },
  { name: 'ampm', min_width: 2, zero_pad: false, max_width: 2, example: 'AM' },
  { name: 'year', widths: [2, 4], max_width: 4, example: '2026' },
  { name: 'temperature_c', max_width: 3, example: '-5' },
  { name: 'condition', max_width: 4, example: 'RAIN' },
  { name: 'pressure_hpa', max_width: 4, example: null },
]
const text = (template, lengths, align = 'left') => previewTemplate(template, F, lengths, align).text

test('each line goes on its row', () => {
  assert.deepEqual(previewTemplate('{hours12}:{minutes:02}\n{ampm}', F, [6, 4], 'left'),
    { text: '9:05  AM  ', fits: true, missing: null, error: null })
})

test('breaks come from the widest values, then rows are aligned', () => {
  assert.equal(text('{hours12}:{minutes:02} {ampm}', [7, 4], 'right'), '   9:05  AM')
  assert.equal(text('{ampm}', [5], 'center'), ' AM  ')
})

test('values are padded and cut like on the Pico', () => {
  assert.equal(text('{year:2}', [4]), '26  ')
  assert.equal(text('{temperature_c:4}', [4]), '  -5')
  assert.equal(text('{temperature_c:04}', [4]), '-005')
  assert.equal(text('{condition:3}', [4]), 'RAI ')
  assert.equal(text('{ampm:4}', [4]), 'AM  ')
})

test('missing data shows as dashes', () => {
  assert.equal(text('{pressure_hpa}', [6]), '---   ')
  assert.equal(text('{pressure_hpa:5}', [6]), '----- ')
})

test('says which source a template needs and this display lacks', () => {
  const fields = [...F, { name: 'indoor_temp_f', source: 'sensor', available: false, max_width: 3, example: null }]
  const missing = template => previewTemplate(template, fields, [16], 'left').missing
  assert.equal(missing('IN:{indoor_temp_f}'), 'sensor')
  assert.equal(missing('{hours12}:{minutes}'), null)
})

test('a template that does not fit puts its lines on successive rows, cut', () => {
  assert.deepEqual(previewTemplate('ABCDEFG\nHI\nJK', F, [4, 4], 'left'),
    { text: 'ABCDHI  ', fits: false, missing: null, error: null })
})

test('mistakes are reported', () => {
  assert.equal(previewTemplate('{nope}', F, [4], 'left').error, "Unknown field 'nope'")
  assert.equal(previewTemplate('{hours12', F, [4], 'left').error, "Unterminated '{' in template")
})

test('widths the Pico refuses are reported', () => {
  const error = template => previewTemplate(template, F, [8], 'left').error
  assert.equal(error('{hours12:-2}'), "Invalid width '-2' for field 'hours12'")
  assert.equal(error('{hours12:}'), "Invalid width '' for field 'hours12'")
  assert.equal(error('{hours12:2:3}'), "Invalid width '2:3' for field 'hours12'")
  assert.equal(error('{hours12:1}'), "Field 'hours12' width must be at least 2")
  assert.equal(error('{hours12:99999999999}'), "Field 'hours12' width must be at most 120")
  assert.equal(error('{ampm:02}'), "Field 'ampm' does not support zero-padding")
  assert.equal(error('{year:3}'), "Field 'year' width must be 2 or 4")
})
