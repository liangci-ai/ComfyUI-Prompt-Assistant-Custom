// node --test tests/test_tag_paths.mjs — no browser, network, ComfyUI or user files required.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { compileFunction } from 'node:vm';
import * as paths from '../js/utils/tagPaths.js';

const { editTagTree, uniqueTagPath } = paths;
const fixture = () => ({
    root: 'r', A: { Same: { X: 'identical' } }, B: { Same: { X: 'identical', Empty: {}, Y: 'y' }, Other: { Same: {} } },
    favorites: {}, '⭐️': {}, '已插入': {}
});
const path = ['B', 'Same'];
const entry = { kind: 'tag', name: 'X', value: 'identical', path };
const edit = { ...entry, type: 'edit', newName: 'New', newValue: 'new' };

test('duplicate tag + category paths: exact CRUD, no mutation, rename preserves position', () => {
    const original = fixture();
    let data = editTagTree(original, edit);
    assert.deepEqual(Object.keys(data.B.Same), ['New', 'Empty', 'Y']);
    assert.equal(data.B.Same.New, 'new');
    data = editTagTree(data, { kind: 'category', path: ['B'], type: 'edit', name: 'Same', newName: 'Now' });
    assert.equal(data.B.Now.New, 'new');
    assert.deepEqual(data.B.Other, { Same: {} });
    data = editTagTree(data, { kind: 'category', path: ['B'], type: 'delete', name: 'Now' });
    assert.deepEqual(data.B, { Other: { Same: {} } });
    data = editTagTree(data, { kind: 'category', path: ['B'], type: 'add', name: 'Same' });
    data = editTagTree(data, { ...entry, type: 'add' });
    data = editTagTree(data, { ...entry, type: 'delete' });
    assert.deepEqual(data.B.Same, {});
    assert.deepEqual(data.A, original.A);
    assert.deepEqual(original, fixture());
});

test('empty root, punctuation, reserved JS keys and exact inserted matches', () => {
    const keys = ['__proto__', 'a > b/"c[1]', 'hasOwnProperty'];
    let data = {};
    keys.forEach((name, i) => { data = editTagTree(data, { kind: 'category', path: keys.slice(0, i), name, type: 'add' }); });
    data = editTagTree(data, { ...entry, path: keys, type: 'add', name: 'constructor' });
    assert.deepEqual(uniqueTagPath(data, 'constructor', entry.value), keys);
    assert.deepEqual(uniqueTagPath(fixture(), 'root', 'r'), []);
    assert.equal(uniqueTagPath(fixture(), 'X', 'identical'), null);
    assert.equal(uniqueTagPath(fixture(), 'X', 'wrong'), null);
    assert.deepEqual(editTagTree({ one: 'v' }, { type: 'delete', kind: 'tag', name: 'one', value: 'v', path: [] }), {});
});

test('cross-group move is atomic and sorts only the correct siblings', () => {
    const original = fixture();
    const targetPath = ['B', 'Other', 'Same'];
    const move = { ...entry, type: 'move', targetPath, order: ['X'] };
    const data = editTagTree(original, move);
    assert.deepEqual(data.B.Same, { Empty: {}, Y: 'y' });
    assert.deepEqual(data.B.Other.Same, { X: entry.value });
    assert.deepEqual(data.A, original.A);
    const ordered = editTagTree(original, { kind: 'tag', path, type: 'sort', order: ['Y', 'X'] });
    assert.deepEqual(Object.keys(ordered.B.Same), ['Y', 'Empty', 'X']);
    const tabs = editTagTree(original, { kind: 'category', path: [], type: 'sort', order: ['B', 'A', '已插入', '⭐️', 'favorites'] });
    assert.deepEqual(Object.keys(tabs), ['root', 'B', 'A', '已插入', '⭐️', 'favorites']);
    for (const change of [
        { ...move, targetPath: ['A', 'Same'] }, { ...move, order: [] }, { ...edit, newName: 'Empty' },
        { ...edit, newName: 'Y' }, { ...edit, path: ['Same'] }, { ...edit, value: 'wrong' },
        { ...entry, type: 'add', name: '__placeholder__' }, { ...entry, type: 'add', name: '__empty__' },
        { ...edit, path: null }, { ...edit, path: ['constructor'] }, { ...edit, path: ['__proto__'] },
        ...[['X', 'X'], ['Empty', 'X'], ['Y']].map(order => ({ kind: 'tag', path, type: 'sort', order }))
    ]) assert.throws(() => editTagTree(original, change));
    for (const invalid of [null, [], { ok: null }, { '': {} }, { x: 2 }, { y: [] }, new Date()]) {
        assert.throws(() => paths.requireTagTree(invalid), { code: 'CSV_INVALID' });
    }
    assert.deepEqual(original, fixture());
});

