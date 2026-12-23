import { test } from 'node:test';
import assert from 'node:assert';
import { mkdtempSync, readFileSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { execFileSync } from 'node:child_process';
import { cpSync } from 'node:fs';
import { join } from 'node:path';
import { dayIn, isRealDate, makePublic, makePrivate, snapshot, live, PUBLIC_META } from '../scripts/snapshot.mjs';

const PAGE = '<html><head><title>x</title></head><body><header>h</header>hi</body></html>';
const setup = (html = PAGE) => {
  const root = mkdtempSync(join(tmpdir(), 'snap-'));
  const page = join(root, 'page.html');
  writeFileSync(page, html);
  return { root, page };
};
const base = (o) => ({ project: 'Demo', isPublic: false, date: '2026-11-08', today: '2026-11-08', ...o });

test('dates in the configured time zone, not UTC', () => {
  assert.equal(dayIn('America/New_York', new Date('2026-11-09T03:00:00Z')), '2026-11-08');
  assert.throws(() => dayIn('Not/AZone'), /valid time zone/);
  assert.throws(() => dayIn(undefined), /timeZone/);
});

test('real dates only', () => {
  assert.ok(isRealDate('2026-11-08'));
  assert.ok(!isRealDate('2026-02-30'));
});

test('writes a dated snapshot, private by default', () => {
  const { root, page } = setup();
  const out = snapshot(base({ page, root }));
  assert.ok(out.endsWith('snapshots/2026-11-08 - Demo.html'));
  assert.ok(!readFileSync(out, 'utf8').includes('sprint-public'));
});

test('private refuses a page that already carries the tag', () => {
  assert.throws(() => makePrivate(`<html><head>${PUBLIC_META}</head></html>`), /cannot carry/);
});

test('private refuses a page mentioning the tag elsewhere', () => {
  assert.throws(() => makePrivate(`<html><head></head><script>x='${PUBLIC_META}'</script></html>`), /cannot carry/);
});

test('public adds the tag once, inside <head> not <header>', () => {
  const html = makePublic(makePublic(PAGE));
  assert.equal(html.split(PUBLIC_META).length, 2);
  assert.ok(html.indexOf(PUBLIC_META) < html.indexOf('<title>'));
});

test('public refuses a conflicting tag or a page without <head>', () => {
  assert.throws(() => makePublic('<html><head><meta name="sprint-public" content="no"></head></html>'), /not "yes"/);
  assert.throws(() => makePublic('<body>hi</body>'), /no <head>/);
});

test('earlier days are frozen; backfill only adds missing days', () => {
  const { root, page } = setup();
  assert.throws(() => snapshot(base({ page, root, date: '2026-11-07' })), /frozen/);
  snapshot(base({ page, root, date: '2026-11-07', backfill: true }));
  assert.throws(() => snapshot(base({ page, root, date: '2026-11-07', backfill: true })), /frozen record/);
  assert.throws(() => snapshot(base({ page, root, date: '2026-11-06', backfill: true, mainHas: () => true })), /frozen record/);
});

test('refuses bad names and future days', () => {
  const { root, page } = setup();
  for (const project of ['PROJECT_NAME', ' Demo ', '   ', '..', '--public', 'a/b']) {
    assert.throws(() => snapshot(base({ page, root, project })), /project/, project);
  }
  assert.throws(() => snapshot(base({ page, root, date: '2026-11-09' })), /future/);
  assert.ok(!existsSync(join(root, 'snapshots', '2026-11-09 - Demo.html')));
});

test('--live writes live/<project>.html, undated, and can be rewritten', () => {
  const { root, page } = setup();
  const out = live({ page, project: 'Demo', isPublic: false, root });
  assert.equal(out, join(root, 'live', 'Demo.html'));
  assert.ok(!readFileSync(out, 'utf8').includes('sprint-public'));
  assert.ok(!existsSync(join(root, 'snapshots')));
  writeFileSync(page, PAGE.replace('hi', 'v2'));
  assert.ok(readFileSync(live({ page, project: 'Demo', isPublic: true, root }), 'utf8').includes(PUBLIC_META));
});

test('--live keeps the same name and opt-in rules', () => {
  const { root, page } = setup('<html><head><meta name="sprint-public" content="yes"></head></html>');
  assert.throws(() => live({ page, project: 'Demo', isPublic: false, root }), /cannot carry it/);
  assert.throws(() => live({ page, project: '../x', isPublic: true, root }), /project name/);
  assert.throws(() => live({ page, project: 'PROJECT_NAME', isPublic: true, root }), /set "project"/);
});

// The CLI, run in a copy of the repo so a test never writes into this checkout.
const cli = (...args) => {
  const root = mkdtempSync(join(tmpdir(), 'cli-'));
  cpSync(new URL('../scripts', import.meta.url), join(root, 'scripts'), { recursive: true });
  writeFileSync(join(root, 'sprint.config.json'), JSON.stringify({ project: 'Demo', timeZone: 'America/New_York', public: false }));
  writeFileSync(join(root, 'page.html'), PAGE);
  try {
    execFileSync('node', [join(root, 'scripts', 'snapshot.mjs'), join(root, 'page.html'), ...args], { stdio: 'pipe' });
    return { root, ok: true };
  } catch {
    return { root, ok: false };
  }
};

test('CLI: a mistyped flag is refused and writes nothing', () => {
  const { root, ok } = cli('--lve');
  assert.equal(ok, false);
  assert.ok(!existsSync(join(root, 'snapshots')) && !existsSync(join(root, 'live')));
});

test('CLI: --live with --backfill is refused and writes nothing', () => {
  const { root, ok } = cli('--live', '--backfill', '2026-11-01');
  assert.equal(ok, false);
  assert.ok(!existsSync(join(root, 'live')));
});

test('CLI: --live names the file to match the day snapshot', () => {
  const { root, ok } = cli('--live');
  assert.ok(ok);
  assert.ok(existsSync(join(root, 'live', 'Demo.html')));
  const day = snapshot(base({ page: join(root, 'page.html'), root }));
  assert.ok(day.endsWith(`2026-11-08 - Demo.html`));   // index_engine: live/<Project>.html pairs with "<date> - <Project>.html"
});
