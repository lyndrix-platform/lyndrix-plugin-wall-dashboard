// Prints the size of the built UI bundle and fails above the budget.
// The budget is part of the plugin's performance rules (README, "Performance").
import { readFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'

const BUDGET_GZIP_KB = 150
const file = new URL('../app/ui/static/ui_bundle.js', import.meta.url)
const raw = readFileSync(file)
const gzip = gzipSync(raw, { level: 9 })
const kb = (bytes) => (bytes / 1024).toFixed(1)
console.log(`ui_bundle.js  ${kb(raw.length)} KB raw, ${kb(gzip.length)} KB gzip (budget ${BUDGET_GZIP_KB} KB gzip)`)
if (gzip.length > BUDGET_GZIP_KB * 1024) {
  console.error('Bundle is over budget.')
  process.exit(1)
}