// Minimal DOM surface for the real popup handlers. Only the host imports and the scheduler are stubbed.
class Element {
    constructor(tag) { this.tag = tag; }
    children = []; style = {}; dataset = {}; events = {}; value = ''; isConnected = true;
    classes = new Set();
    set className(names) { this.classes = new Set(names.split(' ')); }
    classList = {
        add: name => this.classes.add(name), remove: name => this.classes.delete(name),
        contains: name => this.classes.has(name), toggle: (name, enabled) => enabled ? this.classes.add(name) : this.classes.delete(name)
    };
    setAttribute(key, value) { this.dataset[key.slice(5)] = value; }
    getAttribute(key) { return this.dataset[key.slice(5)]; }
    appendChild(child) { child.parentElement = this; this.children.push(child); }
    append(...children) { children.forEach(c => this.appendChild(c)); }
    replaceChildren() { this.children.length = 0; }
    remove() { const a = this.parentElement.children; a.splice(a.indexOf(this), 1); }
    insertBefore(el, next) { el.parentElement = this; this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, el); }
    matches(selector) { return selector.startsWith('.') ? selector.slice(1).split('.').every(name => this.classes.has(name)) : this.tag === selector; }
    querySelectorAll(selector) { return this.children.flatMap(el => [...(el.matches(selector) ? [el] : []), ...el.querySelectorAll(selector)]); }
    querySelector(selector) { return this.querySelectorAll(selector)[0]; }
    closest(selector) { return this.matches(selector) ? this : this.parentElement?.closest(selector); }
    contains(item) { return this === item || this.children.some(child => child.contains(item)); }
    get nextElementSibling() { const list = this.parentElement.children; return list[list.indexOf(this) + 1]; }
    addEventListener(event, fn) { this.events[event] = fn; }
    fire(event, target = this) { return this.events[event]({ target, currentTarget: this, preventDefault() {}, stopPropagation() {} }); }
    getBoundingClientRect() { return { left: 0, right: 10 }; }
}
const raw = readFileSync(new URL('../js/modules/tag.js', import.meta.url), 'utf8');
const source = raw.replace(/^import .+;$/gm, '').replace('export { TagManager };', 'return TagManager;');
const tick = () => new Promise(resolve => setImmediate(resolve));
async function popup(overrides = {}) {
    const state = { saves: [], alerts: [], favorites: { Different: { X: 'identical' } } };
    const resources = {
        getIcon() {}, getSortable: () => class { constructor(el, options) { el.sortable = options; } destroy() {} },
        getTagFileList: () => ['one.csv', 'two.csv'], getSelectedTagFile: () => 'one.csv',
        setSelectedTagFile: () => true, getFavorites: () => state.favorites,
        loadTagsSnapshot: () => ({ version: 'v1', data: fixture() }),
        saveTagsSnapshot(...args) { state.saves.push(args); return { version: 'v2' }; }, ...overrides
    };
    const cache = new Map();
    const imports = {
        ...paths, ResourceManager: resources, tUI: s => s, logger: { debug() {}, error() {}, warn() {} },
        app: { extensionManager: { toast: { add: alert => state.alerts.push(alert) } } },
        CacheService: cache, TagCacheService: { getTagCache: () => new Map() }, UIToolkit: { _findMapping() {}, addIconToButton() {} },
        EventManager: { addDOMListener(el, name, fn) { el.addEventListener(name, fn); return () => delete el.events[name]; } },
        PopupManager: { showPopup(options) { state.popup = options; return true; }, closeAllPopups() { state.popup.onClose(); } },
        showContextMenu({ items }) { state.menu = items; },
        createConfirmPopup(options) { state.confirm = options; state.form = new Element('form'); options.renderFormContent?.(state.form); },
        document: Object.assign(new Element('document'), { createElement: tag => new Element(tag) }),
        ResizeObserver: class { observe() {} disconnect() {} }, requestAnimationFrame: fn => fn(),
        setTimeout(fn, ms) { if (!ms) queueMicrotask(fn); }
    };
    const manager = compileFunction(source, Object.keys(imports), { filename: 'tag.js' })(...Object.values(imports));
    await manager.showTagPopup({ nodeId: 'n', inputId: 'i' });
    await tick();
    const view = manager.popupInstance;
    assert.ok(view && manager.page, JSON.stringify(state.alerts));
    return { manager, view, resources, state };
}

