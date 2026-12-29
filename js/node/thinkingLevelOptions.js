/**
 * 思考档位动态选项
 *
 * 节点上的「思考档位」是一个普通 Combo（选项值固定在 Python 端，共 8 档）。
 * 这里在节点创建 / 载入工作流 / 服务下拉变化时向后端询问「这个模型允许用哪几档」
 * （后端只读用户自己勾选的 thinking_levels，不做任何模型能力推断），
 * 然后就地改写 widget.options.values，让下拉框只显示用户允许的档位。
 * 没勾选的模型 → 后端返回全部 8 档。
 */

import { APIService } from '../services/api.js';
import { logger } from '../utils/logger.js';
import { app } from '../../../../scripts/app.js';
import { tUI } from '../utils/uiI18n.js';

const THINKING_NODE_NAMES = new Set([
    'PromptExpand',
    'PromptTranslate',
    'ImageCaptionNode',
    'VideoCaptionNode',
]);

const SERVICE_WIDGET_CANDIDATES = ['vlm_service', 'llm_service', 'translate_service'];
const THINKING_WIDGET_NAME = 'thinking_level';

const DEFAULT_LEVEL = '默认（不干预）';


// value -> { expires, levels, note, style }
const capabilityCache = new Map();
const CACHE_TTL_MS = 10 * 60 * 1000;
const revisions = new WeakMap();
const originals = new WeakMap();
const modeNames = { standard: '标准（流式）', json: '标准（非流式）', minimal: '精简（非流式）' };
let globalMode;
let epoch = 0;
window.addEventListener('pa:caption-mode', ({ detail }) => {
    globalMode = detail;
    refreshAllThinkingLevelOptions();
});

function findWidget(node, name) {
    if (!node || !Array.isArray(node.widgets)) return null;
    return node.widgets.find((w) => w && w.name === name) || null;
}

function findServiceWidget(node) {
    for (const name of SERVICE_WIDGET_CANDIDATES) {
        const widget = findWidget(node, name);
        if (widget) return widget;
    }
    return null;
}

