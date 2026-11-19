import { main, isCliEntry } from './m2_codex_browser_helper.mjs'
import { runM3Scenario } from './m3_browser_probe.mjs'
if (isCliEntry(process.argv[1], import.meta.url)) await main({ scenarioProbe: runM3Scenario })
