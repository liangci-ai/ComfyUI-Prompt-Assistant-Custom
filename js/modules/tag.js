/**
 * 标签管理器
 * 负责管理标签的显示和操作
 */

import { app } from '../../../../scripts/app.js';
import { logger } from '../utils/logger.js';
import { CacheService, TagCacheService } from "../services/cache.js";
import { UIToolkit } from "../utils/UIToolkit.js";
import { PopupManager } from "../utils/popupManager.js";
import { ResourceManager } from "../utils/resourceManager.js";
import { EventManager } from "../utils/eventManager.js";
import { PromptFormatter } from "../utils/promptFormatter.js";
import { showContextMenu, createConfirmPopup } from './uiComponents.js';
import { tUI } from '../utils/uiI18n.js';
import { editTagTree, requireTagTree, tagError, uniqueTagPath } from '../utils/tagPaths.js';

/**
 * 标签管理器类
 * 管理标签弹窗和标签选择
 */
class TagManager {
    // ---UI状态持久化配置---
    static LAST_TAB_KEY = 'PromptAssistant_TagPopup_LastTab';           // 上次激活的标签页
    static ACCORDION_STATE_KEY = 'PromptAssistant_TagPopup_AccordionState'; // 手风琴展开状态
    static POPUP_SIZE_KEY = 'PromptAssistant_TagPopup_Size';            // 弹窗尺寸

    /**
     * 获取上次激活的标签页（分类名）
     */
    static getLastActiveTab() {
        try {
            return CacheService.get(this.LAST_TAB_KEY) || null;
        } catch (e) {
            return null;
        }
    }

    /**
     * 记录本次激活的标签页（分类名）
     */
    static setLastActiveTab(category) {
        try {
            if (category && typeof category === 'string') {
                CacheService.set(this.LAST_TAB_KEY, category);
            }
        } catch (e) { }
    }

    /**
     * 获取手风琴展开状态
     * @returns {Object} { tabName: { accordionPath: isExpanded } }
     */
    static getAccordionState() {
        try {
            const state = CacheService.get(this.ACCORDION_STATE_KEY);
            return state ? JSON.parse(state) : {};
        } catch (e) {
            return {};
        }
    }

    /**
     * 保存手风琴展开状态
     * @param {string} tabName 标签页名称
     * @param {string} accordionPath 手风琴路径（用分类名表示）
     * @param {boolean} isExpanded 是否展开
     */
    static setAccordionState(tabName, accordionPath, isExpanded) {
        try {
            const state = this.getAccordionState();
            if (!state[tabName]) {
                state[tabName] = {};
            }
            state[tabName][accordionPath] = isExpanded;
            CacheService.set(this.ACCORDION_STATE_KEY, JSON.stringify(state));
        } catch (e) {
            logger.error(`保存手风琴状态失败: ${e.message}`);
        }
    }

    /**
     * 获取保存的弹窗尺寸
     * @returns {Object|null} { width: number, height: number }
     */
    static getPopupSize() {
        try {
            const size = CacheService.get(this.POPUP_SIZE_KEY);
            return size ? JSON.parse(size) : null;
        } catch (e) {
            return null;
        }
    }

    /**
     * 保存弹窗尺寸
     * @param {number} width 宽度
     * @param {number} height 高度
     */
    static setPopupSize(width, height) {
        try {
            const size = { width, height };
            CacheService.set(this.POPUP_SIZE_KEY, JSON.stringify(size));
        } catch (e) {
            logger.error(`保存窗口大小失败: ${e.message}`);
        }
    }

    static popupInstance = null;
    static onCloseCallback = null;  // 添加关闭回调存储
    static eventCleanups = [];      // 事件清理函数数组
    static searchTimeout = null;    // 搜索延迟定时器
    static currentNodeId = null;
    static currentInputId = null;
    static currentWidgetKey = null;
    static activeTooltip = null;
    static tooltipCleanup = null;
    static usedTags = new Map();    // 存储已使用标签的Map: key为标签值，value为对应的DOM元素
    static currentCsvFile = null;   // 当前选中的CSV文件
    static favorites = {};          // 收藏列表缓存 {name: value}
    static Sortable = null;         // Sortable 库引用
    static sortables = [];          // 存储 sortable 实例以供清理
    static tagData = null;          // 当前CSV文件的标签数据

    // 一次渲染只对应一个快照；旧菜单、确认框和拖拽事件不能借用新页面的版本。
    static page = null;
    static saving = null;
    static loading = null;
    static renderPage = null;

    static _notifyTagError(error, summary = '保存失败') {
        const messages = {
            CSV_CONFLICT: tUI('文件已更改，请刷新后重试'),
            CSV_INVALID: tUI('标签数据无效，请检查 CSV 文件'),
            CSV_BUSY: tUI('正在加载或保存标签，请稍后重试'),
            NAME_CONFLICT: tUI('此位置已存在同名标签或分类')
        };
        logger.error(`[标签] ${summary}: ${error.message}`);
        app.extensionManager.toast.add({
            severity: 'error', summary: tUI(summary), life: 4000,
            detail: messages[error.code] || tUI(summary)
        });
    }

    static _checkPage(page) {
        if (!page || page !== this.page || !page.filename || !page.version) throw tagError('CSV_CONFLICT');
        if (this.loading || this.saving) throw tagError('CSV_BUSY');
    }

    // 所有改动先写隔离副本；确认框收到 false 时保留原始输入供修改或重试。
    static async _commit(page, change, favorites = false) {
        try {
            this._checkPage(page);
        } catch (error) {
            this._notifyTagError(error);
            return false;
        }
        this.saving = page;
        let next;
        try {
            if (favorites) {
                next = { ...page, favorites: await this._saveFavorites(page, change) };
            } else {
                const data = editTagTree(page.data, change);
                const saved = await ResourceManager.saveTagsSnapshot(page.filename, data, page.version);
                if (!saved?.version) throw tagError('CSV_INVALID');
                next = { ...page, data, version: saved.version };
            }
        } catch (error) {
            if (this.page === page) this._notifyTagError(error);
            return false;
        } finally {
            if (this.saving === page) this.saving = null;
        }
        if (this.page !== page) return true; // 保存过程中已关闭或打开了另一个弹窗
        const { kind, path, name, type, newName } = change;
        let selected;
        if (!favorites && kind === 'category' && path.length === 0) {
            if (type === 'add') selected = JSON.stringify([name]);
            if (type === 'edit' && this.getLastActiveTab() === JSON.stringify([name])) selected = JSON.stringify([newName]);
        }
        if (!favorites && type === 'add' && kind === 'tag' && !path.length) selected = '[]';
        // 保存成功后重建懒加载回调，不能留下引用旧树的隐藏标签页。
        this.renderPage(next, selected);
        app.extensionManager.toast.add({ severity: 'success', summary: tUI('保存成功'), life: 2000 });
        return true;
    }

    // 收藏与 CSV 是独立存储。收藏读取失败时仍允许使用标签库，但禁止基于空快照写收藏。
    static async _loadFavorites() {
        try {
            return { favorites: requireTagTree(await ResourceManager.getFavorites()) };
        } catch (error) {
            logger.warn(`获取收藏列表失败 | ${error.message}`);
            return { favorites: {}, favoritesUnavailable: true };
        }
    }

    static async _saveFavorites(page, change) {
        if (page.favoritesUnavailable) throw tagError('CSV_CONFLICT');
        const { type, name, value, category } = change;
        // 旧取消收藏接口按值批量删除，无法区分同值别名、嵌套或平铺收藏；这些情况按完整路径删除。
        let exact = type === 'sort';
        if (type === 'unfavorite') {
            const group = category ? page.favorites[category] : page.favorites;
            const matches = Object.keys(group).filter(key => group[key] === value);
            if (change.path.length <= 1 && !matches.includes(name)) {
                if (matches.length !== 1) throw tagError('CSV_CONFLICT');
                change = { ...change, name: matches[0] };
            }
            exact = change.path.length !== 1 || matches.length !== 1;
        }
        if (exact) {
            const data = await ResourceManager.refreshUserTagData();
            if (this.page !== page) throw tagError('CSV_CONFLICT');
            // 历史版本以列表保存收藏；getFavorites 在服务端将列表规范化为平铺对象。
            if (Array.isArray(data?.favorites)) {
                if (type !== 'unfavorite' || change.path.length || data.favorites.length !== Object.keys(page.favorites).length ||
                    Object.values(page.favorites).filter(item => item === value).length !== 1) throw tagError('CSV_CONFLICT');
                if (!await ResourceManager.removeFavorite(value)) throw new Error('favorite update failed');
                return requireTagTree(await ResourceManager.getFavorites());
            }
            if (JSON.stringify(data?.favorites) !== JSON.stringify(page.favorites)) {
                throw tagError('CSV_CONFLICT');
            }
            const favorites = editTagTree(page.favorites, type === 'sort' ? change : { ...change, type: 'delete', kind: 'tag' });
            if (!await ResourceManager.saveUserTags({ ...data, favorites })) throw new Error('saveUserTags failed');
            return favorites;
        }
        if (type === 'favorite' && Object.hasOwn(page.favorites, category) &&
            (typeof page.favorites[category] === 'string' || Object.hasOwn(page.favorites[category], name))) {
            throw tagError('NAME_CONFLICT');
        }
        const ok = type === 'favorite'
            ? await ResourceManager.addFavorite(value, name, category)
            : await ResourceManager.removeFavorite(value, category);
        if (!ok) throw new Error('favorite update failed');
        return requireTagTree(await ResourceManager.getFavorites());
    }

    /**
     * 初始化 Sortable
     */
    static async _initSortable() {
        if (this.Sortable) return;
        try {
            this.Sortable = await ResourceManager.getSortable();
        } catch (error) {
            logger.warn('Sortable library not loaded', error);
        }
    }


    /**
     * 检查标签是否已插入到输入框中
     */
    static isTagUsed(tagValue, nodeId, inputId) {
        const mapping = UIToolkit._findMapping(nodeId, inputId, this.currentWidgetKey);
        if (!mapping || !mapping.inputEl) return false;

        // 检查输入框内容是否包含标签的任一格式
        const inputValue = mapping.inputEl.value;
        return TagCacheService.isTagInInput(nodeId, inputId, tagValue, inputValue);
    }

    /**
     * 更新标签状态
     */
    static updateTagState(tagElement, isUsed) {
        if (isUsed) {
            tagElement.classList.add('used');
        } else {
            tagElement.classList.remove('used');
        }
    }