test('root, special names, nested search, reference menus and exact submit from real UI handlers', async () => {
    const { manager, view, state } = await popup();
    assert.deepEqual(view.querySelectorAll('.csv-category-tab').map(el => el.textContent), ['A', 'B', 'favorites', '⭐️', '已插入']);
    assert.equal(view.querySelector('.tag_item').dataset.path, '[]');
    const input = view.querySelector('.popup_search_input');
    input.value = 'identical';
    manager._handleSearch(input.value);
    const found = view.querySelectorAll('.search_result_tag_item');
    assert.deepEqual(found.map(el => [el.dataset.source, JSON.parse(el.dataset.path)]), [
        ['csv', ['A', 'Same']], ['csv', path], ['favorites', ['Different']]
    ]);
    view.fire('contextmenu', found[2]);
    assert.deepEqual(state.menu.map(x => x.label), ['取消收藏']);
    manager._showContextMenu({}, { dataset: { source: 'inserted', name: 'X', value: 'identical' } });
    assert.equal(state.menu.length, 1);
    manager._showContextMenu({}, { dataset: { source: 'inserted', name: 'root', value: 'r' } });
    assert.ok(state.menu.find(x => x.label === '编辑标签'));
    view.fire('contextmenu', found[1]);
    state.menu.find(x => x.label === '编辑标签').onClick();
    const field = state.form.querySelector('input');
    field.value = 'Y';
    assert.equal(await state.confirm.onConfirm(), false);
    assert.equal(field.value, 'Y');
    assert.equal(state.saves.length, 0);
    field.value = 'New';
    assert.equal(await state.confirm.onConfirm(), true);
    assert.equal(manager.page.data.A.Same.X, 'identical');
    assert.equal(manager.page.data.B.Same.New, 'identical');
    assert.equal(state.saves[0][2], 'v1');
    assert.equal(manager.page.version, 'v2');
    assert.equal(input.value, 'identical');
    assert.equal(view.querySelectorAll('.search_result_tag_item').length, 3);
    assert.equal(await state.confirm.onConfirm(), false); // old form cannot borrow v2
    assert.equal(state.saves.length, 1);
});

