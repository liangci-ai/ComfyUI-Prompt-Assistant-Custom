// Offline regression: node --test tests/test_canvas_scheduler.mjs (Node 18+, no npm dependencies).
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';

// Run the real ImageCaption class with a deterministic browser/ComfyUI host and clock.
const source = readFileSync(new URL('../js/modules/imageCaption.js', import.meta.url), 'utf8')
    .replace(/^import .*;$/gm, '').replace(/^export .*;$/gm, '');

function host() {
    const counts = { reads: 0, converts: 0, writes: 0, visibility: 0 };
    const frames = new Map(), intervals = new Map(), timeouts = new Map(), vueNodes = new Map();
    let id = 0;
    function events() {
        const listeners = new Map();
        return {
            addEventListener(key, fn) {
                if (!listeners.has(key)) listeners.set(key, new Set());
                listeners.get(key).add(fn);
            },
            removeEventListener(key, fn) { listeners.get(key)?.delete(fn); },
            fire(key) { listeners.get(key)?.forEach(fn => fn({})); },
            count(key) { return listeners.get(key)?.size || 0; }
        };
    }
    function element() {
        const classes = new Set();
        return {
            style: new Proxy({ setProperty(k, v) { this[k] = String(v); } }, {
                set(target, key, value) { counts.writes++; target[key] = value; return true; }
            }),
            classList: {
                contains: key => classes.has(key),
                add(key) { counts.writes++; classes.add(key); },
                remove(key) { counts.writes++; classes.delete(key); }
            },
            get isConnected() { return this === body || !!this.parentElement?.isConnected; },
            appendChild(el) { el.parentNode = el.parentElement = this; },
            removeChild(el) { el.parentNode = el.parentElement = null; },
            contains(el) { return el === this || !!el?.parentElement && this.contains(el.parentElement); },
            querySelector() { return this.img; }
        };
    }
    const body = element();
    const window = { ...events(), innerWidth: 900, innerHeight: 800, FEATURES: { enabled: true, imageCaption: true } };
    const graph = { _nodes_by_id: {} };
    function node(id, x = 10) {
        return graph._nodes_by_id[id] = {
            id, graph, type: 'LoadImage', imgs: [{}], flags: {}, x,
            getBounding() { return [this.x, 20, 120, 100]; },
            collapse() { this.flags.collapsed = !this.flags.collapsed; return 42; }
        };
    }
    function createCanvas() {
        return {
            graph, ds: { scale: 1, offset: [0, 0] }, canvas: {
                ...events(), getBoundingClientRect() {
                    counts.reads++;
                    return { left: 30, top: 40, width: 800, height: 600 };
                }
            },
            onDrawBackground(n) { assert.equal(this.graph, graph); return n; },
            convertOffsetToCanvas([x, y]) {
                counts.converts++;
                return [(x + this.ds.offset[0]) * this.ds.scale, (y + this.ds.offset[1]) * this.ds.scale];
            }
        };
    }
    const canvas = createCanvas();
    const app = { canvas, ui: { settings: { getSettingValue() {} } } };
    const nodeMountService = {
        isVueNodesMode: () => !!app.vue,
        findImageNodeContainer: node => ({ container: vueNodes.get(node.id) })
    };
    const errors = [];
    const manager = runInNewContext(`${source}\nimageCaption`, {
        app, window, document: { body, querySelector: () => null }, nodeMountService,
        RENDER_MODE: { VUE_NODES: 'vue', LITEGRAPH: 'litegraph' },
        ANCHOR_POSITION: {}, PopupManager: {}, buttonMenu: {}, ResourceManager: { getIcon() {} },
        AssistantContainer: class {
            constructor() { this.isCollapsed = true; this.hoverArea = element(); }
            render() { return element(); }
            restoreOrder() {} updateDimensions() {} destroy() {}
            expand() { this.isCollapsed = false; } collapse() { this.isCollapsed = true; }
        },
        logger: { log() {}, debug() {}, warn(e) { errors.push(e); }, error(e) { errors.push(typeof e === 'function' ? e() : e); } },
        requestAnimationFrame(fn) { frames.set(++id, fn); return id; }, cancelAnimationFrame: key => frames.delete(key),
        setInterval(fn, ms) { intervals.set(++id, { fn, ms }); return id; }, clearInterval: key => intervals.delete(key),
        setTimeout(fn, ms) { timeouts.set(++id, { fn, ms }); return id; }, clearTimeout: key => timeouts.delete(key)
    });
    manager.addFunctionButtons = a => { a.buttons.caption = element(); };
    const update = manager.updateAssistantVisibility.bind(manager);
    manager.updateAssistantVisibility = (...args) => { counts.visibility++; return update(...args); };
    function flush() {
        assert.equal(frames.size, 1);
        const callbacks = [...frames.values()];
        frames.clear();
        callbacks.forEach(fn => fn());
        assert.deepEqual(errors, []);
    }
    function tick() { intervals.forEach(t => t.fn()); flush(); }
    return { window, manager, graph, canvas, node, app, createCanvas, body, element, vueNodes,
        counts, intervals, timeouts, frames, flush, tick };
}