    /**
     * 处理标签点击
     */
    static handleTagClick(tagElement, tagName, tagValue, e) {
        // 阻止事件冒泡，确保弹窗不会关闭
        e.stopPropagation();

        // 获取输入框信息
        const mapping = UIToolkit._findMapping(this.currentNodeId, this.currentInputId, this.currentWidgetKey);
        if (!mapping || !mapping.inputEl) return;

        const inputEl = mapping.inputEl;
        const inputValue = inputEl.value;

        // 判断标签是否已使用
        const isUsed = this.isTagUsed(tagValue, this.currentNodeId, this.currentInputId);

        try {
            if (isUsed) {
                // 标签已使用，移除
                // 确保移除tooltip
                this._hideTooltip();
                this.removeTag(tagValue, this.currentNodeId, this.currentInputId, true);
                this.updateTagState(tagElement, false);
                this.usedTags.delete(tagValue);

                // 立即更新所有标签页中的标签状态
                this.updateAllTagsState(this.currentNodeId, this.currentInputId);
                // 如果当前在搜索状态，也要更新搜索结果中的标签状态
                const searchResultList = document.querySelector('.tag_search_result_list');
                if (searchResultList) {
                    this.refreshSearchResultsState();
                }

                // logger.debug(`标签操作 | 动作:移除 | 标签:"${tagName}" | 原始值:"${tagValue}"`);
            } else {
                // 标签未使用，插入
                // 获取光标位置前后的文本
                const cursorPos = inputEl.selectionStart;
                const beforeText = inputValue.substring(0, cursorPos);
                const afterText = inputValue.substring(cursorPos);

                // 确定使用哪种格式
                const formatType = PromptFormatter.determineFormatType(beforeText, afterText);

                // 获取或创建标签格式
                let formats;
                const existingFormats = TagCacheService.getTagFormats(this.currentNodeId, this.currentInputId, tagValue);
                if (existingFormats) {
                    // 如果缓存中已有该标签的格式，直接使用缓存的格式
                    formats = existingFormats;
                } else {
                    // 如果缓存中没有，创建新的格式
                    formats = PromptFormatter.formatTag(tagValue);
                }

                // 根据formatType选择要插入的格式
                let insertFormat;
                switch (formatType) {
                    case 1:
                        insertFormat = formats.format1;
                        break;
                    case 2:
                        insertFormat = formats.format2;
                        break;
                    case 3:
                        insertFormat = formats.format3;
                        break;
                    case 4:
                        insertFormat = formats.format4;
                        break;
                    default:
                        insertFormat = formats.format2; // 默认使用格式2
                }

                // 如果是新创建的格式，添加到缓存
                if (!existingFormats) {
                    formats.insertedFormat = insertFormat;
                    TagCacheService.addTag(this.currentNodeId, this.currentInputId, tagValue, formats);
                } else {
                    // 如果是已存在的格式，更新insertedFormat
                    TagCacheService.updateInsertedFormat(this.currentNodeId, this.currentInputId, tagValue, insertFormat);
                }

                // 插入到光标位置
                UIToolkit.insertAtCursor(insertFormat, this.currentNodeId, this.currentInputId, {
                    highlight: true,
                    keepFocus: true,
                    widgetKey: this.currentWidgetKey
                });

                // 更新光标位置到插入内容之后
                setTimeout(() => {
                    if (inputEl === document.activeElement) {
                        const newPos = cursorPos + insertFormat.length;
                        inputEl.setSelectionRange(newPos, newPos);
                        inputEl.focus();
                    }
                }, 0);

                // 更新标签状态
                this.updateTagState(tagElement, true);
                this.usedTags.set(tagValue, tagElement);

                // 立即更新所有标签页中的标签状态
                this.updateAllTagsState(this.currentNodeId, this.currentInputId);
                // 如果当前在搜索状态，也要更新搜索结果中的标签状态
                const searchResultList = document.querySelector('.tag_search_result_list');
                if (searchResultList) {
                    this.refreshSearchResultsState();
                }

                // logger.debug(`标签操作 | 动作:插入 | 标签:"${tagName}" | 原始值:"${tagValue}" | 格式类型:${formatType} | 插入格式:"${insertFormat}"`);
            }
        } catch (error) {
            logger.error(`标签操作失败 | 标签:"${tagName}" | 错误:${error.message}`);
        }
    }

    /**
     * 从输入框中移除标签
     */
    static removeTag(tagValue, nodeId, inputId, keepFocus = true) {
        const mapping = UIToolkit._findMapping(nodeId, inputId, this.currentWidgetKey);

        if (mapping && mapping.inputEl) {
            const inputEl = mapping.inputEl;
            const currentValue = inputEl.value;

            // 获取标签的所有格式
            const formatInfo = TagCacheService.getTagFormats(nodeId, inputId, tagValue);
            if (!formatInfo) return false;

            // 优先使用insertedFormat进行精确匹配
            if (formatInfo.insertedFormat) {
                const tagIndex = currentValue.indexOf(formatInfo.insertedFormat);
                if (tagIndex !== -1) {
                    // 直接使用精确替换，不进行额外的清理
                    const newValue = currentValue.substring(0, tagIndex) +
                        currentValue.substring(tagIndex + formatInfo.insertedFormat.length);

                    // 更新输入框值
                    inputEl.value = newValue;

                    // 触发事件
                    inputEl.dispatchEvent(new Event('input', { bubbles: true }));
                    inputEl.dispatchEvent(new Event('change', { bubbles: true }));

                    if (keepFocus) {
                        inputEl.focus();
                    }

                    logger.debug(`标签移除 | 方式:精确匹配 | 标签:${tagValue} | 格式:"${formatInfo.insertedFormat}"`);
                    return true;
                }
            }

            // 如果insertedFormat不存在或未找到，按优先级尝试其他格式
            const removeOrder = ['format4', 'format3', 'format2', 'format1'];

            for (const formatKey of removeOrder) {
                const format = formatInfo[formatKey];
                if (!format) continue;

                const tagIndex = currentValue.indexOf(format);
                if (tagIndex !== -1) {
                    // 检查是否是独立的标签（前后是空格或标点）
                    const isValidRemoval = this._isValidTagRemoval(currentValue, tagIndex, format);
                    if (isValidRemoval) {
                        // 直接使用精确替换，不进行额外的清理
                        const newValue = currentValue.substring(0, tagIndex) +
                            currentValue.substring(tagIndex + format.length);

                        // 更新输入框值
                        inputEl.value = newValue;

                        // 触发事件
                        inputEl.dispatchEvent(new Event('input', { bubbles: true }));
                        inputEl.dispatchEvent(new Event('change', { bubbles: true }));

                        if (keepFocus) {
                            inputEl.focus();
                        }

                        logger.debug(`标签移除 | 方式:格式匹配 | 标签:${tagValue} | 格式:${formatKey}`);
                        return true;
                    }
                }
            }
        }

        return false;
    }

    /**
     * 检查标签移除是否有效
     */
    static _isValidTagRemoval(value, index, format) {
        // 获取标签前后的字符
        const beforeChar = index > 0 ? value[index - 1] : '';
        const afterChar = index + format.length < value.length ? value[index + format.length] : '';

        // 检查前后字符是否是空格或标点
        const isValidChar = char => !char || char === ' ' || char === ',' || char === '.' || char === ';';

        return isValidChar(beforeChar) && isValidChar(afterChar);
    }

    /**
     * 清理标签移除后的文本
     */
    static _cleanupAfterRemoval(text, removePosition, removeLength) {
        // 获取移除位置前后的一小段文本进行清理
        const cleanRange = 10; // 清理范围（前后各10个字符）
        const startClean = Math.max(0, removePosition - cleanRange);
        const endClean = Math.min(text.length, removePosition + cleanRange);

        // 分割文本为三部分：前段、清理段、后段
        const beforeText = text.substring(0, startClean);
        let cleanText = text.substring(startClean, endClean);
        const afterText = text.substring(endClean);

        // 只清理中间部分
        cleanText = cleanText
            // 移除连续的逗号
            .replace(/,\s*,/g, ',')
            // 确保逗号后有一个空格
            .replace(/,(\S)/g, ', $1')
            // 移除多余的空格
            .replace(/\s+/g, ' ')
            .trim();

        // 重新组合文本
        let result = beforeText + cleanText + afterText;

        // 处理首尾
        if (removePosition === 0) {
            result = result.replace(/^\s*,\s*/, ''); // 如果标签在开头，移除开头的逗号和空格
        }
        if (removePosition + removeLength >= text.length) {
            result = result.replace(/\s*,\s*$/, ''); // 如果标签在结尾，移除结尾的逗号和空格
        }

        return result;
    }

    /**
     * 创建并显示tooltip
     */
    static _showTooltip(target, text) {
        // 移除已存在的tooltip
        this._hideTooltip();

        // 创建tooltip元素
        const tooltip = document.createElement('div');
        tooltip.className = 'tag_tooltip';
        tooltip.textContent = text;
        document.body.appendChild(tooltip);

        // 获取目标元素的位置和尺寸
        const rect = target.getBoundingClientRect();

        // 计算tooltip位置
        const tooltipRect = tooltip.getBoundingClientRect();
        const left = rect.left + (rect.width - tooltipRect.width) / 2;
        const top = rect.top - tooltipRect.height - 8; // 8px的间距

        // 设置tooltip位置
        tooltip.style.left = `${left}px`;
        tooltip.style.top = `${top}px`;

        // 保存当前tooltip引用
        this.activeTooltip = tooltip;
        const lifetime = new AbortController();
        const hide = () => this._hideTooltip();
        for (const type of ['pointerdown', 'scroll', 'keydown', 'blur']) {
            window.addEventListener(type, hide, { capture: true, signal: lifetime.signal });
        }
        const observer = new MutationObserver(() => {
            if (!target.isConnected) this._hideTooltip();
        });
        observer.observe(document.body, { childList: true, subtree: true });
        this.tooltipCleanup = () => {
            lifetime.abort();
            observer.disconnect();
            this.tooltipCleanup = null;
        };
    }

    /**
     * 隐藏tooltip
     */
    static _hideTooltip() {
        this.tooltipCleanup?.();
        if (this.activeTooltip) {
            this.activeTooltip.remove();
            this.activeTooltip = null;
        }
    }

    /**
     * 优化的手风琴切换方法 - 使用动态高度计算，解决跳帧问题
     */
    static _toggleAccordion(header, content, headerIcon) {
        const isExpanding = !header.classList.contains('active');

        // 防止重复触发动画
        if (content.dataset.animating === 'true') {
            return;
        }

        // 标记动画状态
        content.dataset.animating = 'true';

        if (isExpanding) {
            // 展开手风琴
            header.classList.add('active');
            content.classList.add('active');

            // 临时移除过渡效果来测量高度
            content.style.transition = 'none';
            content.style.maxHeight = 'none';
            content.style.overflow = 'visible';
            content.style.padding = '2px 0'; // 确保padding正确

            // 强制回流并获取准确高度
            void content.offsetHeight;
            const contentHeight = content.scrollHeight;

            // 设置动画起始状态
            content.style.maxHeight = '0px';
            content.style.padding = '0';
            content.style.overflow = 'hidden';

            // 再次强制回流
            void content.offsetHeight;

            // 启用过渡效果并开始动画
            content.style.transition = 'max-height 0.2s cubic-bezier(0.25, 0.46, 0.45, 0.94), padding 0.2s cubic-bezier(0.25, 0.46, 0.45, 0.94)';

            // 使用requestAnimationFrame确保动画平滑
            requestAnimationFrame(() => {
                content.style.maxHeight = contentHeight + 'px';
                content.style.padding = '2px 0';
            });

            // 监听动画结束事件
            const handleTransitionEnd = (e) => {
                if (e.target === content && e.propertyName === 'max-height') {
                    content.removeEventListener('transitionend', handleTransitionEnd);

                    // 动画完成后的清理工作
                    if (content.classList.contains('active')) {
                        content.style.maxHeight = 'none';
                        content.style.overflow = 'visible';
                        content.style.transition = '';
                    }

                    // 清除动画状态标记
                    content.dataset.animating = 'false';
                }
            };

            content.addEventListener('transitionend', handleTransitionEnd);

            // 备用清理机制（防止事件未触发）
            setTimeout(() => {
                if (content.dataset.animating === 'true') {
                    content.dataset.animating = 'false';
                    if (content.classList.contains('active')) {
                        content.style.maxHeight = 'none';
                        content.style.overflow = 'visible';
                        content.style.transition = '';
                    }
                }
            }, 250); // 调整为0.2s + 50ms缓冲

        } else {
            // 收起手风琴
            // 立即移除header的active类以更新视觉状态
            header.classList.remove('active');

            // 获取当前高度作为动画起点
            const currentHeight = content.scrollHeight;

            // 设置起始状态
            content.style.transition = 'none';
            content.style.maxHeight = currentHeight + 'px';
            content.style.overflow = 'hidden';

            // 强制回流
            void content.offsetHeight;

            // 启用过渡效果
            content.style.transition = 'max-height 0.2s cubic-bezier(0.25, 0.46, 0.45, 0.94), padding 0.2s cubic-bezier(0.25, 0.46, 0.45, 0.94)';

            // 使用requestAnimationFrame确保动画平滑
            requestAnimationFrame(() => {
                content.style.maxHeight = '0px';
                content.style.padding = '0';
            });

            // 监听动画结束事件
            const handleTransitionEnd = (e) => {
                if (e.target === content && e.propertyName === 'max-height') {
                    content.removeEventListener('transitionend', handleTransitionEnd);

                    // 动画完成后移除active类和清理样式
                    content.classList.remove('active');
                    content.style.transition = '';
                    content.style.maxHeight = '';
                    content.style.padding = '';
                    content.style.overflow = '';

                    // 清除动画状态标记
                    content.dataset.animating = 'false';
                }
            };

            content.addEventListener('transitionend', handleTransitionEnd);

            // 备用清理机制（防止事件未触发）
            setTimeout(() => {
                if (content.dataset.animating === 'true') {
                    content.dataset.animating = 'false';
                    content.classList.remove('active');
                    content.style.transition = '';
                    content.style.maxHeight = '';
                    content.style.padding = '';
                    content.style.overflow = '';
                }
            }, 250); // 调整为0.2s + 50ms缓冲
        }

        // 切换图标旋转
        const arrowIcon = headerIcon.querySelector('.pi.pi-chevron-down, .accordion_arrow_icon');
        if (arrowIcon) {
            arrowIcon.classList.toggle('rotate-180');
        }
    }


