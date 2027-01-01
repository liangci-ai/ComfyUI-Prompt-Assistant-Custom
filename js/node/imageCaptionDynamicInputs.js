import { app } from '../../../../scripts/app.js';

// 原版 2.0.6 单图和 2.0.7 多图的控件顺序相同。仅转换可明确识别的保存态。
const oldWidgets = ['rule', 'custom_rule', 'custom_rule_content', 'user_prompt',
    'vlm_service', 'ollama_auto_unload', 'seed', 'control_after_generate'];
const oldImage = /^image(?:[2-9])?$/;

function migrateCaption(node) {
    if (node?.type !== 'ImageCaptionNode' || !Array.isArray(node.inputs)) return;
    const { inputs, widgets_values: values, widgets_values_named: named } = node;
    if (!inputs.some(slot => slot?.name === 'image')) return;
    // 旧版可选图片可能在控件输入之后，不按 inputs 下标推导图号。
    const seen = new Set();
    for (const slot of inputs) {
        if (!slot || seen.has(slot.name)) return;
        seen.add(slot.name);
        if (oldImage.test(slot.name)) {
            if (slot.type !== 'IMAGE' || slot.widget) return;
        } else if (!oldWidgets.includes(slot.name)) return;
    }
    if (named != null && (typeof named !== 'object' || Array.isArray(named) ||
        Object.keys(named).some(name => !oldWidgets.includes(name)))) return;

    if (values != null && !Array.isArray(values)) return;
    if (values?.length) {
        if (values.length !== oldWidgets.length) return;
        const [rule, custom, content, prompt, service, unload, seed, control] = values;
        if (![rule, content, prompt, service, control].every(v => typeof v === 'string') ||
            typeof custom !== 'boolean' || typeof unload !== 'boolean' || !Number.isInteger(seed)) return;
        node.widgets_values = [
            '合并（一次调用）', rule, custom, content, prompt, '自动（推荐）', 1024, 75,
            service, '默认（不干预）', unload, seed, control, '跟随设置',
        ];
    }
    // 保留保存态的槽顺序、link ID、target_slot。原生 Autogrow 按名称补组头/空口，
    // 再由前端 realignInputLinkSlots 对齐运行时的槽位，避免二次偏移。
    for (const slot of inputs) {
        if (oldImage.test(slot.name)) {
            const index = slot.name === 'image' ? 0 : Number(slot.name.slice(5)) - 1;
            slot.name = `images.image_${index}`;
        }
    }
}

function migrateGraph(graph) {
    if (Array.isArray(graph?.nodes)) graph.nodes.forEach(migrateCaption);
    const subgraphs = graph?.definitions?.subgraphs;
    if (Array.isArray(subgraphs)) subgraphs.forEach(migrateGraph);
}

app.registerExtension({
    name: 'Comfy.PromptAssistant.LegacyImageCaption',
    beforeConfigureGraph: migrateGraph,
});
