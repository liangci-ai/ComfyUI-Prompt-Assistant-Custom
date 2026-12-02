/**
 * 思考档位动态选项
 *
 * 节点上的「思考档位」是一个普通 Combo（选项值固定在 Python 端，共 6 档）。
 * 这里在节点创建 / 载入工作流 / 服务下拉变化时向后端询问「这个模型允许用哪几档」
 * （后端只读用户自己勾选的 thinking_levels，不做任何模型能力推断），
 * 然后就地改写 widget.options.values，让下拉框只显示用户允许的档位。
 * 没勾选的模型 → 后端返回全部 6 档。
 */

import { APIService } from '../services/api.js';
import { logger } from '../utils/logger.js';
import { app } from '../../../../scripts/app.js';

const THINKING_NODE_NAMES = new Set([
    'PromptExpand',
    'PromptTranslate',
    'ImageCaptionNode',
    'VideoCaptionNode',
]);

const SERVICE_WIDGET_CANDIDATES = ['vlm_service', 'llm_service', 'translate_service'];
const THINKING_WIDGET_NAME = 'thinking_level';

const DEFAULT_LEVEL = '默认（不干预）';
const LEGACY_LEVELS = ['默认（跟随服务设置）', '默认（不发送）'];


// value -> { expires, levels, note, style }
const capabilityCache = new Map();
const CACHE_TTL_MS = 10 * 60 * 1000;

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

async function fetchCapability(value) {
    const cached = capabilityCache.get(value);
    const now = Date.now();
    if (cached && cached.expires > now) return cached;

    const url = `${APIService.getApiUrl('/thinking_levels')}?value=${encodeURIComponent(value)}`;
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
        };
        capabilityCache.set(value, record);
        return record;
    } catch (error) {
        logger?.warn?.(`[思考档位] 查询能力失败(${value}):`, error);
        // 失败时不裁剪，保留全部档位（后端仍会做安全降级）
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

    const serviceWidget = findServiceWidget(node);
    const serviceValue = serviceWidget ? String(serviceWidget.value || '') : '';
    if (!serviceValue) return;

    const capability = await fetchCapability(serviceValue);
    if (!capability) return;

    // 节点可能已经被删除/重建，重新取一次避免写到旧引用上
    if (!node.widgets || !node.widgets.includes(thinkingWidget)) return;

    const levels = capability.levels.slice();
    const current = String(thinkingWidget.value || '');
    thinkingWidget.options.values = levels;

    if (!levels.includes(current)) {
        const fallback = levels.includes(DEFAULT_LEVEL) ? DEFAULT_LEVEL : levels[0];
        thinkingWidget.value = fallback;
        logger?.log?.(`[思考档位] 该模型未勾选「${current}」档，已切换为「${fallback}」`);
    }

    const noteParts = [];
    if (capability.style) noteParts.push(`参数风格：${capability.style}`);
    if (capability.note) noteParts.push(capability.note);
    const note = noteParts.join('；');
    if (note) {
        // 两个字段都写：新版前端读 widget.tooltip，旧版读 widget.options.tooltip
        thinkingWidget.tooltip = note;
        if (thinkingWidget.options) thinkingWidget.options.tooltip = note;
    }
}

/**
 * 清空能力缓存（在 API 管理器里改过某模型的思考档位后调用，让节点立刻看到新设置）
 */
export function clearThinkingCapabilityCache() {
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

    if (serviceWidget && !serviceWidget.__paThinkingHooked) {
        const originalCallback = serviceWidget.callback;
        serviceWidget.callback = function () {
            const result = originalCallback?.apply(this, arguments);
            Promise.resolve(syncThinkingLevelOptions(node)).catch(() => {});
            return result;
        };
        serviceWidget.__paThinkingHooked = true;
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
            attachSync(this);
        } catch (error) {
            logger?.warn?.('[思考档位] 载入同步失败:', error);
        }
    };
}