test('100 assistants: coalesce events, cull offscreen nodes, avoid unchanged writes, release hooks', t => {
    const { node, manager, canvas, counts, window, frames, intervals, timeouts, flush, tick } = host();
    const original = canvas.onDrawBackground;
    const nodes = Array.from({ length: 100 }, (_, i) => node(i + 1, i < 25 ? 10 : 2000));
    const collapse = nodes[0].collapse;
    const assistants = nodes.map(n => manager.createAssistant(n));
    assert.equal(intervals.size, 1);
    assert.equal([...intervals.values()][0].ms, 500);
    assert.equal(window.count('resize'), 1);
    assert.equal(canvas.canvas.count('touchmove'), 1);
    assert.equal(canvas.canvas.count('wheel'), 1);
    assert.equal(timeouts.size, 0);
    flush();
    assert.equal(counts.reads, 1);
    assert.equal(counts.converts, 25);
    assert.equal(counts.visibility, 25);
    assert.equal(assistants[0].element.style.left, '46px');
    assert.equal(assistants[0].element.style.bottom, '646px');
    assert.equal(assistants[99].element.style.display, 'none');
    const before = { ...counts };
    for (let i = 0; i < 100; i++) {
        assert.equal(canvas.onDrawBackground(i), i);
        canvas.ds.onModified(); canvas.onNodeMoved(nodes[0]); nodes[0].onNodeMoved();
        canvas.canvas.fire('wheel'); canvas.canvas.fire('touchmove'); window.fire('resize');
    }
    flush();
    const diff = Object.fromEntries(Object.keys(counts).map(k => [k, counts[k] - before[k]]));
    assert.deepEqual(diff, { reads: 1, converts: 25, writes: 0, visibility: 0 });
    t.diagnostic(`700 events -> 1 frame; 100 nodes (25 visible): ${JSON.stringify(diff)}`);
    tick();
    assert.equal(counts.writes, before.writes);
    manager.cleanup(1);
    assert.equal(nodes[0].collapse, collapse);
    assert.equal(intervals.size, 1);
    canvas.ds.onModified();
    manager.cleanup();
    assert.equal(canvas.onDrawBackground, original);
    assert.equal(canvas.ds.onModified, undefined);
    assert.equal(canvas.canvas.count('touchmove') + canvas.canvas.count('wheel') + window.count('resize'), 0);
    assert.equal(frames.size + intervals.size + timeouts.size, 0);
});