test('failed refresh, failed file switch and old async completion cannot replace live data', async () => {
    const { manager, view, resources, state } = await popup();
    const old = manager.page;
    const refresh = view.querySelector('.pi-refresh').parentElement;
    const second = view.querySelectorAll('.pa-context-menu-item')[1];
    const original = view.querySelector('.tag_item');
    resources.loadTagsSnapshot = () => ({ version: 'v2', data: [] });
    await refresh.fire('click');
    assert.equal(manager.page, old);
    assert.equal(view.querySelector('.tag_item'), original);
    resources.loadTagsSnapshot = () => ({ version: 'v3', data: {} });
    resources.setSelectedTagFile = () => false;
    await second.fire('click');
    assert.equal(manager.page, old);
    assert.equal(view.querySelector('.popup_csv_selector').children[0].textContent, 'one');
    resources.setSelectedTagFile = () => true;
    await second.fire('click');
    assert.equal(manager.page.filename, 'two.csv');
    assert.deepEqual(manager.page.data, {});
    assert.ok(view.querySelector('.add_subcategory_button'));
    assert.equal(await manager._commit(old, edit), false);
    assert.equal(state.saves.length, 0);
    let resolve;
    resources.loadTagsSnapshot = () => new Promise(done => { resolve = done; });
    const loading = refresh.fire('click');
    manager.hideTagPopup();
    resolve({ version: 'v4', data: fixture() });
    await loading;
    assert.equal(manager.page, null);
    assert.equal(manager.sortables.length, 0);
});

test('drag failure restores exact original DOM index; one request carries both move and order', async () => {
    const { manager, view, resources, state } = await popup();
    const old = manager.page;
    view.querySelectorAll('.csv-category-tab')[1].fire('click');
    await tick();
    const groups = view.querySelectorAll('.tag_category_container');
    const from = groups.find(el => el.dataset.sortableCategory === JSON.stringify(path));
    const to = groups.find(el => el.dataset.sortableCategory === JSON.stringify(['B', 'Other', 'Same']));
    const item = from.children[0];
    const drag = () => {
        item.remove();
        to.appendChild(item);
        return from.sortable.onEnd({ from, to, item, oldIndex: 0, newIndex: 0 });
    };
    const save = resources.saveTagsSnapshot;
    resources.saveTagsSnapshot = () => { throw paths.tagError('CSV_CONFLICT'); };
    await drag();
    assert.equal(from.children[0], item);
    assert.equal(to.children.length, 0);
    assert.equal(manager.page, old);
    assert.deepEqual(manager.page.data, fixture());
    assert.equal(state.alerts.at(-1).detail, '文件已更改，请刷新后重试');
    resources.saveTagsSnapshot = save;
    await drag();
    assert.equal(state.saves.length, 1);
    assert.deepEqual(manager.page.data.B.Other.Same, { X: 'identical' });
    assert.equal(manager.page.data.A.Same.X, 'identical');
});

test('busy submit is rejected; completing after close does not overwrite a new popup', async () => {
    let resolve;
    const { manager, state } = await popup({ saveTagsSnapshot: () => new Promise(done => { resolve = done; }) });
    const old = manager.page;
    const pending = manager._commit(old, edit);
    assert.equal(await manager._commit(old, edit), false);
    assert.deepEqual(old.data, fixture());
    manager.hideTagPopup();
    await manager.showTagPopup({ nodeId: 'n2' });
    await tick();
    const next = manager.page;
    assert.ok(next && next !== old);
    resolve({ version: 'v2' });
    await pending;
    assert.equal(manager.page, next);
    assert.equal(manager.page.version, 'v1');
    assert.equal(state.alerts.some(alert => alert.severity === 'success'), false);
});