    /** path 始终是 CSV 数据的路径，收藏页使用独立的路径空间。 */
    static _createInnerAccordion(data, path, favorites = false) {
        const page = this.page;
        const tabName = JSON.stringify([page.filename, favorites ? null : path[0]]);
        const accordionState = this.getAccordionState();
        const container = document.createElement('div');
        container.className = 'tag_category_container';
        container.style.flex = '1';
        container.style.overflow = 'visible'; // 移除滚动条，让父容器处理
        container.style.minHeight = '0'; // 允许flex收缩

        // 跟踪是否为第一个手风琴
        let isFirstAccordion = true;

        for (const [key, value] of Object.entries(data)) {
            // 如果值是对象，创建新的手风琴
            if (typeof value === 'object' && value !== null) {
                const childPath = [...path, key];
                const accordion = document.createElement('div');
                accordion.className = 'tag_accordion';
                accordion.setAttribute('data-category', key);
                accordion.dataset.path = JSON.stringify(childPath);
                const header = document.createElement('div');
                header.className = 'tag_accordion_header';

                const headerTitle = document.createElement('div');
                headerTitle.className = 'tag_accordion_title';
                headerTitle.textContent = key;

                const headerIcon = document.createElement('div');
                headerIcon.className = 'tag_accordion_icon';

                // 添加加号图标（创建新标签）- 收藏页面不显示
                if (!favorites) {
                    const addIconSpan = document.createElement('span');
                    addIconSpan.className = 'pi pi-plus accordion_add_icon';
                    addIconSpan.title = '在此分类下创建新标签';
                    headerIcon.appendChild(addIconSpan);

                    // 添加加号图标点击事件
                    const addIconCleanup = EventManager.addDOMListener(addIconSpan, 'click', (e) => {
                        e.stopPropagation(); // 阻止事件冒泡，避免触发手风琴展开/收起
                        this._showEntryForm(page, addIconSpan, { type: 'add', kind: 'tag', path: childPath });
                    });
                    this.eventCleanups.push(addIconCleanup);
                }

                // 添加箭头图标
                const arrowIconSpan = document.createElement('span');
                arrowIconSpan.className = 'pi pi-chevron-down accordion_arrow_icon';
                headerIcon.appendChild(arrowIconSpan);

                header.appendChild(headerTitle);
                header.appendChild(headerIcon);

                // 添加右键菜单事件（收藏页面不显示）
                if (!favorites) {
                    const headerContextMenuCleanup = EventManager.addDOMListener(header, 'contextmenu', (e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        this._showCategoryContextMenu(e, page, childPath);
                    });
                    this.eventCleanups.push(headerContextMenuCleanup);
                }

                // 添加拖拽时自动展开功能
                let hoverTimer = null;
                const dragOverCleanup = EventManager.addDOMListener(header, 'dragover', (e) => {
                    e.preventDefault(); // 必须阻止默认行为才能响应 drop/dragover
                    // 检查是否有正在拖拽的标签
                    const draggingTag = document.querySelector('.tag_item.tag-dragging');
                    if (draggingTag && !header.classList.contains('active')) {
                        if (!hoverTimer) {
                            hoverTimer = setTimeout(() => {
                                logger.debug(`[AutoExpand] 拖拽悬停自动展开: ${key}`);
                                header.click();
                                hoverTimer = null;
                            }, 500); // 500ms 延迟
                        }
                    }
                });

                const dragLeaveCleanup = EventManager.addDOMListener(header, 'dragleave', () => {
                    if (hoverTimer) {
                        clearTimeout(hoverTimer);
                        hoverTimer = null;
                    }
                });
                // 还要处理 drop 事件，防止计时器残留
                const dropCleanup = EventManager.addDOMListener(header, 'drop', () => {
                    if (hoverTimer) {
                        clearTimeout(hoverTimer);
                        hoverTimer = null;
                    }
                });

                this.eventCleanups.push(dragOverCleanup, dragLeaveCleanup, dropCleanup, () => clearTimeout(hoverTimer));

                const content = document.createElement('div');
                content.className = 'tag_accordion_content';

                // 递归创建子内容
                const childContent = this._createInnerAccordion(value, childPath, favorites);
                childContent.style.flex = '1'; // 让子内容占满可用空间
                childContent.style.minHeight = '0'; // 允许flex收缩
                content.appendChild(childContent);

                const saved = accordionState[tabName]?.[accordion.dataset.path];
                const currentFile = page.filename.replace(/\.csv$/i, '');
                const matchFile = favorites && !path.length && Object.hasOwn(data, currentFile);
                const shouldExpand = saved ?? (matchFile ? key === currentFile : isFirstAccordion);
                isFirstAccordion = false;
                if (shouldExpand) {
                    header.classList.add('active');
                    content.classList.add('active');
                    const firstArrowIcon = headerIcon.querySelector('.pi.pi-chevron-down');
                    if (firstArrowIcon) {
                        firstArrowIcon.classList.add('rotate-180');
                    }
                }

                // 添加手风琴切换事件，包含关闭同级其他手风琴的逻辑
                const accordionCleanup = EventManager.addDOMListener(header, 'click', (e) => {
                    e.stopPropagation();

                    // 获取当前手风琴的父容器（而不是整个标签页）
                    const parentContainer = accordion.parentElement;

                    if (parentContainer) {
                        if (!header.classList.contains('active')) {
                            // 只查找同一父容器内的直接子手风琴（同级手风琴），而不是所有层级
                            const siblingAccordions = parentContainer.querySelectorAll(':scope > .tag_accordion > .tag_accordion_header.active');
                            siblingAccordions.forEach(otherHeader => {
                                if (otherHeader !== header) {
                                    const otherContent = otherHeader.nextElementSibling;
                                    const otherHeaderIcon = otherHeader.querySelector('.tag_accordion_icon');
                                    // 使用优化的切换方法关闭同级其他手风琴
                                    if (otherHeader.classList.contains('active')) {
                                        this._toggleAccordion(otherHeader, otherContent, otherHeaderIcon);
                                        // 保存关闭状态
                                        const otherAccordion = otherHeader.closest('.tag_accordion');
                                        if (otherAccordion) this.setAccordionState(tabName, otherAccordion.dataset.path, false);
                                    }
                                }
                            });
                        }
                    }
                    // 使用优化的切换方法切换当前手风琴
                    this._toggleAccordion(header, content, headerIcon);

                    // 保存当前手风琴状态
                    this.setAccordionState(tabName, accordion.dataset.path, header.classList.contains('active'));
                });

                this.eventCleanups.push(accordionCleanup);

                accordion.appendChild(header);
                accordion.appendChild(content);
                container.appendChild(accordion);
            } else if (typeof value === 'string') {
                // 如果值是字符串，创建标签项
                const tagItem = this._createTagElement(key, value, path, favorites);
                container.appendChild(tagItem);
            }
        }


        if (!favorites && path.length <= 1) {
            const addButton = (title, kind, icon) => {
                const button = document.createElement('div');
                button.className = 'add_subcategory_button';
                button.title = title;
                const span = document.createElement('span');
                span.className = `pi ${icon}`;
                button.appendChild(span);
                this.eventCleanups.push(EventManager.addDOMListener(button, 'click', e => {
                    e.stopPropagation();
                    this._showEntryForm(page, button, { type: 'add', kind, path });
                }));
                container.appendChild(button);
            };
            addButton('在此分类下创建新标签', 'tag', 'pi-tag');
            if (path.length) addButton('新建子分类', 'category', 'pi-plus');
        }
        if (this.Sortable) this._initGroupSort(container, page, path, favorites);
        return container;
    }

    // 每个容器只有一个 Sortable，避免标签与子分类混排时两个实例争用同一个 DOM。
    static _initGroupSort(container, page, path, favorites) {
        container.dataset.sortableCategory = JSON.stringify(path);
        container.style.minHeight = '10px';
        const canMove = (to, from, item) => !favorites && item.classList.contains('tag_item') &&
            to.el.closest('.popup_tab_content') === from.el.closest('.popup_tab_content');
        this.sortables.push(new this.Sortable(container, {
            group: { name: favorites ? 'tag-favorites' : 'tags', pull: canMove, put: canMove },
            animation: 150, ghostClass: 'tag-ghost', delay: 50,
            draggable: '>.tag_item, .tag_accordion', handle: '.tag_item, .tag_accordion_header',
            filter: '.accordion_add_icon', preventOnFilter: false,
            onStart: ({ item }) => {
                if (favorites || !item.classList.contains('tag_item')) return;
                item.classList.add('tag-dragging');
                container.closest('.popup_tab_content')?.querySelectorAll('[data-sortable-category]').forEach(el => {
                    if (el !== container) el.classList.add('tag-drop-zone');
                });
            },
            onEnd: evt => this._finishSort(page, evt, path, favorites)
        }));
    }

    // onEnd 由源容器触发，跨分类移动和目标排序合为一次保存。
    static async _finishSort(page, { from, to, item, oldIndex, newIndex }, path, favorites = false) {
        item.classList.remove('tag-dragging');
        from.closest('.popup_tab_content')?.querySelectorAll('.tag-drop-zone').forEach(el => el.classList.remove('tag-drop-zone'));
        if (from === to && oldIndex === newIndex) return;
        const isTab = item.classList.contains('popup_tab');
        const isTag = item.classList.contains('tag_item');
        const selector = isTab ? '.csv-category-tab' : isTag ? '.tag_item' : '.tag_accordion';
        const order = Array.from(to.children).filter(el => el.matches(selector))
            .map(el => isTag ? el.dataset.name : el.dataset.category);
        const change = { type: 'sort', kind: isTag ? 'tag' : 'category', path, order };
        let ok = false;
        try {
            if (from !== to) {
                if (!isTag || favorites || from.closest('.popup_tab_content') !== to.closest('.popup_tab_content')) {
                    throw tagError('CSV_INVALID');
                }
                Object.assign(change, {
                    type: 'move', name: item.dataset.name, value: item.dataset.value,
                    targetPath: JSON.parse(to.dataset.sortableCategory)
                });
            }
            ok = await this._commit(page, change, favorites);
        } catch (error) {
            this._notifyTagError(error);
        } finally {
            if (!ok && this.page === page) {
                item.remove();
                from.insertBefore(item, from.children[oldIndex] || null);
            }
        }
    }