async function fetchCapability(value, kind) {
    const key = `${kind}:${value}`;
    const version = epoch;
    const cached = capabilityCache.get(key);
    const now = Date.now();
    if (cached && cached.expires > now) return cached;

    const url = `${APIService.getApiUrl('/thinking_levels')}?kind=${kind}&value=${encodeURIComponent(value)}`;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
        const response = await fetch(url, { signal: controller.signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        const record = {
            expires: now + CACHE_TTL_MS,
            levels: Array.isArray(data.levels) && data.levels.length ? data.levels : [DEFAULT_LEVEL],
            note: typeof data.note === 'string' ? data.note : '',
            style: typeof data.style_label === 'string' ? data.style_label : '',
            provider: data.provider,
            mode: data.caption_mode,
            override: data.caption_override,
        };
        if (version === epoch) capabilityCache.set(key, record);
        return record;
    } catch (error) {
        logger?.warn?.(`[思考档位] 查询能力失败(${value}):`, error);
        // 返回空值，调用方恢复节点注册的完整列表，避免沿用上一个服务的限制。
        return null;
    } finally {
        clearTimeout(timer);
    }
}

/**
 * 把当前模型的可用档位同步到节点的 thinking_level 下拉框。
 * @param {object} node ComfyUI 节点实例
 */
export async function syncThinkingLevelOptions(node) {
    const thinkingWidget = findWidget(node, THINKING_WIDGET_NAME);
    if (!thinkingWidget || !thinkingWidget.options) return;

    if (!originals.has(thinkingWidget)) {
        originals.set(thinkingWidget, { levels: Array.from(thinkingWidget.options.values || []),
            tooltip: thinkingWidget.tooltip || thinkingWidget.options.tooltip || '' });
    }
    const mode = findWidget(node, 'request_mode');
    if (mode && !originals.has(mode)) {
        originals.set(mode, { tooltip: mode.tooltip || mode.options?.tooltip || '' });
    }
    const serviceWidget = findServiceWidget(node);
    const serviceValue = serviceWidget ? String(serviceWidget.value || '') : '';
    const revision = (revisions.get(node) || 0) + 1;
    revisions.set(node, revision);
    const capability = serviceValue ? await fetchCapability(serviceValue, serviceWidget.name === 'vlm_service' ? 'vlm' : 'llm') : null;
    if (revisions.get(node) !== revision || serviceValue !== String(serviceWidget?.value || '') || !node.widgets?.includes(thinkingWidget)) return;
    if (!capability) {
        const original = originals.get(thinkingWidget);
        if (original.levels.length) thinkingWidget.options.values = original.levels.slice();
        thinkingWidget.tooltip = thinkingWidget.options.tooltip = original.tooltip;
        thinkingWidget.label = tUI('思考档位');
        if (mode) {
            mode.label = tUI('请求模式');
            mode.tooltip = originals.get(mode).tooltip;
            if (mode.options) mode.options.tooltip = mode.tooltip;
        }
        node.setDirtyCanvas?.(true, false);
        return;
    }

    const levels = capability.levels.slice();
    const current = String(thinkingWidget.value || '');
    let minimal = false;
    if (mode) {
        const explicit = Object.keys(modeNames).find(key => modeNames[key] === mode.value);
        const native = ['anthropic', 'gemini', 'ollama'].includes(capability.provider);
        const inherited = (capability.override === 'inherit' && globalMode) || capability.mode;
        const effective = native ? 'standard' : explicit || inherited || 'standard';
        minimal = effective === 'minimal';
        const hint = native ? '该服务使用标准流式请求。' : minimal
            ? '精简模式：只发模型与消息，思考、采样和 Token 上限均不发送。节点可覆盖。'
            : '优先级：节点 > API 管理器中的视觉模型 > 此设置。非流式仅适用于 OpenAI 兼容服务。精简模式不发思考、采样和 Token 上限。';
        mode.tooltip = `${tUI(modeNames[effective])} · ${tUI(hint)}`;
        if (mode.options) mode.options.tooltip = mode.tooltip;
        // 不改变字段名、序列化值或控件顺序。切回标准模式可恢复原来的档位。
        mode.label = !explicit || native ? `${tUI('请求模式')} · ${tUI(modeNames[effective])}` : tUI('请求模式');
        thinkingWidget.label = tUI(minimal ? '思考档位（本次忽略）' : '思考档位');
    }
    thinkingWidget.options.values = levels;

    if (!levels.includes(current)) {
        const fallback = levels.includes(DEFAULT_LEVEL) ? DEFAULT_LEVEL : levels[0];
        thinkingWidget.value = fallback;
        logger?.log?.(`[思考档位] 该模型未勾选「${current}」档，已切换为「${fallback}」`);
    }

    const noteParts = [];
    if (capability.style) noteParts.push(`${tUI('思考参数风格')}: ${tUI(capability.style)}`);
    if (capability.note) noteParts.push(tUI(capability.note));
    const note = minimal ? mode.tooltip : noteParts.join('；');
    if (note || thinkingWidget.tooltip) {
        // 两个字段都写：新版前端读 widget.tooltip，旧版读 widget.options.tooltip
        thinkingWidget.tooltip = note;
        if (thinkingWidget.options) thinkingWidget.options.tooltip = note;
    }
    node.setDirtyCanvas?.(true, false);
}

/**
 * 清空能力缓存（在 API 管理器里改过某模型的思考档位后调用，让节点立刻看到新设置）
 */
export function clearThinkingCapabilityCache() {
    epoch++;
    capabilityCache.clear();
}

/**
 * 清缓存并刷新画布上所有相关节点的档位列表
 */
export function refreshAllThinkingLevelOptions() {
    clearThinkingCapabilityCache();
    const nodes = app?.graph?._nodes;
    if (!Array.isArray(nodes)) return;
    nodes.forEach((node) => {
        if (!node || !THINKING_NODE_NAMES.has(node.comfyClass || node.type)) return;
        Promise.resolve(syncThinkingLevelOptions(node)).catch(() => {});
    });
}

function attachSync(node, attempt = 0) {
    // onConfigure 期间控件可能还没挂到 node.widgets 上，失败时短暂重试几次
    const thinkingWidget = findWidget(node, THINKING_WIDGET_NAME);
    const serviceWidget = findServiceWidget(node);
    if ((!thinkingWidget || !serviceWidget) && attempt < 5) {
        setTimeout(() => attachSync(node, attempt + 1), 300);
        return;
    }

    for (const widget of [serviceWidget, findWidget(node, 'request_mode')]) {
        if (!widget || widget.__paThinkingHooked) continue;
        const originalCallback = widget.callback;
        widget.callback = function () {
            const result = originalCallback?.apply(this, arguments);
            Promise.resolve(syncThinkingLevelOptions(node)).catch(() => {});
            return result;
        };
        widget.__paThinkingHooked = true;
    }
    Promise.resolve(syncThinkingLevelOptions(node)).catch(() => {});
}

/**
 * 在 beforeRegisterNodeDef 里为四个节点注入「档位随模型变化」的行为。
 * @param {object} nodeType 节点类型原型
 * @param {object} nodeData  节点定义
 */
export function installThinkingLevelDynamicOptions(nodeType, nodeData) {
    if (!nodeType || !nodeData || !THINKING_NODE_NAMES.has(nodeData.name)) return;

    const proto = nodeType.prototype;
    const origOnCreated = proto.onNodeCreated;
    const origOnConfigure = proto.onConfigure;

    proto.onNodeCreated = function () {
        if (origOnCreated) origOnCreated.apply(this, arguments);
        try {
            attachSync(this);
        } catch (error) {
            logger?.warn?.('[思考档位] 初始化失败:', error);
        }
    };

    proto.onConfigure = function () {
        if (origOnConfigure) origOnConfigure.apply(this, arguments);
        try {
            if (nodeData.name === 'ImageCaptionNode') {
                // 少数旧工作流在布尔槽写入了数字。仅转换这个控件，不移动 seed 或连线。
                const unload = findWidget(this, 'ollama_auto_unload');
                if (typeof unload?.value === 'number') unload.value = Boolean(unload.value);
                const mode = findWidget(this, 'request_mode');
                if (mode && (mode.value == null || mode.value === '')) mode.value = '跟随设置';
                // 旧图保存的是新增控件之前的高度。只在实际放不下时增高，不压缩文本框。
                if (mode && this.size && this.computeSize && this.setSize) {
                    const minHeight = this.computeSize()[1];
                    if (Number.isFinite(minHeight) && this.size[1] < minHeight) {
                        this.setSize([this.size[0], minHeight]);
                    }
                }
            }
            attachSync(this);
        } catch (error) {
            logger?.warn?.('[思考档位] 载入同步失败:', error);
        }
    };
}
