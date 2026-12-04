// Entirely local: fake KV, fake Resend (globalThis.fetch). Proves nothing is sent without the admin secret, the confirm phrase,
// a mailing address and the API key, and that each subscriber gets their own unsubscribe link exactly once.
import assert from 'node:assert/strict';
import worker from '../src/index.js';
import * as nl from '../src/newsletter.js';
import {renderWeekly, ADDRESS_PLACEHOLDER} from '../src/newsletter-email.js';
import {readFileSync} from 'node:fs';
const issue = JSON.parse(readFileSync(new URL('./fixtures/weekly-issue.json', import.meta.url), 'utf8'));
const data = new Map(), meta = new Map();
const env = {ADMIN_SECRET: 'send-local-test-only', NEWSLETTER_RATE: {async limit() {return {success: true};}},
  ALERTS_KV: {async get(k, t) {const v = data.get(k); return v == null ? null : t === 'json' ? JSON.parse(v) : v;},
    async put(k, v, o) {data.set(k, v); meta.set(k, structuredClone(o?.metadata));}, async delete(k) {data.delete(k); meta.delete(k);},
    async list({prefix = ''} = {}) {const keys = [...data.keys()].filter(k => k.startsWith(prefix)).sort(); return {keys: keys.map(name => ({name, metadata: structuredClone(meta.get(name))})), list_complete: true};}}};
