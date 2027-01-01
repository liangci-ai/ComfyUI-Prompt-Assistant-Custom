// Offline: node --test tests/test_assistant_lifecycle.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';

const source = path => readFileSync(new URL(`../js/${path}.js`, import.meta.url), 'utf8')
    .replace(/^(?:import|export) .*;\s*$/gm, '');
const logger = { debug() {}, error: assert.fail };

test('node removal releases UI only, even with reused IDs and underscores in the graph name', () => {
    const storage = new Map();
    const localStorage = {
        getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value),
        removeItem: key => storage.delete(key)
    };
    const app = { graph: { _workflow_id: 'graph_a' } };
    const window = { PromptAssistantInputWidgetMap: {} };
    const { manager, instances, history, tags } = runInNewContext(`
        ${source('services/cache')}
        ${source('modules/PromptAssistant')}
        ;({ manager: promptAssistant, instances: PromptAssistant.instances,
            history: HistoryCacheService, tags: TagCacheService })`, {
        logger, localStorage, app, window, PopupManager: {}, UIToolkit: { updateUndoRedoButtonState() {} }
    });
    const inputId = 'positive_text';
    const released = [];
    function mount(workflow) {
        app.graph._workflow_id = workflow;
        const node = { id: 12, graph: { id: workflow } };
        const key = manager._getAssistantKey(node, inputId);
        const widget = { nodeId: node.id, inputId, _initialNode: node, _inputEventsBound: true,
            inputEl: { value: 'second' }, container: { destroy: () => released.push(key) } };
        instances.set(key, widget);
        window.PromptAssistantInputWidgetMap[key] = { widget };
        manager._initializeInputElBindings(widget, {}, node, inputId);
        return node;
    }
    history.addHistory({ node_id: 12, input_id: inputId, content: 'first', operation_type: 'input' });
    const a = mount('graph_a');
    tags.addTag(12, inputId, 'tree', {});
    const b = mount('graph_b');
    const saved = [...storage];
    manager.cleanup('12', false, a);
    manager.cleanup(12, true, a);
    assert.deepEqual(released, ['graph_a_12_positive_text']);
    assert.equal(instances.size, 1);
    assert.deepEqual(Object.keys(window.PromptAssistantInputWidgetMap), ['graph_b_12_positive_text']);
    history.undoStates.clear(); // page refresh, localStorage retained
    mount('graph_a');
    assert.equal(history.undo(12, inputId), 'first');
    assert.equal(history.redo(12, inputId), 'second');
    assert.ok(tags.getTagCache(12, inputId).has('tree'));
    window.PROMPT_ASSISTANT_WORKFLOW_SWITCHING = true;
    manager.cleanup(12, false, b);
    manager.cleanup();
    assert.equal(instances.size, 0);
    assert.deepEqual(Object.keys(window.PromptAssistantInputWidgetMap), []);
    assert.deepEqual([...storage], saved);
    history.clearAllHistory();
    tags.clearAllTagCache();
    assert.equal(history.getAllHistory().length, 0);
    assert.equal(tags.getTagStats().total, 0);
});

test('the installed version ignores stale globals, retries on failure and coalesces requests', async () => {
    const origin = 'http://example.invalid';
    const window = { PromptAssistant_Version: '1.0.0', location: { origin } };
    const responses = ['unknown', '2.4.1'];
    const requests = [];
    const api = runInNewContext(source('services/api').replace('import.meta.url',
        JSON.stringify(`${origin}/extensions/local-copy/js/services/api.js`)) + '\nAPIService', {
        window, logger, URL, api: { apiURL: path => `/api${path}` }, fetch: async (url, options) => {
            requests.push([url, options.cache]);
            return { ok: true, json: async () => ({ version: responses.shift() }) };
        }
    });
    assert.equal(await api.getPluginVersion(), null);
    const pending = api.getPluginVersion();
    assert.equal(api.getPluginVersion(), pending);
    assert.equal(await pending, '2.4.1');
    assert.equal(await api.getPluginVersion(), '2.4.1');
    assert.equal(window.PromptAssistant_Version, '2.4.1');
    assert.deepEqual(requests, Array(2).fill([`${origin}/api/local-copy/api/version`, 'no-store']));
});

test('native fetch uses the host prefix once; fetchApi still gets the unprefixed route', () => {
    const origin = 'https://example.invalid';
    const host = { apiURL: path => `/comfy/api${path}` };
    const service = runInNewContext(source('services/api').replace('import.meta.url',
        JSON.stringify(`${origin}/comfy/extensions/renamed/services/api.js`)) + '\nAPIService', {
        window: { location: { origin } }, logger, URL, api: host
    });
    assert.equal(service.getDynamicApiBase(), '/renamed/api');
    assert.equal(service.getApiUrl('services'), `${origin}/comfy/api/renamed/api/services`);
    assert.equal(service.getApiUrl('/renamed/api/config/tags_csv/a%23b.csv'),
        `${origin}/comfy/api/renamed/api/config/tags_csv/a%23b.csv`);
    delete host.apiURL;
    assert.equal(service.getApiUrl('/version'), `${origin}/renamed/api/version`);
});
