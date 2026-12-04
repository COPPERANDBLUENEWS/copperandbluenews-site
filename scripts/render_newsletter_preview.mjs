// Renders the weekly email to a local HTML + text file. No network, no sending.
//   node scripts/render_newsletter_preview.mjs issue.json /workspace/newsletter/preview.html
import {readFileSync, writeFileSync} from 'node:fs';
import {renderWeekly} from '../worker/src/newsletter-email.js';
const [issuePath, out = 'newsletter-preview.html'] = process.argv.slice(2);
if (!issuePath) {console.error('usage: node scripts/render_newsletter_preview.mjs issue.json [out.html]'); process.exit(1);}
const {subject, html, text} = renderWeekly(JSON.parse(readFileSync(issuePath, 'utf8')), {unsubscribeUrl: 'https://cbn-alerts.copperandbluenews.workers.dev/newsletter/unsubscribe?token=PREVIEW', mailingAddress: '[Mailing address / PO box goes here]'});
writeFileSync(out, html);
writeFileSync(out.replace(/\.html$/, '') + '.txt', `Subject: ${subject}\n\n${text}\n`);
console.log('wrote', out, '|', subject);