const ctx = {waitUntil() {throw Error('no background work expected');}};
const realFetch = globalThis.fetch; const calls = []; let fail = false;
globalThis.fetch = async (url, init) => {
  assert.ok(String(url).startsWith('https://api.resend.com/'), 'only Resend may be called: ' + url);
  calls.push({url: String(url), headers: init.headers, body: JSON.parse(init.body)});
  if (fail) return new Response(JSON.stringify({message: 'boom'}), {status: 422});
  return new Response(JSON.stringify(String(url).endsWith('/batch') ? {data: []} : {id: 'test-id'}), {status: 200});
};
const post = (body, {admin = true, path = '/newsletter/send'} = {}) => worker.fetch(new Request('https://local.test' + path, {method: 'POST', headers: admin ? {Authorization: 'Bearer ' + env.ADMIN_SECRET} : {}, body: JSON.stringify(body)}), env, ctx);
for (let i = 0; i < 3; i++) {
  const row = {email: `fan${i}@example.com`, ts: new Date(Date.UTC(2026, 11, 1, 0, 0, i)).toISOString(), source: 'home', consent_version: nl.CONSENT_VERSION};
  await env.ALERTS_KV.put('nl:' + await nl.emailId(row.email), JSON.stringify(row), {metadata: row});
}
// auth
assert.equal((await post({issue}, {admin: false})).status, 401);
assert.equal((await worker.fetch(new Request('https://local.test/newsletter/send', {method: 'GET'}), env, ctx)).status, 404);
// bad issue
assert.equal((await post({issue: {id: 'x'}})).status, 400);
assert.equal((await post({issue: {...issue, id: 'Bad ID'}})).status, 400);
assert.equal((await post({issue, mode: 'nope'})).status, 400);
// dry run: default, sends nothing, never leaks addresses
let r = await post({issue}), j = await r.json(), raw = JSON.stringify(j);
assert.equal(r.status, 200); assert.equal(j.mode, 'dry-run'); assert.equal(j.subscribers, 3); assert.equal(j.would_send, 3); assert.equal(j.ready.resend_api_key, false); assert.equal(j.ready.mailing_address, false);
assert.ok(!raw.includes('example.com')); assert.equal(calls.length, 0);
// send needs: key, confirm, address
r = await post({issue, mode: 'send', confirm: 'SEND ' + issue.id}); assert.equal(r.status, 503); assert.equal(calls.length, 0);
env.RESEND_API_KEY = 're_local_fake';
r = await post({issue, mode: 'send'}); assert.equal(r.status, 400); assert.equal(calls.length, 0);
r = await post({issue, mode: 'send', confirm: 'yes'}); assert.equal(r.status, 400); assert.equal(calls.length, 0);
r = await post({issue, mode: 'send', confirm: 'SEND ' + issue.id}); assert.equal(r.status, 503); assert.match((await r.json()).error, /MAILING_ADDRESS/); assert.equal(calls.length, 0);
env.NEWSLETTER_MAILING_ADDRESS = ADDRESS_PLACEHOLDER; r = await post({issue, mode: 'send', confirm: 'SEND ' + issue.id}); assert.equal(r.status, 503); assert.equal(calls.length, 0);
// test mode: exactly one email, to the given address, no unsubscribe token, [TEST] subject
r = await post({issue, mode: 'test', to: 'mac@example.com'}); assert.equal(r.status, 200); assert.equal(calls.length, 1);
assert.equal(calls[0].url, 'https://api.resend.com/emails'); assert.deepEqual(calls[0].body.to, ['mac@example.com']); assert.match(calls[0].body.subject, /^\[TEST\]/);
assert.equal(calls[0].headers.Authorization, 'Bearer re_local_fake'); assert.equal(data.has('nlsent:' + issue.id), false);
assert.equal((await post({issue, mode: 'test', to: 'not-an-email'})).status, 400); assert.equal(calls.length, 1);
// real send
calls.length = 0; env.NEWSLETTER_MAILING_ADDRESS = 'PO Box 123, West Vancouver, BC V7V 0A0, Canada';
fail = true; r = await post({issue, mode: 'send', confirm: 'SEND ' + issue.id}); assert.equal(r.status, 502); assert.equal(data.has('nlsent:' + issue.id), false); fail = false; calls.length = 0;
r = await post({issue, mode: 'send', confirm: 'SEND ' + issue.id, max: 2}); j = await r.json();
assert.equal(r.status, 200); assert.equal(j.sent, 2); assert.equal(j.remaining, 1); assert.equal(calls.length, 1); assert.equal(calls[0].url, 'https://api.resend.com/emails/batch');
const msgs = calls[0].body; assert.equal(msgs.length, 2); const links = new Set();
for (const m of msgs) {
  assert.equal(m.to.length, 1); assert.equal(m.from, 'The Copper & Blue News <news@copperandbluenews.com>'); assert.match(m.html, /PO Box 123/); assert.ok(!m.html.includes('UNSUBSCRIBE_URL') && !m.text.includes('UNSUBSCRIBE_URL'));
  const link = m.headers['List-Unsubscribe'].slice(1, -1); links.add(link); assert.ok(m.html.includes(link) && m.text.includes(link)); assert.equal(m.headers['List-Unsubscribe-Post'], 'List-Unsubscribe=One-Click');
}
assert.equal(links.size, 2);
// second run only reaches the remaining subscriber; third run sends nothing
calls.length = 0; r = await post({issue, mode: 'send', confirm: 'SEND ' + issue.id}); j = await r.json(); assert.equal(j.sent, 1); assert.equal(j.remaining, 0); assert.equal(calls[0].body.length, 1);
calls.length = 0; r = await post({issue, mode: 'send', confirm: 'SEND ' + issue.id}); j = await r.json(); assert.equal(j.sent, 0); assert.equal(calls.length, 0);
// the unsubscribe link in the email works via GET and via the List-Unsubscribe-Post one-click POST (no Origin header)
const token = new URL([...links][0]).searchParams.get('token');
r = await worker.fetch(new Request('https://local.test/newsletter/unsubscribe?token=' + token, {method: 'POST', body: 'List-Unsubscribe=One-Click'}), env, ctx); assert.equal(r.status, 200);
assert.equal([...data.keys()].filter(k => k.startsWith('nl:')).length, 2);
assert.equal((await worker.fetch(new Request('https://local.test/newsletter/unsubscribe?token=' + token, {method: 'PUT'}), env, ctx)).status, 405);
// rendering: escapes issue text, falls back to the privacy page link and a visible placeholder address
const evil = renderWeekly({...issue, intro: '<script>alert(1)</script>'}); assert.ok(!evil.html.includes('<script>alert')); assert.ok(evil.html.includes(ADDRESS_PLACEHOLDER)); assert.ok(evil.html.includes('privacy.html#newsletter'));
globalThis.fetch = realFetch;
console.log('NEWSLETTER SEND PASS: admin-only, dry-run default, confirm phrase + key + mailing address required, test mode, per-subscriber unsubscribe links, resumable once-only sends, one-click POST unsubscribe, HTML escaping; Resend fully mocked');