test('right-click subcategory edits and deletes use the rendered path, including empty siblings', async () => {
    const { manager, view, state } = await popup();
    view.querySelectorAll('.csv-category-tab')[1].fire('click');
    await tick();
    const header = names => view.querySelectorAll('.tag_accordion').find(el => el.dataset.path === JSON.stringify(names))
        .querySelector('.tag_accordion_header');
    header(['B', 'Other', 'Same']).fire('contextmenu');
    state.menu.find(item => item.label === '修改名称').onClick();
    state.form.querySelector('input').value = 'Renamed';
    assert.equal(await state.confirm.onConfirm(), true);
    assert.deepEqual(manager.page.data.B.Other, { Renamed: {} });
    assert.deepEqual(manager.page.data.B.Same, fixture().B.Same);
    header(['B', 'Other', 'Renamed']).fire('contextmenu');
    state.menu.find(item => item.label === '删除分类').onClick();
    assert.match(state.confirm.message, /one\.csv > B > Other > Renamed/);
    assert.equal(await state.confirm.onConfirm(), true);
    assert.deepEqual(manager.page.data.B.Other, {});
    assert.deepEqual(state.saves.map(args => args[2]), ['v1', 'v2']);
});

test('favorites outage leaves CSV usable, blocks favorite writes and recovers on refresh', async () => {
    const { manager, view, resources, state } = await popup({ getFavorites: async () => { throw new Error('offline'); } });
    assert.ok(manager.page.favoritesUnavailable);
    view.fire('contextmenu', view.querySelector('.tag_item'));
    assert.ok(!state.menu.some(item => item.label === '收藏标签'));
    assert.ok(state.menu.some(item => item.label === '编辑标签'));
    assert.equal(await manager._commit(manager.page, edit), true);
    assert.equal(state.saves.length, 1);
    let writes = 0;
    resources.addFavorite = () => ++writes;
    assert.equal(await manager._commit(manager.page, { type: 'favorite', name: 'New', value: 'new' }, true), false);
    assert.equal(writes, 0);
    resources.getFavorites = () => state.favorites;
    await view.querySelector('.pi-refresh').parentElement.fire('click');
    assert.ok(!manager.page.favoritesUnavailable);
    assert.deepEqual(manager.page.favorites, state.favorites);
});

test('favorite removal uses the referenced file and does not write to the current CSV', async () => {
    const { manager, view, resources, state } = await popup();
    view.querySelector('.popup_tab').fire('click');
    await tick();
    const favorite = view.querySelectorAll('.tag_item').find(el => el.dataset.source === 'favorites');
    const calls = [];
    resources.removeFavorite = (...args) => { calls.push(args); state.favorites = { Different: {} }; return true; };
    view.fire('contextmenu', favorite);
    assert.equal(await state.menu[0].onClick(), true);
    assert.deepEqual(calls, [['identical', 'Different']]);
    assert.deepEqual(manager.page.favorites, state.favorites);
    assert.equal(state.saves.length, 0);
    assert.equal(manager.page.version, 'v1');
});

test('favorites honor exact aliases, keep unrelated fields and reject stale ordering', async () => {
    const favorites = { one: { a: 'x', b: 'x' }, two: { a: 'x' }, legacy: 'x' };
    const { manager, state, resources } = await popup({ getFavorites: () => favorites });
    const writes = [];
    resources.refreshUserTagData = () => ({ favorites, unrelated: 'keep' });
    resources.saveUserTags = data => { writes.push(data); return true; };
    const old = manager.page;
    const sort = { type: 'sort', kind: 'tag', path: ['one'], order: ['b', 'a'] };
    assert.equal(await manager._commit(old, sort, true), true);
    assert.deepEqual(Object.keys(writes[0].favorites.one), ['b', 'a']);
    assert.equal(await manager._commit(manager.page, sort, true), false);
    const next = manager.page;
    resources.refreshUserTagData = () => ({ favorites: next.favorites, unrelated: 'keep' });
    manager._showContextMenu({}, { dataset: { source: 'favorites', name: 'b', value: 'x', path: '["one"]' } });
    assert.equal(await state.menu[0].onClick(), true);
    assert.deepEqual(writes[1], { unrelated: 'keep', favorites: { one: { a: 'x' }, two: { a: 'x' }, legacy: 'x' } });
    assert.equal(state.saves.length, 0);
});
