// Screenshots and simple counts for public pages. Reads only: anything that
// isn't a GET, and every analytics host, is blocked, so looking doesn't count.
// PW_FROM=<package.json of a project with playwright-core>[:<another>...] node shots.mjs <out dir> <url> [url...]
import { createRequire } from "node:module"
import { existsSync, mkdirSync, writeFileSync } from "node:fs"
// The first project that has both the package and its browser is used.
const places = (process.env.PW_FROM ?? `${process.cwd()}/package.json`).split(":").filter(Boolean)
const load = (from) => { try { return createRequire(from)("playwright-core").chromium } catch { return null } }
const chromium = places.map(load).find((found) => found && existsSync(found.executablePath()))
if (!chromium) throw new Error(`no Playwright with an installed browser in: ${places.join(", ")}`)
const [out, ...urls] = process.argv.slice(2)
mkdirSync(out, { recursive: true })
const SIZES = { phone: { width: 390, height: 844 }, desktop: { width: 1440, height: 900 } }
const NOISE = /google-analytics|googletagmanager|doubleclick|facebook|\/api\/(events|track)|\/events?$/
const count = () => {
  const visible = (el) => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 1 && r.height > 1 && s.visibility !== "hidden" && s.opacity !== "0" ? r : null }
  const texts = [], sizes = {}, walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  for (let n; (n = walker.nextNode()); ) {
    const text = n.textContent.trim(), el = n.parentElement
    if (!text || /^(SCRIPT|STYLE|NOSCRIPT)$/.test(el.tagName)) continue
    const r = visible(el); if (!r) continue
    const words = text.split(/\s+/).filter((w) => /[\p{L}\d]/u.test(w)).length
    texts.push({ words, top: r.top + scrollY, nav: !!el.closest("header,nav,footer") })
    const size = Math.round(parseFloat(getComputedStyle(el).fontSize)); sizes[size] = (sizes[size] ?? 0) + words
  }
  const sum = (list) => list.reduce((n, t) => n + t.words, 0), main = texts.filter((t) => !t.nav)
  const actions = [...document.querySelectorAll("a,button,input:not([type=hidden]),select,textarea,[role=button]")].map((el) => [el, visible(el)]).filter(([el, r]) => r && !el.closest("header,nav,footer") && r.top + scrollY < innerHeight)
  return {
    wordsFirstScreen: sum(main.filter((t) => t.top < innerHeight)), wordsPage: sum(main), screens: +(document.documentElement.scrollHeight / innerHeight).toFixed(1),
    actionsFirstScreen: actions.length, firstActions: actions.slice(0, 5).map(([el]) => (el.innerText || el.placeholder || el.getAttribute("aria-label") || el.tagName).trim().replace(/\s+/g, " ").slice(0, 40)),
    fontSizes: Object.keys(sizes).length, wordsUnder14: Object.entries(sizes).reduce((n, [s, w]) => n + (s < 14 ? w : 0), 0),
    sideways: document.documentElement.scrollWidth - innerWidth,
  }
}
const browser = await chromium.launch(), rows = []
for (const url of urls) {
  const name = (new URL(url).hostname.replace(/^www\./, "").split(".")[0] + new URL(url).pathname.replace(/\/+$/, "").replaceAll("/", "_")).slice(0, 70)
  for (const [size, viewport] of Object.entries(SIZES)) {
    const context = await browser.newContext({ viewport, deviceScaleFactor: 1, isMobile: size === "phone", hasTouch: size === "phone" })
    await context.route("**/*", (r) => (r.request().method() !== "GET" || NOISE.test(r.request().url()) ? r.abort() : r.continue()))
    const page = await context.newPage()
    try {
      const res = await page.goto(url, { waitUntil: "load", timeout: 45_000 })
      await page.waitForTimeout(2500)
      await page.screenshot({ path: `${out}/${name}-${size}.png` })
      const counted = await page.evaluate(count)
      // Sections that fade in on scroll stay empty in a full-page picture otherwise.
      await page.evaluate(async () => { for (let y = 0; y < document.body.scrollHeight; y += innerHeight / 2) { scrollTo(0, y); await new Promise((d) => setTimeout(d, 120)) } scrollTo(0, 0) })
      await page.waitForTimeout(400)
      await page.screenshot({ path: `${out}/${name}-${size}-full.png`, fullPage: true })
      rows.push({ page: name, size, status: res?.status(), ...counted })
    } catch (e) { rows.push({ page: name, size, error: e.message.split("\n")[0] }) }
    await context.close()
  }
}
await browser.close()
writeFileSync(`${out}/counts.json`, JSON.stringify(rows, null, 1))
console.log("page | size | words 1st screen | words | screens | actions 1st screen | font sizes | words <14px | sideways px")
for (const r of rows) console.log(r.status !== 200 && !r.error ? `${r.page} ${r.size} WRONG PAGE: status ${r.status ?? "none"}` : r.error ? `${r.page} ${r.size} ERROR ${r.error}` : [r.page, r.size, r.wordsFirstScreen, r.wordsPage, r.screens, r.actionsFirstScreen, r.fontSizes, r.wordsUnder14, r.sideways].join(" | "))