    /**
     * 检查标签是否已收藏
     */
    static _isTagFavorited(tagValue, category = null) {
        if (!this.favorites) return false;

        // 如果提供了分类，优先检查该分类
        if (category) {
            // 标准化分类名称（去除扩展名）
            const normalize = (name) => name.replace(/\.(csv|json|yaml|yml)$/i, '');
            const targetCat = normalize(category);

            // 检查直接匹配
            if (Object.hasOwn(this.favorites, targetCat) && typeof this.favorites[targetCat] === 'object') {
                return Object.values(this.favorites[targetCat]).includes(tagValue);
            }

            // 如果没找到直接匹配的Key，可能需要遍历Keys进行模糊匹配?
            // 目前假设 Keys 都是已标准化。
            // 但如果 favorites 还是旧结构（平铺），直接检查 values
            const isOldStructure = Object.values(this.favorites).some(v => typeof v !== 'object');
            if (isOldStructure) {
                // 旧结构忽略 category
                return Object.values(this.favorites).includes(tagValue);
            }

            return false;
        }

        // 如果没有提供分类（比如全局搜索），则递归检查
        // 递归查找值
        const checkRecursive = (obj) => {
            if (typeof obj !== 'object' || obj === null) return false;

            for (const value of Object.values(obj)) {
                if (typeof value === 'object' && value !== null) {
                    if (checkRecursive(value)) return true;
                } else if (value === tagValue) {
                    return true;
                }
            }
            return false;
        };

        return checkRecursive(this.favorites);
    }

    /**
     * 创建标签元素
     */
    static _createTagElement(tagName, tagValue, path, favorites) {
        const tagItem = document.createElement('div');
        tagItem.className = 'tag_item';
        tagItem.setAttribute('data-name', tagName);
        tagItem.setAttribute('data-value', tagValue);
        tagItem.dataset.source = favorites ? 'favorites' : 'csv';
        tagItem.dataset.path = JSON.stringify(path);
        const categoryName = favorites ? path[0] : this.currentCsvFile;
        if (categoryName) {
            tagItem.setAttribute('data-category', categoryName);
        }

        // 检查标签是否已使用
        if (this.isTagUsed(tagValue, this.currentNodeId, this.currentInputId)) {
            tagItem.classList.add('used');
            this.usedTags.set(tagValue, tagItem);
        }

        const tagText = document.createElement('span');
        tagText.className = 'tag_item_text';

        const isFavorited = favorites || this._isTagFavorited(tagValue, categoryName);
        tagText.textContent = isFavorited ? `⭐️ ${tagName}` : tagName;

        tagItem.appendChild(tagText);

        // 添加鼠标事件监听
        const mouseEnterCleanup = EventManager.addDOMListener(tagItem, 'mouseenter', () => {
            this._showTooltip(tagItem, tagValue);
        });

        const mouseLeaveCleanup = EventManager.addDOMListener(tagItem, 'mouseleave', () => {
            this._hideTooltip();
        });

        // 添加点击事件
        const tagClickCleanup = EventManager.addDOMListener(tagItem, 'click', (e) => {
            // 先隐藏tooltip
            this._hideTooltip();
            this.handleTagClick(tagItem, tagName, tagValue, e);
            // 移除后，重新加载已插入标签
            setTimeout(() => {
                // 重新加载已插入标签页
                const insertedTabContent = this.popupInstance?.querySelector('.popup_tab_content[data-source="inserted"]');
                if (insertedTabContent && insertedTabContent.classList.contains('active')) {
                    this._loadInsertedTagsContent(insertedTabContent);
                }
                // 更新所有标签页中的标签状态
                this.updateAllTagsState(this.currentNodeId, this.currentInputId);
                // 如果当前在搜索状态，也要更新搜索结果中的标签状态
                const searchResultList = document.querySelector('.tag_search_result_list');
                if (searchResultList) {
                    this.refreshSearchResultsState();
                }
            }, 0);
        });

        this.eventCleanups.push(mouseEnterCleanup, mouseLeaveCleanup, tagClickCleanup);
        return tagItem;
    }

    static _showContextMenu(e, item) {
        const page = this.page;
        if (!page) return;
        const { source, name, value } = item.dataset;
        const path = source === 'inserted' ? uniqueTagPath(page.data, name, value)
            : item.dataset.path ? JSON.parse(item.dataset.path) : null;
        const fileCategory = page.filename.replace(/\.csv$/i, '');
        const flat = !Object.hasOwn(page.favorites, fileCategory) && Object.values(page.favorites).includes(value);
        const favoritePath = source === 'favorites' ? path : flat ? [] : [fileCategory];
        const category = favoritePath[0] || null;
        const favorite = source === 'favorites' || this._isTagFavorited(value, page.filename);
        const items = page.favoritesUnavailable ? [] : [{
            label: favorite ? '取消收藏' : '收藏标签',
            icon: favorite ? 'pi-minus-circle' : 'pi-star',
            onClick: () => this._commit(page, { type: favorite ? 'unfavorite' : 'favorite', path: favoritePath, category, name, value }, true)
        }];
        // 收藏只允许取消收藏，不能从引用反查删除原标签。已插入项必须唯一匹配。
        if ((source === 'csv' || source === 'inserted') && Array.isArray(path)) {
            const entry = { kind: 'tag', path, name, value };
            items.push({ label: '编辑标签', icon: 'pi-pencil',
                onClick: () => this._showEntryForm(page, item, { ...entry, type: 'edit' }) },
                { separator: true }, { label: '删除标签', icon: 'pi-trash', danger: true,
                    onClick: () => this._confirmDelete(page, item, entry) });
        }
        if (items.length) showContextMenu({ x: e.clientX, y: e.clientY, items });
    }

    static _showCategoryContextMenu(e, page, path) {
        const target = e.currentTarget;
        const entry = { kind: 'category', path: path.slice(0, -1), name: path.at(-1) };
        const items = [
            { label: '在此分类下创建新标签', icon: 'pi-tag',
                onClick: () => this._showEntryForm(page, target, { type: 'add', kind: 'tag', path }) },
            { label: '新建子分类', icon: 'pi-plus',
                onClick: () => this._showEntryForm(page, target, { type: 'add', kind: 'category', path }) }
        ];
        if (path.length) items.push(
            { label: '修改名称', icon: 'pi-pencil',
                onClick: () => this._showEntryForm(page, target, { ...entry, type: 'edit' }) },
            { separator: true }, { label: '删除分类', icon: 'pi-trash', danger: true,
                onClick: () => this._confirmDelete(page, target, entry) });
        showContextMenu({ x: e.clientX, y: e.clientY, items });
    }

    static _confirmDelete(page, target, entry) {
        const label = [page.filename, ...entry.path, entry.name].join(' > ');
        createConfirmPopup({
            target, icon: 'pi-exclamation-triangle', iconColor: 'var(--p-orange-500)',
            message: entry.kind === 'tag' ? `确定要删除标签 "${label}" 吗？` : `确定要删除分类 "${label}" 和该分类下的所有标签吗？`,
            confirmLabel: '删除', cancelLabel: '取消', confirmDanger: true,
            onConfirm: () => this._commit(page, { ...entry, type: 'delete' })
        });
    }

    static _showEntryForm(page, target, entry) {
        const isTag = entry.kind === 'tag';
        const editing = entry.type === 'edit';
        const label = entry.path.join(' > ') || '/';
        const message = editing ? (isTag ? '编辑标签信息' : '修改分类名称')
            : isTag ? `在 "${label}" 分类下创建新标签`
                : entry.path.length ? `在 "${label}" 下创建子分类` : '创建新的标签页分类';
        let nameInput, valueInput;
        createConfirmPopup({
            target, message, icon: editing ? 'pi-pencil' : 'pi-plus',
            confirmLabel: !isTag && !editing ? '创建' : '保存',
            renderFormContent: container => {
                Object.assign(container.style, { display: 'flex', flexDirection: 'column', gap: '16px', minWidth: isTag ? '300px' : '250px' });
                if (editing) {
                    const location = document.createElement('small');
                    location.textContent = [page.filename, ...entry.path].join(' > ');
                    container.appendChild(location);
                }
                const addField = (text, initial = '', multiline = false) => {
                    const group = document.createElement('div');
                    group.className = 'settings-form-group';
                    const field = document.createElement('div');
                    field.className = 'float-label-container';
                    const input = document.createElement(multiline ? 'textarea' : 'input');
                    input.className = 'p-inputtext p-component';
                    input.placeholder = ' ';
                    input.value = initial;
                    if (multiline) {
                        input.classList.add('settings-form-textarea');
                        input.rows = 3;
                        Object.assign(input.style, { resize: 'vertical', minHeight: '80px' });
                    }
                    const caption = document.createElement('label');
                    caption.textContent = text;
                    field.append(input, caption);
                    group.appendChild(field);
                    container.appendChild(group);
                    return input;
                };
                nameInput = addField(isTag ? '标签名称' : '分类名称', entry.name);
                if (isTag) valueInput = addField('标签内容', entry.value, true);
            },
            onConfirm: () => {
                const name = nameInput.value.trim();
                const value = valueInput?.value.trim();
                if (!name || (isTag && !value)) {
                    app.extensionManager.toast.add({ severity: 'warn', summary: '输入无效', life: 3000,
                        detail: isTag ? '标签名称和内容不能为空' : '分类名称不能为空' });
                    return false;
                }
                if (editing && name === entry.name && value === entry.value) return true;
                return this._commit(page, editing ? { ...entry, newName: name, newValue: value } : { ...entry, name, value });
            }
        });
    }

    static compareInputWithCache(nodeId, inputId, updateUI = true) {
        const startTime = performance.now();

        // 获取输入框值
        const mapping = UIToolkit._findMapping(nodeId, inputId, (nodeId === this.currentNodeId && inputId === this.currentInputId) ? this.currentWidgetKey : null);
        if (!mapping || !mapping.inputEl) return { cacheCount: 0, matchedCount: 0 };

        const inputValue = mapping.inputEl.value;

        // 获取缓存
        const cache = TagCacheService.getTagCache(nodeId, inputId);
        const cacheCount = cache ? cache.size : 0;
        let matchedCount = 0;

        if (updateUI) {
            // 清空已使用标签映射
            this.usedTags.clear();

            // 获取所有标签元素
            const tagItems = document.querySelectorAll('.tag_item');

            // 遍历所有标签元素，更新状态
            tagItems.forEach(tagItem => {
                const tagValue = tagItem.getAttribute('data-value');
                if (!tagValue) return;

                // 检查是否在输入框中
                const isUsed = TagCacheService.isTagInInput(nodeId, inputId, tagValue, inputValue);

                if (isUsed) {
                    matchedCount++;
                    this.usedTags.set(tagValue, tagItem);
                }

                // 更新标签显示状态
                this.updateTagState(tagItem, isUsed);
            });
        } else {
            // 只统计匹配数量，不更新UI
            cache?.forEach((_, rawTag) => {
                if (TagCacheService.isTagInInput(nodeId, inputId, rawTag, inputValue)) {
                    matchedCount++;
                }
            });
        }

        const endTime = performance.now();
        // logger.debug(`标签状态 | 动作:比对 | 节点:${nodeId} | 输入框:${inputId} | 缓存数量:${cacheCount} | 匹配数量:${matchedCount} | 耗时:${(endTime - startTime).toFixed(2)}ms`);

        return { cacheCount, matchedCount };
    }

    static _loadCategoryContent(content, data, path, favorites) {
        if (content.dataset.loaded === 'true') return;
        content.dataset.loaded = 'true';
        if (favorites && !Object.keys(data).length) {
            const tip = document.createElement('div');
            tip.className = 'empty_tip';
            tip.textContent = this.page.favoritesUnavailable ? tUI('加载失败，请重试') : '暂无收藏标签，在标签上右键点击可添加到收藏';
            content.appendChild(tip);
            return;
        }
        const page = this.page;
        setTimeout(() => {
            if (page !== this.page || !this.popupInstance?.contains(content)) return;
            const wrapper = document.createElement('div');
            wrapper.className = 'tag_content_wrapper';
            wrapper.appendChild(this._createInnerAccordion(data, path, favorites));
            content.appendChild(wrapper);
            requestAnimationFrame(() => wrapper.classList.add('visible'));
        }, 0);
    }

