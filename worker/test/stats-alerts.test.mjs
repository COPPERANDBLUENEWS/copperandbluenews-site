// Weekly / monthly stats update alerts: a "stats" alert type, existing sign-ups stay opted in, an explicit
// opt-out is respected, /notify only fans out to opted-in sign-ups, repeats are deduped, and the site opens
// the update page directly.
import assert from "node:assert/strict";
import fs from "node:fs";
import * as store from "../src/store.js";
import worker from "../src/index.js";

class KV {
  data = new Map();
  meta = new Map();
  async get(k, type) { const v = this.data.get(k) ?? null; return type === "json" && v !== null ? JSON.parse(v) : v; }
  async put(k, value, opts = {}) { this.data.set(k, value); if (opts.metadata) this.meta.set(k, opts.metadata); }
  async delete(k) { this.data.delete(k); this.meta.delete(k); }
  async list({prefix} = {}) {
    const keys = [...this.data.keys()].filter(n => !prefix || n.startsWith(prefix)).map(name => ({name, metadata: this.meta.get(name) || null}));
    return {keys, list_complete: true};
  }
}
const kv = new KV();
const env = {NOTIFY_SECRET: "test", ADMIN_SECRET: "admin", GAME_ALERTS_ENABLED: "1", ALERTS_KV: kv, VAPID_PUBLIC_KEY: "test", VAPID_PRIVATE_KEY: "test"};
const jobs = [];
const ctx = {waitUntil(p) { jobs.push(Promise.resolve(p)); }};

assert.ok(store.TYPES.includes("stats"));
assert.equal(store.DEFAULTS.stats, true);
assert.equal(store.TYPES[store.TYPES.length - 1], "stats", "appended last so existing mask bits keep their meaning");

// A v5 sign-up (saved before stats alerts) has no stats bit: it stays opted in. Other prefs are untouched.
const v5mask = [0, 1, 2, 3, 4, 6, 7, 8, 9, 10, 11].reduce((m, i) => m | (1 << i), 0); // everything but odds (5), no stats bit
const v5 = {v: 5, e: "https://updates.push.services.mozilla.com/wpush/v2/v5", k: "k", a: "a", m: v5mask, n: "", c: "c", u: "u"};
await kv.put("sub:v5", JSON.stringify(v5), {metadata: v5});
const legacy = await store.getSub(env, "v5");
assert.equal(legacy.prefs.stats, true);
assert.equal(legacy.prefs.odds, false);
assert.equal(legacy.prefs.interviews, true);

// A v6 sign-up saves exactly what the fan chose.
const sub = id => ({endpoint: `https://updates.push.services.mozilla.com/wpush/v2/${id}`, p256dh: "k", auth: "a"});
await store.putSub(env, "off", {...sub("off"), prefs: {...store.DEFAULTS, stats: false}}, "2026-12-03T00:00:00Z");
await store.putSub(env, "on", {...sub("on"), prefs: store.DEFAULTS}, "2026-12-03T00:00:00Z");
await store.putSub(env, "only", {...sub("only"), prefs: {...Object.fromEntries(store.TYPES.map(t => [t, false])), stats: true}}, "2026-12-03T00:00:00Z");
assert.equal((await store.getSub(env, "off")).prefs.stats, false);
assert.equal((await store.getSub(env, "off")).prefs.goal, true);
assert.equal((await store.getSub(env, "on")).prefs.stats, true);
assert.equal((await store.getSub(env, "only")).prefs.stats, true);
assert.equal((await store.getSub(env, "only")).prefs.goal, false);
assert.equal(JSON.parse(kv.data.get("sub:on")).v, 6);

async function notify(body, auth = "Bearer test") {
  return worker.fetch(new Request("https://worker.test/notify", {method: "POST", headers: {Authorization: auth, "Content-Type": "application/json"}, body: JSON.stringify(body)}), env, ctx);
}
const alert = {id: "stats:weekly-2026-12-06", type: "stats", title: "Weekly stats update", url: "/stats-updates/weekly-2026-12-06.html",
  body: "Oilers week: 3-1-0, now 21-8-4, 1st in Pacific. McDavid 70 pts. Next: Sun @ CHI 5 PM PT.", matchup: "Weekly stats", detail: {kind: "stats", period: "weekly", updateId: "weekly-2026-12-06"}};
assert.equal((await notify(alert, "")).status, 401);
let res = await notify(alert);
let body = await res.json();
assert.equal(res.status, 200);
assert.equal(body.recipients, 3, "v5 sign-up + explicit on + stats-only; the opt-out is excluded");
await Promise.all(jobs);
const log = await store.readAlertLog(env);
assert.equal(log.length, 1);
assert.equal(log[0].type, "stats");
assert.equal(log[0].url, "/stats-updates/weekly-2026-12-06.html");
assert.equal(log[0].detail.period, "weekly");
res = await notify(alert);
assert.equal((await res.json()).duplicate, true, "the same update never goes out twice");
res = await notify({...alert, id: "stats:bad", type: "nope"});
assert.equal(res.status, 400);

// A test push to one device (to) still works for a stats alert.
res = await notify({...alert, id: "stats:test-1", to: "off"});
assert.equal((await res.json()).recipients, 1);

// Site side: the service worker opens the update page, the panel has the checkbox, the inbox labels it.
const read = p => fs.readFileSync(new URL(`../../${p}`, import.meta.url), "utf8");
const sw = read("sw.js");
assert.match(sw, /VERSION = "cbn-v60"/);
assert.match(sw, /data\.type === "interviews" \|\| data\.type === "stats"/);
assert.match(sw, /\/notifications\.html\?id=/);
assert.match(read("js/pwa.js"), /\["stats", "Weekly &amp; monthly stats updates", true\]/);
assert.match(read("js/inbox.js"), /Monthly stats/);
assert.match(read("news.html"), /<a href="stats-updates\.html">Stats Updates<\/a>/);
assert.match(read("stats-updates.html"), /js\/stats-updates\.js/);
assert.match(read(".github/workflows/stats-updates.yml"), /cron: "0 15 \* \* 1"/);
console.log("Stats alerts: stats type, legacy sign-ups on, opt-out respected, deduped, SW opens the update page");