test('move, re-entry, resize, graph switches, collapse, active buttons and asynchronous images', () => {
    const { node, manager, canvas, graph, window, flush, tick, timeouts } = host();
    const n = node(1);
    const a = manager.createAssistant(n);
    const style = a.element.style;
    flush();
    n.x = 1500; n.onNodeMoved(); flush();
    assert.equal(style.display, 'none');
    canvas.ds.offset[0] = -1400; canvas.ds.onModified(); flush();
    assert.equal(style.display, 'flex');
    assert.equal(style.left, '136px');
    window.innerHeight = 600; window.fire('resize'); flush();
    assert.equal(style.bottom, '446px');
    assert.equal(n.collapse(), 42); flush();
    assert.equal(style.display, 'none');
    a.buttons.caption.classList.add('button-processing'); tick();
    assert.equal(style.display, 'flex');
    assert.equal(a.isCollapsed, false);
    canvas.graph = { _nodes_by_id: {} }; tick();
    assert.equal(style.display, 'none');
    canvas.graph._nodes_by_id[1] = { ...n, graph: canvas.graph };
    style.display = 'flex'; // Feature settings can overwrite display externally.
    tick();
    assert.equal(a.node, n);
    assert.equal(style.display, 'none');
    canvas.graph = graph; tick();
    assert.equal(style.display, 'flex');
    a.buttons.caption.classList.remove('button-processing'); n.collapse();
    n.imgs.length = 0; flush();
    assert.equal(style.display, 'none');
    assert.equal(timeouts.size, 0);
    n.imgs.push({}); tick();
    assert.equal(style.display, 'flex');
    canvas.ds.scale = 0.5; tick();
    assert.equal(style.display, 'none');
    manager._updateAssistantActiveState(a, true);
    assert.equal(style.display, 'flex');
    manager._updateAssistantActiveState(a, false);
    assert.equal(style.display, 'none');
    canvas.ds.scale = 1.5; canvas.canvas.fire('wheel'); flush();
    assert.equal(style.display, 'flex');
    assert.equal(style['--assistant-scale'], '1.5');
    manager.cleanup();
});

test('Vue image detection, virtualized remount and canvas replacement do not duplicate bindings', () => {
    const { app, vueNodes, element, body, node, manager, canvas, counts, createCanvas, tick, flush } = host();
    app.vue = true;
    const n = node(1);
    n.imgs = [];
    const parent = element();
    body.appendChild(parent); vueNodes.set(n.id, parent);
    const a = manager.createAssistant(n);
    flush();
    assert.equal(a.element.parentElement, parent);
    assert.equal(a.element.style.display, 'none');
    parent.img = { src: 'loaded.png' }; tick();
    assert.equal(a.element.style.display, 'flex');
    body.removeChild(parent); vueNodes.delete(n.id); tick();
    assert.equal(a.element.style.display, 'none');
    const replacement = element();
    replacement.img = parent.img; body.appendChild(replacement); vueNodes.set(n.id, replacement);
    app.canvas = createCanvas(); tick();
    assert.equal(a.element.parentElement, replacement);
    assert.equal(a.element.style.display, 'flex');
    assert.equal(counts.reads + counts.converts, 0);
    assert.equal(canvas.canvas.count('wheel'), 0);
    assert.equal(app.canvas.canvas.count('wheel'), 1);
    const laterHook = () => 900;
    app.canvas.onDrawBackground = laterHook;
    manager.cleanup();
    assert.equal(app.canvas.onDrawBackground, laterHook);
    assert.equal(app.canvas.canvas.count('wheel'), 0);
});

test('same-position Vue/LiteGraph switches restore coordinates; pending initial frame cancels cleanly', () => {
    const { app, node, manager, body, element, vueNodes, flush, tick, frames, intervals } = host();
    const n = node(1);
    const a = manager.createAssistant(n);
    flush();
    assert.equal(a.element.style.left, '46px');
    app.vue = true;
    const parent = element(); body.appendChild(parent); vueNodes.set(n.id, parent);
    tick();
    assert.equal(a.element.style.left, 'auto');
    app.vue = false; tick();
    assert.equal(a.element.parentElement, body);
    assert.equal(a.element.style.left, '46px');
    assert.equal(a.element.style.bottom, '646px');
    manager.cleanup();
    manager.createAssistant(n);
    assert.equal(frames.size, 1);
    manager.cleanup();
    assert.equal(frames.size + intervals.size, 0);
});

test('late initialization/removal for an old node cannot claim or remove a recycled ID', () => {
    const { manager, node, window, flush, intervals } = host();
    const original = node(5);
    const old = manager.createAssistant(original);
    flush();
    const next = node(5);
    manager.checkAndSetupNode(next);
    flush();
    assert.equal(old.isDestroyed, true);
    const current = manager.constructor.getInstance(5);
    assert.equal(current._initialNode, next);
    manager.checkAndSetupNode(original);
    manager.cleanup(5, false, original);
    window.PROMPT_ASSISTANT_WORKFLOW_SWITCHING = true;
    manager.cleanup(5, false, original);
    assert.equal(current.isDestroyed, false);
    assert.equal(manager.constructor.getInstance(5), current);
    manager.cleanup(5, false, next);
    assert.equal(current.isDestroyed, true);
    assert.equal(intervals.size, 0);
});
