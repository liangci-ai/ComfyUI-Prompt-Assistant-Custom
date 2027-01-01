import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../js/node/imageCaptionDynamicInputs.js', import.meta.url), 'utf8');
let migrate;
runInNewContext(source.replace(/^import .*;$/m, ''), {
    app: { registerExtension(ext) { migrate = ext.beforeConfigureGraph; } },
});
const image = (name, link) => ({ name, type: 'IMAGE', link });
function legacy() {
    return { id: 20, type: 'ImageCaptionNode', inputs: [image('image', 0)],
        widgets_values: ['模板', true, '规则', '提示', '视觉模型', false, 12345, 'increment'] };
}

test('2.0.6 单图：按新位置补默认值，保留命名数据和连线', () => {
    const node = legacy();
    node.widgets_values_named = { seed: 12345, custom_rule: true };
    const graph = { nodes: [node], links: [[0, 1, 0, 20, 0, 'IMAGE']] };
    migrate(graph);
    assert.deepEqual(node.inputs, [image('images.image_0', 0)]);
    assert.deepEqual([...node.widgets_values], ['合并（一次调用）', '模板', true, '规则', '提示',
        '自动（推荐）', 1024, 75, '视觉模型', '默认（不干预）', false, 12345, 'increment', '跟随设置']);
    assert.deepEqual(node.widgets_values_named, { seed: 12345, custom_rule: true });
    assert.deepEqual(graph.links, [[0, 1, 0, 20, 0, 'IMAGE']]);
});

test('2.0.7 九图：控件连线夹在图片之间；子图、空口、再次导入', () => {
    const node = legacy();
    node.inputs.push({ name: 'user_prompt', type: 'STRING', widget: { name: 'user_prompt' }, link: 1 });
    for (let n = 2; n <= 9; n++) node.inputs.push(image(`image${n}`, n));
    const links = node.inputs.map(({ type, link }, i) => ({ id: link, origin_id: i + 1,
        origin_slot: 0, target_id: node.id, target_slot: i, type }));
    const saved = structuredClone(links);
    const empty = legacy();
    empty.inputs.push(image('image2', null));
    const graph = { nodes: [empty], definitions: { subgraphs: [{ nodes: [node], links }] } };
    migrate(graph);
    assert.deepEqual(links, saved);
    for (const { id, target_slot } of links) {
        const slot = node.inputs[target_slot];
        assert.equal(slot.link, id);
        assert.equal(slot.name, id === 1 ? 'user_prompt' : `images.image_${id ? id - 1 : 0}`);
    }
    assert.deepEqual(empty.inputs[1], image('images.image_1', null));
    const once = JSON.stringify(graph);
    migrate(graph);
    assert.equal(JSON.stringify(graph), once);
});

test('定制版原生 16 口、混合、重复及未知布局原样保留', () => {
    const graph = { nodes: [
        { ...legacy(), type: 'OtherNode' },
        { ...legacy(), inputs: [image('images.image_0', 0), image('images.image_15', 1)] },
        { ...legacy(), inputs: [image('image', 0), image('images.image_0', 1)] },
        { ...legacy(), inputs: [image('image', 0), image('image', 1)] },
        { ...legacy(), inputs: [image('image', 0), image('image10', 1)] },
        { ...legacy(), widgets_values: ['合并（一次调用）', ...legacy().widgets_values] },
        { ...legacy(), widgets_values: { rule: '模板' } },
        { ...legacy(), widgets_values: Array(8).fill(null) },
    ] };
    const before = structuredClone(graph);
    migrate(graph);
    assert.deepEqual(graph, before);
});