    /**
     * 显示标签弹窗
     */
    static async showTagPopup(options) {
        const {
            anchorButton,
            nodeId,
            inputId,
            onClose,
            buttonInfo,
            onTagSelect,
            refresh = false
        } = options;

        // 保存当前节点和输入框ID
        this.currentNodeId = nodeId;
        this.currentInputId = inputId;
        this.currentWidgetKey = options.widgetKey || null;
        // 清理现有事件监听
        this._cleanupEvents();
        this.onTagSelectCallback = onTagSelect;

        // 初始化 Sortable
        const sortableReady = this._initSortable();

        try {
            // 创建弹窗容器
            const popup = document.createElement('div');
            this.popupInstance = popup;
            let loadVersion = 0;
            const isCurrent = version => this.popupInstance === popup && version === loadVersion;
            popup.className = 'popup_container tag_popup'; // 添加tag_popup类用于特定样式
            popup.style.display = 'flex';
            popup.style.flexDirection = 'column';
            popup.style.minHeight = '400px'; // 设置最小高度，确保 PopupManager 可以正确计算位置
            popup.style.maxHeight = '80vh';  // 设置最大高度，防止弹窗过大
            popup.style.height = 'auto';     // 允许高度自适应内容

            // 使用事件委托处理右键菜单 - 解决某些情况下事件无法绑定的问题
            popup.addEventListener('contextmenu', (e) => {
                const tagItem = e.target.closest('.tag_item');
                if (tagItem && this.popupInstance === popup && popup.contains(tagItem)) {
                    e.preventDefault();
                    e.stopPropagation();
                    this._showContextMenu(e, tagItem);
                }
            }, true); // 使用捕获阶段


            // 创建标题栏
            const titleBar = document.createElement('div');
            titleBar.className = 'popup_title_bar';

            const title = document.createElement('div');
            title.className = 'popup_title';

            // 加载SVG图标(getIcon返回已包含SVG的容器)
            const iconContainer = ResourceManager.getIcon('icon-tag.svg');
            if (iconContainer) {
                iconContainer.style.width = '18px';
                iconContainer.style.height = '18px';
                iconContainer.style.color = 'var(--p-dialog-color)'; // 设置颜色供SVG继承
                title.appendChild(iconContainer);
            }

            // 创建CSV选择器容器
            const csvSelectorContainer = document.createElement('div');
            csvSelectorContainer.className = 'popup_csv_selector_container';
            csvSelectorContainer.style.marginRight = '10px';
            csvSelectorContainer.style.position = 'relative';

            // 创建自定义下拉按钮
            const csvSelector = document.createElement('button');
            csvSelector.className = 'popup_csv_selector';
            csvSelector.style.padding = '4px 12px 4px 8px';
            csvSelector.style.borderRadius = '10px';
            csvSelector.style.border = '0px solid var(--p-dialog-border-color)';
            csvSelector.style.backgroundColor = 'color-mix(in srgb, var(--comfy-menu-secondary-bg), transparent 60%)';
            csvSelector.style.color = 'var(--p-text-color)';
            csvSelector.style.outline = 'none';
            csvSelector.style.cursor = 'pointer';
            csvSelector.style.display = 'flex';
            csvSelector.style.alignItems = 'center';
            csvSelector.style.gap = '8px';
            csvSelector.style.minWidth = '120px';
            csvSelector.style.transition = 'border-color 0.2s, background-color 0.2s';

            // 添加文本标签
            const csvSelectorLabel = document.createElement('span');
            csvSelectorLabel.style.flex = '1';
            csvSelectorLabel.style.textAlign = 'left';
            csvSelectorLabel.style.fontSize = '14px';
            csvSelector.appendChild(csvSelectorLabel);

            // 添加下拉箭头图标
            const csvSelectorIcon = document.createElement('i');
            csvSelectorIcon.className = 'pi pi-chevron-down';
            csvSelectorIcon.style.fontSize = '12px';
            csvSelectorIcon.style.transition = 'transform 0.2s';
            csvSelector.appendChild(csvSelectorIcon);

            // 创建下拉菜单
            const csvDropdownMenu = document.createElement('div');
            csvDropdownMenu.className = 'pa-context-menu pa-dropdown-menu'; // 添加pa-dropdown-menu类用于区分
            csvDropdownMenu.style.display = 'none';
            csvDropdownMenu.style.position = 'absolute';
            csvDropdownMenu.style.top = 'calc(100% + 4px)';
            csvDropdownMenu.style.left = '0';
            csvDropdownMenu.style.minWidth = '100%';
            // z-index 由 CSS 的 --settings-context-menu-z-index 变量管理

            const csvMenuList = document.createElement('ul');
            csvMenuList.className = 'pa-context-menu-list';
            csvDropdownMenu.appendChild(csvMenuList);

            csvSelectorContainer.appendChild(csvSelector);
            csvSelectorContainer.appendChild(csvDropdownMenu);

            // 切换下拉菜单显示/隐藏
            let csvMenuOpen = false;
            const toggleCsvMenu = (e) => {
                e.stopPropagation();
                csvMenuOpen = !csvMenuOpen;

                if (csvMenuOpen) {
                    csvDropdownMenu.style.display = 'block';
                    requestAnimationFrame(() => {
                        csvDropdownMenu.classList.add('pa-context-menu-show');
                        csvSelectorIcon.style.transform = 'rotate(180deg)';
                    });
                    csvSelector.style.borderColor = 'var(--p-primary-color)';
                } else {
                    csvDropdownMenu.classList.remove('pa-context-menu-show');
                    csvDropdownMenu.classList.add('pa-context-menu-hide');
                    csvSelectorIcon.style.transform = 'rotate(0deg)';
                    csvSelector.style.borderColor = 'var(--p-dialog-border-color)';
                    setTimeout(() => {
                        csvDropdownMenu.style.display = 'none';
                        csvDropdownMenu.classList.remove('pa-context-menu-hide');
                    }, 150);
                }
            };

            // 关闭下拉菜单
            const closeCsvMenu = () => {
                if (csvMenuOpen) {
                    csvMenuOpen = false;
                    csvDropdownMenu.classList.remove('pa-context-menu-show');
                    csvDropdownMenu.classList.add('pa-context-menu-hide');
                    csvSelectorIcon.style.transform = 'rotate(0deg)';
                    csvSelector.style.borderColor = 'var(--p-dialog-border-color)';
                    setTimeout(() => {
                        csvDropdownMenu.style.display = 'none';
                        csvDropdownMenu.classList.remove('pa-context-menu-hide');
                    }, 150);
                }
            };

            // 点击按钮切换菜单
            const csvSelectorClickCleanup = EventManager.addDOMListener(csvSelector, 'click', toggleCsvMenu);
            this.eventCleanups.push(csvSelectorClickCleanup);

            // 点击外部关闭菜单
            const handleCsvMenuOutsideClick = (e) => {
                if (csvMenuOpen && !csvSelectorContainer.contains(e.target)) {
                    closeCsvMenu();
                }
            };
            const csvOutsideClickCleanup = EventManager.addDOMListener(document, 'click', handleCsvMenuOutsideClick, true);
            this.eventCleanups.push(csvOutsideClickCleanup);

            // 监听右键菜单打开事件,自动关闭CSV下拉菜单
            const handleContextMenuOpen = (e) => {
                // 如果右键菜单不是在CSV选择器容器内打开的,则关闭CSV下拉菜单
                if (csvMenuOpen && !csvSelectorContainer.contains(e.target)) {
                    closeCsvMenu();
                }
            };
            const contextMenuCleanup = EventManager.addDOMListener(document, 'contextmenu', handleContextMenuOpen, true);
            this.eventCleanups.push(contextMenuCleanup);

            // 创建搜索框容器
            const searchContainer = document.createElement('div');
            searchContainer.className = 'popup_search_container';

            const searchInput = document.createElement('input');
            searchInput.className = 'popup_search_input';
            searchInput.type = 'text';
            searchInput.placeholder = '搜索标签...';

            // 创建清除按钮
            const clearBtn = document.createElement('button');
            clearBtn.className = 'popup_btn';
            clearBtn.title = '清除搜索';
            clearBtn.style.display = 'none';
            UIToolkit.addIconToButton(clearBtn, 'pi-times', '清除搜索');

            // 添加清除按钮点击事件
            const clearBtnCleanup = EventManager.addDOMListener(clearBtn, 'click', (e) => {
                e.stopPropagation();
                clearTimeout(this.searchTimeout);
                searchInput.value = '';
                clearBtn.style.display = 'none';
                searchInput.blur(); // 让搜索框失去焦点
                this._handleSearch('');
            });
            this.eventCleanups.push(clearBtnCleanup);

            searchContainer.appendChild(searchInput);
            searchContainer.appendChild(clearBtn);

            // 创建操作按钮容器
            const actions = document.createElement('div');
            actions.className = 'popup_actions';

            // 移除了管理标签按钮

            // 添加刷新按钮
            const refreshBtn = document.createElement('button');
            refreshBtn.className = 'popup_btn';
            refreshBtn.title = '刷新标签状态';
            const refreshIcon = document.createElement('span');
            refreshIcon.className = 'pi pi-refresh';
            refreshBtn.appendChild(refreshIcon);
            refreshBtn.title = '刷新标签状态';

            // 添加关闭按钮
            const closeBtn = document.createElement('button');
            closeBtn.className = 'popup_btn';
            UIToolkit.addIconToButton(closeBtn, 'pi-times', '关闭');

            // 添加刷新事件
            const refreshCleanup = EventManager.addDOMListener(refreshBtn, 'click', async () => {
                if (!this.currentCsvFile || this.popupInstance !== popup) return;
                try {
                    refreshBtn.style.transform = 'rotate(360deg)';
                    refreshBtn.style.transition = 'transform 0.5s';
                    await loadPage(this.currentCsvFile);
                } finally {
                    setTimeout(() => {
                        refreshBtn.style.transform = '';
                        refreshBtn.style.transition = '';
                    }, 500);
                }
            });
            this.eventCleanups.push(refreshCleanup);

            // 添加关闭事件
            const closeCleanup = EventManager.addDOMListener(closeBtn, 'click', () => {
                PopupManager.closeAllPopups();
            });
            this.eventCleanups.push(closeCleanup);

            // 添加搜索事件
            const searchCleanup = EventManager.addDOMListener(searchInput, 'input', (e) => {
                const value = e.target.value;
                clearBtn.style.display = value.length > 0 ? 'flex' : 'none';

                if (this.searchTimeout) {
                    clearTimeout(this.searchTimeout);
                }
                this.searchTimeout = setTimeout(() => {
                    this._handleSearch(value.toLowerCase());
                }, 300);
            });
            this.eventCleanups.push(searchCleanup);

            // 添加搜索框聚焦和点击事件，防止弹窗关闭
            const searchFocusCleanup = EventManager.addDOMListener(searchInput, 'focus', (e) => {
                e.stopPropagation();
            });
            this.eventCleanups.push(searchFocusCleanup);

            const searchClickCleanup = EventManager.addDOMListener(searchInput, 'click', (e) => {
                e.stopPropagation();
            });
            this.eventCleanups.push(searchClickCleanup);

            // 组装标题栏 - 修改组装顺序
            titleBar.appendChild(title);
            titleBar.appendChild(csvSelectorContainer); // 添加CSV选择器
            titleBar.appendChild(searchContainer);
            titleBar.appendChild(actions);
            // 移除了旧的管理按钮
            actions.appendChild(refreshBtn);
            actions.appendChild(closeBtn);

            // 创建内容容器
            const contentContainer = document.createElement('div');
            contentContainer.style.display = 'flex';
            contentContainer.style.flexDirection = 'column';
            contentContainer.style.flex = '1';
            contentContainer.style.overflow = 'hidden';
            contentContainer.style.minHeight = '350px'; // 设置最小高度，确保有足够空间显示加载状态

            // 组装弹窗
            popup.appendChild(titleBar);
            popup.appendChild(contentContainer);

            // 添加标签弹窗特有的类名，用于识别
            popup.classList.add('tag_popup');

            // 恢复保存的窗口大小或使用默认尺寸
            const savedSize = this.getPopupSize();
            if (savedSize) {
                popup.style.width = `${savedSize.width}px`;
                popup.style.height = `${savedSize.height}px`;
                // logger.debug(`[助手-标签] 恢复窗口大小 | 宽:${savedSize.width}px | 高:${savedSize.height}px`);
            } else {
                popup.style.width = '600px';
                popup.style.height = '400px';
            }

            // 显示弹窗
            const titleCleanupCount = this.eventCleanups.length;
            this.renderPage = (page, selected) => {
                if (this.popupInstance !== popup) return;
                const sameFile = this.page?.filename === page.filename;
                this._cleanupContent(titleCleanupCount);
                if (!sameFile) {
                    searchInput.value = '';
                    clearBtn.style.display = 'none';
                }
                this.page = page;
                this.tagData = page.data;
                this.currentCsvFile = page.filename;
                this.favorites = page.favorites;
                csvSelectorLabel.textContent = page.filename.replace(/\.csv$/i, '');
                for (const item of csvMenuList.children) item.classList.toggle('active', item.dataset.filename === page.filename);
                contentContainer.replaceChildren();
                this._createTabsWithSpecialCategories(page, contentContainer, nodeId, inputId, selected);
                if (searchInput.value.trim()) this._handleSearch(searchInput.value.trim().toLowerCase());
            };
            const loadPage = async (filename, select = false) => {
                if (this.popupInstance !== popup) return;
                if (this.loading || this.saving) {
                    this._notifyTagError(tagError('CSV_BUSY'), '加载失败，请重试');
                    return;
                }
                const id = ++loadVersion;
                this.loading = popup;
                try {
                    const [snapshot, favoriteState] = await Promise.all([
                        ResourceManager.loadTagsSnapshot(filename), this._loadFavorites(), sortableReady
                    ]);
                    if (!isCurrent(id)) return;
                    if (!snapshot?.version) throw tagError('CSV_INVALID');
                    const data = requireTagTree(snapshot.data);
                    if (select && !await ResourceManager.setSelectedTagFile(filename)) throw new Error('setSelectedTagFile failed');
                    if (!isCurrent(id)) return;
                    this.renderPage({ filename, data, version: snapshot.version, ...favoriteState });
                } catch (error) {
                    if (!isCurrent(id)) return;
                    if (!this.page) loadingIndicator.textContent = '加载失败，请重试';
                    this._notifyTagError(error, '加载失败，请重试');
                } finally {
                    if (this.loading === popup) this.loading = null;
                }
            };
            this.currentCsvFile = null;
            const shown = await PopupManager.showPopup({
                popup: popup,
                anchorButton: anchorButton,
                buttonInfo: buttonInfo,
                preventCloseOnElementTypes: ['tag_item', 'tag_item_text', 'tag_search_input'], // 阻止标签和搜索框关闭弹窗
                enableResize: true, // 启用窗口大小调节功能
                onClose: () => {
                    // 标签页与手风琴在切换时已按完整路径保存，旧弹窗不能清理新页面。
                    if (this.popupInstance === popup) this._cleanupEvents();
                    if (typeof onClose === 'function') {
                        onClose();
                    }
                }
            });

            // 显示加载指示器
            if (this.popupInstance !== popup) return;
            if (!shown) {
                this._cleanupEvents();
                return;
            }
            const loadingIndicator = document.createElement('div');
            loadingIndicator.className = 'loading_indicator';
            loadingIndicator.textContent = '加载标签数据...';
            loadingIndicator.style.textAlign = 'center';
            loadingIndicator.style.padding = '20px';
            loadingIndicator.style.color = 'var(--text-color-secondary)';
            contentContainer.appendChild(loadingIndicator);

            // 加载数据并创建标签页
            (async () => {
                const version = ++loadVersion;
                try {
                    // 1. 获取CSV文件列表
                    const files = await ResourceManager.getTagFileList();
                    if (!isCurrent(version)) return;
                    if (!files?.length) {
                        loadingIndicator.textContent = '暂无可用的标签文件';
                        return;
                    }

                    // 2. 获取上次选择的文件
                    let selectedFile = await ResourceManager.getSelectedTagFile();
                    if (!isCurrent(version)) return;

                    // 确保选择的文件在列表中
                    if (!files.includes(selectedFile) && files.length > 0) {
                        selectedFile = files[0];
                    }
                    this.currentCsvFile = selectedFile;

                    // 3. 填充下拉菜单
                    csvMenuList.innerHTML = '';

                    // 设置当前选中文件的显示文本
                    csvSelectorLabel.textContent = selectedFile.replace('.csv', '');

                    files.forEach(file => {
                        const menuItem = document.createElement('li');
                        menuItem.className = 'pa-context-menu-item';
                        menuItem.dataset.filename = file;
                        if (file === selectedFile) {
                            menuItem.classList.add('active');
                        }

                        const menuItemContent = document.createElement('div');
                        menuItemContent.className = 'pa-context-menu-item-content';

                        const label = document.createElement('span');
                        label.className = 'pa-context-menu-item-label';
                        label.textContent = file.replace('.csv', '');
                        menuItemContent.appendChild(label);

                        menuItem.appendChild(menuItemContent);

                        // 点击菜单项切换CSV文件
                        menuItem.addEventListener('click', async (e) => {
                            e.stopPropagation();

                            closeCsvMenu();
                            if (this.page?.filename !== file) await loadPage(file, true);
                        });

                        csvMenuList.appendChild(menuItem);
                    });

                    // 4. 加载标签数据和收藏
                    await loadPage(selectedFile);
                } catch (error) {
                    if (!isCurrent(version)) return;
                    logger.error(`初始化标签弹窗失败: ${error.message}`);
                    loadingIndicator.textContent = '加载失败，请重试';
                }
            })();

        } catch (error) {
            logger.error(`标签弹窗创建失败: ${error.message}`);
            this._cleanupAll();
        }
    }

