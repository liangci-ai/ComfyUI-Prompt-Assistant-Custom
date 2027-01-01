// Run with node --test tests/test_csv_resource.mjs. Never contact a ComfyUI instance.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const source = (await readFile(new URL('../js/utils/resourceManager.js', import.meta.url), 'utf8'))
    .replace("import { logger } from './logger.js';", 'const logger = { error() {} };')
    .replace("import { APIService } from '../services/api.js';", 'const APIService = { getApiUrl: x => x };');
const { ResourceManager: rm } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
const file = '用户 #1.csv';

function responses(t, ...replies) {
    const calls = [];
    t.mock.method(globalThis, 'fetch', async (url, options) => {
        calls.push({ url, options });
        assert.equal(options.cache, 'no-store');
        const reply = replies.shift();
        if (reply instanceof Error) throw reply;
        assert.ok(reply, 'unexpected extra request');
        const { status = 200, ...body } = reply;
        return Response.json({ success: status === 200, ...body }, { status });
    });
    return calls;
}

test('conflicting pages never re-read or retry a stale save', async t => {
    const calls = responses(t, { data: { A: '1' }, version: 'first' }, { data: { B: '2' }, version: 'second' },
        { status: 409, error: 'changed' }, { version: 'third' });
    const first = await rm.loadTagsSnapshot(file);
    const second = await rm.loadTagsSnapshot(file);
    await assert.rejects(rm.saveTagsSnapshot(file, first.data, first.version), { code: 'CSV_CONFLICT' });
    assert.deepEqual(await rm.saveTagsSnapshot(file, {}, second.version), { version: 'third' });
    assert.equal(calls.length, 4);
    assert.ok(calls.every(c => c.url === `/config/tags_csv/${encodeURIComponent(file)}`));
    assert.deepEqual(JSON.parse(calls[2].options.body), first);
    assert.deepEqual(JSON.parse(calls[3].options.body), { data: {}, version: 'second' });
});

test('failed loads and invalid data cannot silently become valid empty saves', async t => {
    const calls = responses(t, new Error('offline'), { status: 500 }, { data: {} },
        { version: 'bad', data: { partial: null } }, { version: 'bad' });
    await assert.rejects(rm.loadTagsSnapshot(file), /offline/);
    await assert.rejects(rm.loadTagsCsv(file), { code: 'CSV_IO_ERROR' });
    await assert.rejects(rm.loadTagsSnapshot(file), { code: 'CSV_CONFLICT' });
    await assert.rejects(rm.loadTagsSnapshot(file), { code: 'CSV_INVALID' });
    await assert.rejects(rm.loadTagsSnapshot(file), { code: 'CSV_INVALID' });
    await assert.rejects(rm.saveTagsSnapshot(file, {}), { code: 'CSV_CONFLICT' });
    await assert.rejects(rm.saveTagsSnapshot(file, { lost: undefined }, 'v'), { code: 'CSV_INVALID' });
    await assert.rejects(rm.saveTagsSnapshot(file, new Map(), 'v'), { code: 'CSV_INVALID' });
    assert.equal(calls.length, 5);
});

test('compatibility methods bind versions to object identity and filename, not a shared cache', async t => {
    const calls = responses(t, { data: {}, version: '1' }, { data: {}, version: '2' },
        { status: 409 }, { version: '3' }, { version: '4' });
    const a = await rm.loadTagsCsv(file);
    const b = await rm.loadTagsCsv(file, true);
    assert.equal(await rm.saveTagsCsv(file, { ...b }), false);
    assert.equal(await rm.saveTagsCsv('other.csv', b), false);
    assert.equal(await rm.saveTagsCsv(file, a), false);
    assert.equal(await rm.saveTagsCsv(file, b), true);
    assert.equal(await rm.saveTagsCsv(file, b), true);
    assert.deepEqual(calls.slice(2).map(c => JSON.parse(c.options.body).version), ['1', '2', '3']);
});

test('CSV list and selection are not cached', async t => {
    responses(t, { files: [file] }, { selection: { selected_file: file } }, {});
    assert.deepEqual(await rm.getTagFileList(), [file]);
    assert.equal(await rm.getSelectedTagFile(), file);
    assert.equal(await rm.setSelectedTagFile(file), true);
});

test('empty legacy favorites are distinct from a failed or incomplete read', async t => {
    responses(t, { favorites: [] }, { favorites: { one: 'bird' } }, { status: 500 }, {});
    assert.deepEqual(await rm.getFavorites(), {});
    assert.deepEqual(await rm.getFavorites(), { one: 'bird' });
    await assert.rejects(rm.getFavorites());
    await assert.rejects(rm.getFavorites());
});