    /**
     * 创建特殊标签页结构（包含正常标签、自定义标签和已插入标签）
     */
    static _createTabsWithSpecialCategories(page, container, nodeId, inputId, selected) {
        // 创建标签页框架
        const tabsContainer = document.createElement('div');
        tabsContainer.className = 'popup_tabs_container';

        // 创建标签滚动区域
        const tabsScroll = document.createElement('div');
        tabsScroll.className = 'popup_tabs_scroll';

        // 创建标签栏
        const tabs = document.createElement('div');
        tabs.className = 'popup_tabs';

        // 创建内容区域
        const tabContents = document.createElement('div');
        tabContents.className = 'tag_category_container';
        tabContents.style.overflow = 'hidden';
        tabContents.style.display = 'flex';
        tabContents.style.flexDirection = 'column';

        // 创建左右滚动指示器
        const leftIndicator = document.createElement('div');
        leftIndicator.className = 'tabs_scroll_indicator left';
        const leftIconSpan = document.createElement('span');
        leftIconSpan.className = 'pi pi-angle-left scroll_indicator_icon';
        leftIndicator.appendChild(leftIconSpan);
        leftIndicator.style.display = 'none';

        const rightIndicator = document.createElement('div');
        rightIndicator.className = 'tabs_scroll_indicator right';
        const rightIconSpan = document.createElement('span');
        rightIconSpan.className = 'pi pi-angle-right scroll_indicator_icon';
        rightIndicator.appendChild(rightIconSpan);
        rightIndicator.style.display = 'none';

        // 更新指示器状态的函数
        const updateIndicators = () => {
            const canScroll = tabsScroll.scrollWidth > tabsScroll.clientWidth;
            if (!canScroll) {
                leftIndicator.style.display = 'none';
                rightIndicator.style.display = 'none';
                return;
            }
            // 使用更大的阈值（8像素）确保边界情况下能正确隐藏
            const scrollLeft = tabsScroll.scrollLeft;
            const maxScroll = tabsScroll.scrollWidth - tabsScroll.clientWidth;

            leftIndicator.style.display = scrollLeft > 8 ? 'flex' : 'none';
            rightIndicator.style.display = scrollLeft < (maxScroll - 8) ? 'flex' : 'none';
        };

        // 添加滚动指示器点击事件 - 每次滚动一个标签
        const leftClickCleanup = EventManager.addDOMListener(leftIndicator, 'click', () => {
            // 获取所有标签
            const allTabs = tabs.querySelectorAll('.popup_tab');
            if (allTabs.length === 0) return;

            // 找到当前第一个可见的标签
            const scrollRect = tabsScroll.getBoundingClientRect();
            let firstVisibleTab = null;

            for (const tab of allTabs) {
                const tabRect = tab.getBoundingClientRect();
                // 如果标签的右边缘在可视区域内，说明它至少部分可见
                if (tabRect.right > scrollRect.left + 10) {
                    firstVisibleTab = tab;
                    break;
                }
            }

            // 找到前一个标签
            if (firstVisibleTab) {
                const currentIndex = Array.from(allTabs).indexOf(firstVisibleTab);
                if (currentIndex > 0) {
                    const prevTab = allTabs[currentIndex - 1];
                    prevTab.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'start' });
                    // 滚动完成后更新指示器状态（使用更长的延迟确保动画完成）
                    setTimeout(updateIndicators, 600);
                }
            }
        });

        const rightClickCleanup = EventManager.addDOMListener(rightIndicator, 'click', () => {
            // 获取所有标签
            const allTabs = tabs.querySelectorAll('.popup_tab');
            if (allTabs.length === 0) return;

            // 找到当前最后一个可见的标签
            const scrollRect = tabsScroll.getBoundingClientRect();
            let lastVisibleTab = null;

            for (let i = allTabs.length - 1; i >= 0; i--) {
                const tab = allTabs[i];
                const tabRect = tab.getBoundingClientRect();
                // 如果标签的左边缘在可视区域内，说明它至少部分可见
                if (tabRect.left < scrollRect.right - 10) {
                    lastVisibleTab = tab;
                    break;
                }
            }

            // 找到下一个标签
            if (lastVisibleTab) {
                const currentIndex = Array.from(allTabs).indexOf(lastVisibleTab);
                if (currentIndex < allTabs.length - 1) {
                    const nextTab = allTabs[currentIndex + 1];
                    nextTab.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'end' });
                    // 滚动完成后更新指示器状态（使用更长的延迟确保动画完成）
                    setTimeout(updateIndicators, 600);
                }
            }
        });

        // 监听滚动事件，控制滚动指示器的显示/隐藏
        const scrollCleanup = EventManager.addDOMListener(tabsScroll, 'scroll', updateIndicators);

        // 监听窗口大小调整事件
        const resizeObserver = new ResizeObserver(() => {
            updateIndicators();
        });
        resizeObserver.observe(container);

        // 添加清理函数
        const resizeCleanup = () => {
            resizeObserver.disconnect();
        };

        this.eventCleanups.push(leftClickCleanup, rightClickCleanup, scrollCleanup, resizeCleanup);

        // 添加滚动指示器
        tabsContainer.appendChild(leftIndicator);
        tabsContainer.appendChild(tabsScroll);
        tabsContainer.appendChild(rightIndicator);

        // 将标签栏添加到滚动区域
        tabsScroll.appendChild(tabs);

        // 将标签页容器和内容区域添加到主容器
        container.appendChild(tabsContainer);
        container.appendChild(tabContents);

        // 标签页的持久化 ID 和显示文本分离；同名 CSV 分类不会与收藏、已插入或根路径混淆。
        const allTabs = [{ source: 'favorites', title: '⭐️', id: '⭐️', data: page.favorites, path: [] }];
        const entries = Object.entries(page.data);
        const root = entries.filter(([, value]) => typeof value === 'string');
        if (root.length || !entries.length) {
            allTabs.push({ source: 'csv', title: '/', id: '[]', data: Object.fromEntries(root), path: [] });
        }
        for (const [title, data] of entries) {
            if (typeof data === 'object') allTabs.push({ source: 'csv', title, id: JSON.stringify([title]), data, path: [title] });
        }
        allTabs.push({ source: 'inserted', title: '已插入', id: '已插入' });
        const previous = selected ?? this.getLastActiveTab();
        const active = allTabs.find(tab => tab.id === previous) || allTabs.find(tab => tab.title === previous) || allTabs[1];
        allTabs.forEach(descriptor => {
            const { source, title, id, data, path } = descriptor;
            const tab = document.createElement('div');
            tab.className = 'popup_tab';
            tab.textContent = title;
            tab.dataset.category = title;
            tab.dataset.source = source;
            if (source === 'csv' && path.length) tab.classList.add('csv-category-tab');
            const content = document.createElement('div');
            content.className = 'popup_tab_content';
            content.dataset.category = title;
            content.dataset.source = source;
            content.style.flex = '1';
            content.style.display = 'none';
            const activate = () => {
                tab.classList.add('active');
                content.classList.add('active');
                content.style.display = 'block';
                this.setLastActiveTab(id);
                if (source === 'inserted') this._loadInsertedTagsContent(content);
                else this._loadCategoryContent(content, data, path, source === 'favorites');
            };
            // 添加标签点击事件
            const tabClickCleanup = EventManager.addDOMListener(tab, 'click', () => {
                const currentActiveTab = tabs.querySelector('.popup_tab.active');
                if (currentActiveTab === tab) return;

                if (currentActiveTab) {
                    currentActiveTab.classList.remove('active');
                    currentActiveTab.classList.add('exiting');
                    const animationEndHandler = () => {
                        currentActiveTab.classList.remove('exiting');
                        currentActiveTab.removeEventListener('transitionend', animationEndHandler);
                    };
                    currentActiveTab.addEventListener('transitionend', animationEndHandler);
                    setTimeout(animationEndHandler, 300);
                }

                tabContents.querySelectorAll('.popup_tab_content').forEach(c => {
                    c.classList.remove('active');
                    c.style.display = 'none';
                });

                tab.classList.remove('exiting');
                activate();
                // 确保选中的标签完全可见
                const tabRect = tab.getBoundingClientRect();
                const scrollRect = tabsScroll.getBoundingClientRect();

                const isFullyVisible =
                    tabRect.left >= scrollRect.left &&
                    tabRect.right <= scrollRect.right;

                if (!isFullyVisible) {
                    if (tabRect.left < scrollRect.left) {
                        tab.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'start' });
                    } else if (tabRect.right > scrollRect.right) {
                        tab.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'end' });
                    }
                }
            });

            this.eventCleanups.push(tabClickCleanup);

            // 添加右键菜单事件（特殊分类除外）
            if (source === 'csv') {
                const tabContextMenuCleanup = EventManager.addDOMListener(tab, 'contextmenu', (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    this._showCategoryContextMenu(e, page, path);
                });
                this.eventCleanups.push(tabContextMenuCleanup);
            }

            tabs.appendChild(tab);
            tabContents.appendChild(content);
            if (descriptor === active) activate();
        });

        // ---在 Tab 栏末尾添加"新建分类"按钮---
        const addTabButton = document.createElement('div');
        addTabButton.className = 'popup_tab add_category_tab';
        addTabButton.title = '新建分类';

        const addTabIcon = document.createElement('span');
        addTabIcon.className = 'pi pi-plus';
        addTabButton.appendChild(addTabIcon);

        const addTabBtnClickCleanup = EventManager.addDOMListener(addTabButton, 'click', (e) => {
            e.stopPropagation();
            this._showEntryForm(page, addTabButton, { type: 'add', kind: 'category', path: [] });
        });
        this.eventCleanups.push(addTabBtnClickCleanup);
        this.eventCleanups.push(EventManager.addDOMListener(addTabButton, 'contextmenu', e => {
            e.preventDefault();
            e.stopPropagation();
            this._showCategoryContextMenu(e, page, []);
        }));
        tabs.appendChild(addTabButton);

        // ---初始化 Tab 栏拖拽排序---
        if (this.Sortable) {
            const tabsSortable = new this.Sortable(tabs, {
                animation: 150,
                ghostClass: 'tag-ghost',
                draggable: '.csv-category-tab', delay: 50,
                onEnd: evt => this._finishSort(page, evt, [])
            });
            this.sortables.push(tabsSortable);
        }

        // 初始化滚动指示器，并自动定位到激活的标签页
        setTimeout(() => {
            const canScroll = tabsScroll.scrollWidth > tabsScroll.clientWidth;
            if (canScroll) {
                // 找到激活的标签页
                const activeTab = tabs.querySelector('.popup_tab.active');
                if (activeTab) {
                    // 将激活的标签页滚动到可见区域
                    activeTab.scrollIntoView({ behavior: 'auto', block: 'nearest', inline: 'center' });
                }

                // 等待滚动完成后，更新滚动指示器显示状态
                setTimeout(updateIndicators, 50);
            }
        }, 50);

        // 更新标签状态
        setTimeout(() => {
            if (!this.popupInstance?.contains(tabsContainer)) return;
            this.compareInputWithCache(nodeId, inputId, true);
        }, 100);
    }

    /**
     * 处理搜索
     */
    static _handleSearch(searchText) {
        const popup = this.popupInstance;
        if (!popup?.isConnected) return;
        const tagItems = popup.querySelectorAll('.tag_item');
        const accordions = popup.querySelectorAll('.tag_accordion');
        const tabs = popup.querySelectorAll('.popup_tab');
        const tabContents = popup.querySelectorAll('.popup_tab_content');
        const tabsContainer = popup.querySelector('.popup_tabs_container');
        const tagCategoryContainers = popup.querySelectorAll('.tag_category_container');

        // 搜索结果容器class
        const SEARCH_RESULT_CLASS = 'tag_search_result_list';
        let searchResultList = popup.querySelector('.' + SEARCH_RESULT_CLASS);

        if (!searchText) {
            // 恢复原有内容
            if (searchResultList) searchResultList.remove();

            // 恢复标签页容器
            if (tabsContainer) {
                tabsContainer.style.display = '';
                tabsContainer.style.visibility = '';
            }

            // 恢复所有相关容器
            tagCategoryContainers.forEach(container => {
                container.style.display = '';
                container.style.visibility = '';
            });

            // 恢复标签项
            tagItems.forEach(item => {
                item.style.display = '';
                item.style.pointerEvents = '';
            });

            // 恢复手风琴
            accordions.forEach(accordion => {
                accordion.style.display = '';
                accordion.style.pointerEvents = '';
            });

            // 恢复标签页
            tabs.forEach(tab => {
                tab.style.display = '';
                tab.style.pointerEvents = '';
            });

            // 恢复标签页内容
            tabContents.forEach(content => {
                if (content.classList.contains('active')) {
                    content.style.display = 'block';
                } else {
                    content.style.display = 'none';
                }
                content.style.pointerEvents = '';
            });

            // 重置滚动条
            const tabsScroll = popup.querySelector('.popup_tabs_scroll');
            if (tabsScroll) {
                const activeTab = popup.querySelector('.popup_tab.active');
                if (activeTab) {
                    activeTab.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
                } else {
                    tabsScroll.scrollLeft = 0;
                }
                setTimeout(() => {
                    tabsScroll.dispatchEvent(new Event('scroll'));
                }, 100);
            }

            // 重新更新标签状态，确保点击功能正常
            setTimeout(() => {
                if (this.popupInstance !== popup) return;
                this.compareInputWithCache(this.currentNodeId, this.currentInputId, true);
            }, 50);

            return;
        }

        // 有搜索内容时，彻底隐藏原有内容和tabs栏
        if (tabsContainer) {
            tabsContainer.style.display = 'none';
            tabsContainer.style.visibility = 'hidden';
        }

        // 隐藏所有分类容器
        tagCategoryContainers.forEach(container => {
            container.style.display = 'none';
            container.style.visibility = 'hidden';
        });

        // 隐藏标签页内容
        tabContents.forEach(content => {
            content.style.display = 'none';
            content.style.pointerEvents = 'none';
        });

        // 隐藏标签页
        tabs.forEach(tab => {
            tab.style.display = 'none';
            tab.style.pointerEvents = 'none';
        });

        // 隐藏手风琴
        accordions.forEach(accordion => {
            accordion.style.display = 'none';
            accordion.style.pointerEvents = 'none';
        });

        // 移除旧的搜索结果容器
        if (searchResultList) searchResultList.remove();

        // 创建新的搜索结果容器
        searchResultList = document.createElement('div');
        searchResultList.className = SEARCH_RESULT_CLASS;

        // 从原始数据中搜索标签，而不是从DOM中搜索
        this._searchFromData(searchText, searchResultList).then(() => {
            // 搜索完成后刷新标签状态
            setTimeout(() => {
                if (!this.popupInstance?.contains(searchResultList)) return;
                this.refreshSearchResultsState();
            }, 10);
        }).catch(error => {
            logger.error(`搜索处理失败: ${error.message}`);
        });

        // 插入到内容区（搜索框下方）
        // 先尝试找到弹窗的主内容容器（标题栏的下一个兄弟元素）
        const titleBar = popup.querySelector('.popup_title_bar');
        let contentContainer = null;

        if (titleBar && titleBar.nextElementSibling) {
            contentContainer = titleBar.nextElementSibling;
        } else {
            // 备用方案：查找包含标签页的容器
            contentContainer = popup.querySelector('.tag_category_container')?.parentElement ||
                popup.querySelector('[class*="tab_content"]')?.parentElement;
        }

        if (contentContainer) {
            contentContainer.appendChild(searchResultList);
        } else {
            logger.error('无法找到合适的容器来插入搜索结果');
        }
    }

    /**
     * 从原始数据中搜索标签
     * @param {string} searchText 搜索文本
     * @param {HTMLElement} searchResultList 搜索结果容器
     */
    static async _searchFromData(searchText, searchResultList) {
        try {
            if (!this.page) return;
            let matchCount = this._searchInDataObject(this.page.data, searchText, searchResultList, [], 'csv');
            matchCount += this._searchInDataObject(this.page.favorites, searchText, searchResultList, [], 'favorites');

            // 搜索已插入标签
            matchCount += this._searchInsertedTags(searchText, searchResultList);

            // 无结果提示
            if (matchCount === 0) {
                const empty = document.createElement('div');
                empty.textContent = '无匹配标签';
                empty.className = 'search_empty_message';
                searchResultList.appendChild(empty);
            }

        } catch (error) {
            logger.error(`搜索标签数据失败: ${error.message}`);
            const errorMessage = document.createElement('div');
            errorMessage.textContent = '搜索失败，请重试';
            errorMessage.className = 'search_empty_message';
            searchResultList.appendChild(errorMessage);
        }
    }

    /**
     * 在数据对象中递归搜索标签
     * @param {Object} dataObj 数据对象
     * @param {string} searchText 搜索文本
     * @param {HTMLElement} container 结果容器
     * @param {Array} categoryPath 分类路径
     * @returns {number} 匹配的标签数量
     */
    static _searchInDataObject(dataObj, searchText, container, categoryPath = [], source = 'csv') {
        let localMatchCount = 0;

        for (const [key, value] of Object.entries(dataObj)) {
            if (typeof value === 'string') {
                // 这是一个标签
                const tagName = key;
                const tagValue = value;
                const matches = tagName.toLowerCase().includes(searchText) ||
                    tagValue.toLowerCase().includes(searchText);

                if (matches) {
                    // 创建标签元素
                    const tagElement = this._createSearchResultTag(tagName, tagValue, categoryPath, source);
                    container.appendChild(tagElement);
                    localMatchCount++;
                }
            } else if (typeof value === 'object' && value !== null) {
                // 这是一个分类，递归搜索
                const childMatchCount = this._searchInDataObject(value, searchText, container, [...categoryPath, key], source);
                localMatchCount += childMatchCount;
            }
        }

        return localMatchCount;
    }

    /**
     * 搜索已插入标签
     * @param {string} searchText 搜索文本
     * @param {HTMLElement} container 结果容器
     * @returns {number} 匹配的标签数量
     */
    static _searchInsertedTags(searchText, container) {
        let matchCount = 0;
        const cache = TagCacheService.getTagCache(this.currentNodeId, this.currentInputId);

        if (cache && cache.size > 0) {
            cache.forEach((formatInfo, tagValue) => {
                // 尝试从已加载的DOM中找到对应的标签名
                let tagName = tagValue; // 默认使用值作为名称

                // 查找已加载的标签元素来获取显示名称
                const existingTag = this.popupInstance?.querySelector(`.tag_item[data-value="${CSS.escape(tagValue)}"]`);
                if (existingTag) {
                    tagName = existingTag.getAttribute('data-name') || tagValue;
                }

                const matches = tagName.toLowerCase().includes(searchText) ||
                    tagValue.toLowerCase().includes(searchText);

                if (matches) {
                    const tagElement = this._createSearchResultTag(tagName, tagValue, [], 'inserted');
                    container.appendChild(tagElement);
                    matchCount++;
                }
            });
        }

        return matchCount;
    }

    /**
     * 创建搜索结果标签元素
     * @param {string} tagName 标签名称
     * @param {string} tagValue 标签值
     * @param {Array} categoryPath 分类路径
     * @returns {HTMLElement} 标签元素
     */
    static _createSearchResultTag(tagName, tagValue, categoryPath, source) {
        const tagItem = document.createElement('div');
        tagItem.className = 'tag_item search_result_tag_item';
        tagItem.setAttribute('data-name', tagName);
        tagItem.setAttribute('data-value', tagValue);
        tagItem.dataset.source = source;
        tagItem.dataset.path = JSON.stringify(categoryPath);
        const prefix = source === 'favorites' ? ['⭐️'] : source === 'inserted' ? ['已插入'] : [];

        const tagText = document.createElement('span');
        tagText.className = 'tag_item_text';
        tagText.textContent = tagName;
        tagItem.appendChild(tagText);

        // 检查标签是否已使用
        if (this.isTagUsed(tagValue, this.currentNodeId, this.currentInputId)) {
            tagItem.classList.add('used');
        }

        // 添加鼠标事件监听
        const mouseEnterCleanup = EventManager.addDOMListener(tagItem, 'mouseenter', () => {
            const tooltipContent = `${tagValue}\n类别: ${[...prefix, ...categoryPath].join(' > ') || '/'}`;
            this._showTooltip(tagItem, tooltipContent);
        });

        const mouseLeaveCleanup = EventManager.addDOMListener(tagItem, 'mouseleave', () => {
            this._hideTooltip();
        });

        // 添加点击事件
        const tagClickCleanup = EventManager.addDOMListener(tagItem, 'click', (e) => {
            this.handleTagClick(tagItem, tagName, tagValue, e);
        });

        this.eventCleanups.push(mouseEnterCleanup, mouseLeaveCleanup, tagClickCleanup);

        return tagItem;
    }

    /**
     * 隐藏标签弹窗
     */
    static hideTagPopup() {
        // 清理事件监听
        this._cleanupEvents();

        // 使用PopupManager关闭所有弹窗
        PopupManager.closeAllPopups();
    }

    /**
     * 清理所有相关资源
     */
    static _cleanupAll() {
        // 清理事件监听
        this._cleanupEvents();

        // 使用PopupManager关闭所有弹窗
        PopupManager.closeAllPopups();
    }

    /**
     * 清理所有事件监听
     */
    static _cleanupEvents() {
        this.popupInstance = null;
        this.page = null;
        this.renderPage = null;
        this.tagData = null;
        this.currentCsvFile = null;
        this.favorites = {};
        this.loading = null;
        this.saving = null;
        this.onTagSelectCallback = null;
        this._cleanupContent(0);
    }

    // CSV 切换、刷新时保留标题栏监听；关闭弹窗时释放全部资源。
    static _cleanupContent(start) {
        clearTimeout(this.searchTimeout);
        this.searchTimeout = null;
        this._hideTooltip();
        this.usedTags.clear();
        for (const sortable of this.sortables.splice(0)) {
            try { sortable.destroy(); } catch (error) { logger.warn(`标签拖拽清理失败: ${error.message}`); }
        }
        // 执行并清空所有事件清理函数
        for (const cleanup of this.eventCleanups.splice(start)) {
            if (typeof cleanup === 'function') cleanup();
        }
    }

    /**
     * 更新所有标签的状态
     */
    static updateAllTagsState(nodeId, inputId) {
        const mapping = UIToolkit._findMapping(nodeId, inputId, (nodeId === this.currentNodeId && inputId === this.currentInputId) ? this.currentWidgetKey : null);
        if (!mapping || !mapping.inputEl) return;

        const inputValue = mapping.inputEl.value;
        const startTime = performance.now();

        // 清空已使用标签映射
        this.usedTags.clear();

        // 获取所有标签元素，包括所有标签页中的标签
        const tagItems = document.querySelectorAll('.tag_item');
        let checkedCount = 0;
        let matchedCount = 0;

        // 检查每个标签是否在输入框中
        tagItems.forEach(tagItem => {
            const tagValue = tagItem.getAttribute('data-value');
            if (!tagValue) return;

            checkedCount++;

            // 检查是否在输入框中
            const isUsed = TagCacheService.isTagInInput(nodeId, inputId, tagValue, inputValue);

            if (isUsed) {
                matchedCount++;
            }

            // 更新状态
            this.updateTagState(tagItem, isUsed);

            // 如果已使用，添加到映射
            if (isUsed) {
                this.usedTags.set(tagValue, tagItem);
            }
        });

        const endTime = performance.now();
        // logger.debug(`标签状态 | 动作:更新所有 | 节点:${nodeId} | 输入框:${inputId} | 检查数量:${checkedCount} | 匹配数量:${matchedCount} | 耗时:${(endTime - startTime).toFixed(2)}ms`);
    }

    /**
     * 添加辅助方法：统计标签总数
     */
    static _countTags(tagData) {
        let count = 0;
        const countTagsInObject = (obj) => {
            for (const key in obj) {
                if (typeof obj[key] === 'string') {
                    count++;
                } else if (typeof obj[key] === 'object' && obj[key] !== null) {
                    countTagsInObject(obj[key]);
                }
            }
        };
        countTagsInObject(tagData);
        return count;
    }

    /**
     * 刷新搜索结果中的标签状态
     * 注意：不在此处绑定点击事件，避免与创建时的事件重复导致触发两次（插入后又被移除）。
     */
    static refreshSearchResultsState() {
        // 获取搜索结果中的所有标签
        const searchResultTags = document.querySelectorAll('.search_result_tag_item');

        // 更新每个搜索结果标签的状态
        searchResultTags.forEach(tagItem => {
            const tagValue = tagItem.getAttribute('data-value');
            if (!tagValue) return;

            // 检查是否已使用
            const isUsed = this.isTagUsed(tagValue, this.currentNodeId, this.currentInputId);

            // 更新状态
            this.updateTagState(tagItem, isUsed);
        });
    }

    /**
     * 创建收藏夹内容
     */


    /**
     * 加载已插入标签内容
     */
    static _loadInsertedTagsContent(container) {
        container.innerHTML = ''; // 清空内容
        container.setAttribute('data-loaded', 'true');

        // 创建内容包装器
        const contentWrapper = document.createElement('div');
        contentWrapper.className = 'tag_content_wrapper visible';

        // 创建标签容器
        const tagsContainer = document.createElement('div');
        tagsContainer.className = 'inserted_tags_container';
        tagsContainer.style.padding = '10px';
        tagsContainer.style.display = 'flex';
        tagsContainer.style.flexWrap = 'wrap';
        tagsContainer.style.gap = '8px';

        // 获取已使用的标签
        const usedTags = new Map();

        // 从输入框中获取标签
        const mapping = UIToolkit._findMapping(this.currentNodeId, this.currentInputId, this.currentWidgetKey);

        if (mapping && mapping.inputEl) {
            // 从标签缓存中获取所有标签
            const tagCache = TagCacheService.getTagCache(this.currentNodeId, this.currentInputId);

            if (tagCache && tagCache.size > 0) {
                // 获取输入框内容
                const inputValue = mapping.inputEl.value;

                // 遍历缓存，检查哪些标签在输入框中
                tagCache.forEach((formats, rawTag) => {
                    // 检查标签是否在输入框中
                    if (TagCacheService.isTagInInput(this.currentNodeId, this.currentInputId, rawTag, inputValue)) {
                        // 标签在输入框中，添加到已使用标签列表
                        usedTags.set(rawTag, formats);
                    }
                });
            }
        }

        if (usedTags.size === 0) {
            // 如果没有已插入标签
            const emptyMessage = document.createElement('div');
            emptyMessage.className = 'empty_tags_message';
            emptyMessage.textContent = '没有已插入标签';
            emptyMessage.style.textAlign = 'center';
            emptyMessage.style.padding = '20px';
            emptyMessage.style.color = 'var(--text-color-secondary)';

            contentWrapper.appendChild(emptyMessage);
        } else {
            try {
                // 创建标签名称映射表 (英文值 -> 中文名)
                const tagNameMap = new Map();

                // 递归函数，用于从标签数据中提取标签名称映射
                const extractTagNames = (data) => {
                    for (const key in data) {
                        const value = data[key];
                        if (typeof value === 'string') {
                            // 找到一个标签，添加到映射表 (值 -> 名称)
                            tagNameMap.set(value, key);
                        } else if (typeof value === 'object' && value !== null) {
                            // 递归处理子分类
                            extractTagNames(value);
                        }
                    }
                };

                // 从标准标签和用户标签中提取名称映射
                extractTagNames(this.page.data);
                extractTagNames(this.page.favorites);

                // 如果有已插入标签，创建标签元素
                usedTags.forEach((formats, rawTag) => {
                    const tagItem = document.createElement('div');
                    tagItem.className = 'tag_item used';
                    tagItem.dataset.source = 'inserted';
                    tagItem.setAttribute('data-value', rawTag);

                    // 查找标签的中文名称，如果找不到则使用原始值
                    const tagName = tagNameMap.get(rawTag) || rawTag;
                    tagItem.setAttribute('data-name', tagName);

                    const tagText = document.createElement('span');
                    tagText.className = 'tag_item_text';
                    tagText.textContent = tagName; // 使用中文名称

                    tagItem.appendChild(tagText);

                    // 添加鼠标事件监听
                    const mouseEnterCleanup = EventManager.addDOMListener(tagItem, 'mouseenter', () => {
                        this._showTooltip(tagItem, rawTag); // 显示原始值作为提示
                    });

                    const mouseLeaveCleanup = EventManager.addDOMListener(tagItem, 'mouseleave', () => {
                        this._hideTooltip();
                    });

                    // 添加点击事件 - 移除标签
                    const tagClickCleanup = EventManager.addDOMListener(tagItem, 'click', (e) => {
                        // 先隐藏tooltip
                        this._hideTooltip();
                        this.handleTagClick(tagItem, tagName, rawTag, e);
                        // 移除后，重新加载已插入标签
                        setTimeout(() => {
                            if (!this.popupInstance?.contains(container)) return;
                            // 重新加载已插入标签页
                            this._loadInsertedTagsContent(container);
                            // 更新所有标签页中的标签状态
                            this.updateAllTagsState(this.currentNodeId, this.currentInputId);
                            // 如果当前在搜索状态，也要更新搜索结果中的标签状态
                            const searchResultList = document.querySelector('.tag_search_result_list');
                            if (searchResultList) {
                                this.refreshSearchResultsState();
                            }
                        }, 100);
                    });

                    this.eventCleanups.push(mouseEnterCleanup, mouseLeaveCleanup, tagClickCleanup);

                    tagsContainer.appendChild(tagItem);
                });

                contentWrapper.appendChild(tagsContainer);
                container.appendChild(contentWrapper);
            } catch (error) {
                // 处理错误情况
                logger.error(`加载已插入标签失败: ${error.message}`);

                const errorMessage = document.createElement('div');
                errorMessage.className = 'error_message';
                errorMessage.textContent = '加载已插入标签失败';
                errorMessage.style.textAlign = 'center';
                errorMessage.style.padding = '20px';
                errorMessage.style.color = '#ff6b6b';

                contentWrapper.appendChild(errorMessage);
                container.appendChild(contentWrapper);
            }
        }

        if (usedTags.size === 0) {
            container.appendChild(contentWrapper);
        }
    }
}

export { TagManager };
