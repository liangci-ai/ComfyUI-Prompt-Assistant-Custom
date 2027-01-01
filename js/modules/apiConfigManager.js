/**
 * API配置管理器 v2.0
 * 支持动态服务商管理和多模型配置
 */

import { app } from "../../../../scripts/app.js";
import { logger } from '../utils/logger.js';
import {
    createSettingsDialog,
    createFormGroup,
    createInputGroup,
    createSelectGroup,
    createHorizontalFormGroup,
    createSwitchControl,
    createConfirmPopup,
    createContextMenu,
    createTooltip,
    createMultiSelectListbox
} from "./uiComponents.js";
import { APIService } from "../services/api.js";
import { tUI } from "../utils/uiI18n.js";
import { refreshAllThinkingLevelOptions } from "../node/thinkingLevelOptions.js";

// Sortable库已通过script标签加载，直接使用全局变量

const PROTOCOLS = [
    { value: 'openai_compatible', text: 'OpenAI Chat Completions (/chat/completions)' },
    { value: 'responses', text: 'OpenAI Responses (/responses)' },
    { value: 'anthropic', text: 'Anthropic Messages (/v1/messages)' },
    { value: 'gemini', text: 'Google Gemini 原生 (/v1beta/models/{model}:generateContent)' },
];

function appendOutputLimit(form, service, model) {
    const common = [1024, 2048, 4096, 8192, 12000, 16000, 24000, 32000, 48000, 64000, 96000, 128000];
    const extra = [16384, 32768, 65536, 131072, 256000, 262144];
    const required = service.type === 'anthropic';
    const saved = String(model.max_tokens ?? 4096);
    const { group, input } = createInputGroup('最大输出 Token 数', '', 'number');
    group.classList.add('pa-token-field');
    input.min = '1';
    input.step = '1';
    input.dataset.fieldName = 'max_tokens';
    input.title = tUI('部分模型的思考和正文共用额度。图像反推的精简模式不发送此上限。');
    const controls = document.createElement('div');
    controls.className = 'pa-token-presets';
    const modes = document.createElement('div');
    modes.className = 'pa-token-modes';
    const radio = (value, text) => {
        const label = document.createElement('label');
        const field = document.createElement('input');
        field.type = 'radio';
        field.name = 'pa-output-mode';
        field.dataset.fieldName = 'max_tokens_mode';
        field.value = value;
        label.append(field, tUI(text));
        modes.append(label);
        return field;
    };
    const custom = radio('custom', '自定义输出上限');
    const provider = radio('provider', '跟随服务商默认');
    provider.disabled = required;
    const button = (text, className) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = className;
        btn.textContent = tUI(text);
        return btn;
    };
    const help = button('!', 'pa-token-info');
    help.title = tUI('最大输出 Token 数');
    help.setAttribute('aria-label', help.title);
    help.setAttribute('aria-expanded', 'false');
    modes.append(help);
    const guide = document.createElement('div');
    guide.className = 'pa-style-guide pa-token-guide';
    guide.hidden = true;
    const priority = tUI('自定义时，全局正数优先。跟随服务商时保留自定义值，但不发送上限，忽略全局覆盖和「总是发送」。');
    for (const text of [
        tUI('这是单次生成的上限，不是上下文窗口或目标长度。通常可填任意正整数，无需按倍数对齐。超限时服务商可能拒绝或截断。'),
        input.title, priority,
    ]) {
        const line = document.createElement('p');
        line.textContent = text;
        guide.append(line);
    }
    help.onclick = () => {
        guide.hidden = !guide.hidden;
        help.setAttribute('aria-expanded', String(!guide.hidden));
        sync();
    };
    const hint = document.createElement('div');
    hint.className = 'pa-caption-hint';
    hint.setAttribute('aria-live', 'polite');
    const grid = document.createElement('div');
    grid.className = 'pa-token-grid';
    const more = button('更多档位', 'pa-token-preset pa-token-more');
    const reset = button('恢复默认', 'pa-token-preset pa-token-preset-reset');
    reset.title = tUI('恢复为模型当前保存的最大Token数');
    const actions = document.createElement('div');
    actions.className = 'pa-token-actions';
    actions.append(more, reset);
    controls.append(modes, guide, hint, grid, actions);
    form.append(group, controls);

    let manual = saved;
    let expanded = false;
    const sync = () => {
        const follow = provider.checked;
        input.disabled = follow;
        group.querySelectorAll('button').forEach(b => { b.disabled = follow; });
        grid.hidden = more.hidden = follow;
        const global = Number(app.ui?.settings?.getSettingValue?.('PromptAssistant.Settings.VisionMaxTokens'));
        const messages = [];
        if (required) messages.push(tUI('Anthropic Messages 必须指定输出上限。'));
        if (follow && guide.hidden) messages.push(priority);
        if (!follow && global > 0) messages.push(`${tUI('全局最大Token数')}：${global}`);
        hint.hidden = !messages.length;
        hint.textContent = messages.join(' ');
        form.dispatchEvent(new Event('pa-limit-change'));
        more.setAttribute('aria-expanded', String(expanded));
        for (const btn of grid.children) {
            const value = Number(btn.dataset.tokenValue);
            const active = input.valueAsNumber === value;
            btn.hidden = !expanded && extra.includes(value);
            btn.classList.toggle('active', active);
            btn.setAttribute('aria-pressed', String(active));
        }
    };
    for (const value of [...common, ...extra]) {
        const btn = button(String(value), 'pa-token-preset');
        btn.dataset.tokenValue = String(value);
        btn.onclick = () => {
            input.value = input.valueAsNumber === value ? manual || saved : String(value);
            sync();
        };
        grid.append(btn);
    }
    const remember = () => { manual = input.value; sync(); };
    input.addEventListener('input', remember);
    input.addEventListener('change', remember); // 自定义上下箭头触发 change
    modes.addEventListener('change', sync);
    more.onclick = () => { expanded = !expanded; sync(); };
    const restore = () => {
        custom.checked = required || model.max_tokens_mode !== 'provider';
        provider.checked = !custom.checked;
        manual = input.value = saved;
        expanded = false;
        sync();
    };
    reset.onclick = restore;
    restore();
}

class APIConfigManager {
    // 预置服务商ID列表（不可编辑/删除）
    static PRESET_SERVICE_IDS = ['zhipu', 'xFlow', 'ollama'];

    constructor() {
        // 服务商数据
        this.services = [];
        this.currentServices = { llm: null, vlm: null };
        this._editor = null;
        this._loadRevision = 0;

        // 百度翻译配置
        this.baiduConfig = { app_id: '', secret_key: '' };
    }

    /**
     * 通知系统 API 配置已更新
     * 触发 pa-config-updated 事件，通知 settings.js 等模块刷新
     */
    notifyConfigChange() {
        logger.debug('分发 API 配置更新事件: pa-config-updated');
        window.dispatchEvent(new CustomEvent('pa-config-updated'));
    }

    /**
     * 显示API配置弹窗
     */
    async showAPIConfigModal() {
        try {
            if (document.querySelector('.api-config-dialog-v2:not(.modal-hide)')) return;
            const owner = this._editor = {};
            createSettingsDialog({
                title: `<i class="pi pi-cog" style="margin-right: 8px;"></i>${tUI('API管理器')}`,
                dialogClassName: 'api-config-dialog-v2',
                disableBackdropAndCloseOnClickOutside: true,
                hideFooter: true,  // 不显示底部的保存/取消按钮
                renderNotice: (noticeArea) => {
                    const subtitle = document.createElement('div');
                    subtitle.className = 'api-config-warning';
                    subtitle.textContent = `*${tUI('免责声明：本插件仅提供 API 调用工具，第三方服务责任与本插件无关，插件所涉用户配置信息均存储于本地。对于因账号使用产生的任何问题，本插件不承担责任！')}`;
                    noticeArea.appendChild(subtitle);
                },
                renderContent: async (container) => {
                    owner.container = container;
                    try {
                        if (await this._loadAllConfigs(owner)) this._createAPIConfigUI(container);
                    } catch (error) {
                        container.textContent = `${tUI('打开配置失败')}：${error.message}`;
                    }
                },
                onClose: () => {
                    if (this._editor !== owner) return;
                    this._editor = null;
                    this.services = [];
                    this.baiduConfig = {};
                    this.currentServices = { llm: null, vlm: null };
                }
            });
        } catch (error) {
            logger.error(`打开API配置弹窗失败: ${error.message}`);
            app.extensionManager.toast.add({
                severity: "error",
                summary: "打开配置失败",
                detail: error.message,
                life: 3000
            });
        }
    }

    /**
     * 加载所有配置
     */
    async _loadAllConfigs(owner = this._editor) {
        if (!owner || owner !== this._editor) return false;
        const revision = ++this._loadRevision;
        try {
            // 加载服务商列表
            // 模型菜单和设置页默认只加载元数据；编辑器需要保留查看和复制功能。
            const editor = { cache: 'no-store', headers: { 'X-PA-Editor': '1' } };
            const servicesRes = await fetch(APIService.getApiUrl('/services'), editor);
            const servicesData = await servicesRes.json();

            if (!servicesRes.ok || !servicesData.success || !Array.isArray(servicesData.services)) {
                throw new Error(servicesData.error || tUI('打开配置失败'));
            }
            const [baidu, llm, vision] = await Promise.all(['baidu_translate', 'llm', 'vision'].map(async key => {
                const response = await fetch(APIService.getApiUrl(`/config/${key}`), key === 'baidu_translate' ? editor : undefined);
                if (!response.ok) throw new Error(`${key}: HTTP ${response.status}`);
                return response.json();
            }));
            if (owner !== this._editor || revision !== this._loadRevision || !owner.container.isConnected || owner.container.closest('.modal-hide')) return false;
            this.services = servicesData.services;
            this.baiduConfig = baidu;
            this.currentServices = { llm: llm.provider || null, vlm: vision.provider || null };

            logger.debug('配置加载完成', {
                services: this.services.length,
                currentLLM: this.currentServices.llm,
                currentVLM: this.currentServices.vlm
            });
            return true;
        } catch (error) {
            logger.error('加载配置失败', error);
            throw error;
        }
    }

    /**
     * 保存百度翻译配置
     */
    async _saveBaiduConfig(updates) {
        const owner = this._editor;
        try {
            const response = await fetch(APIService.getApiUrl('/config/baidu_translate'), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(updates)
            });
            if (!response.ok) throw new Error(`${tUI('保存失败')}：HTTP ${response.status}`);
            if (owner && this._editor === owner && owner.container.isConnected && !owner.container.closest('.modal-hide')) Object.assign(this.baiduConfig, updates);

            logger.debug('百度翻译配置已保存');

            // 触发配置同步事件
            this.notifyConfigChange();

            // 显示成功提示
            app.extensionManager.toast.add({
                severity: "success",
                summary: "百度翻译配置已保存",
                life: 2000
            });
            return true;
        } catch (error) {
            logger.error('保存百度翻译配置失败', error);
            app.extensionManager.toast.add({
                severity: "error",
                summary: "保存失败",
                detail: error.message,
                life: 3000
            });
            return false;
        }
    }

    /**
     * 创建API配置UI
     */
    _createAPIConfigUI(container) {
        // 创建标签页容器
        const tabContainer = document.createElement('div');
        tabContainer.className = 'api-config-tabs';

        // 创建标签页头部（动态生成所有服务商标签）
        const tabHeader = this._createTabHeader();
        tabContainer.appendChild(tabHeader);

        // 创建标签页内容容器
        const tabContent = document.createElement('div');
        tabContent.className = 'tab-content';

        // 创建百度翻译标签页
        const baiduContent = this._createBaiduTab();
        tabContent.appendChild(baiduContent);

        // 动态创建每个服务商的标签页内容
        this.services.forEach(service => {
            const serviceContent = this._createServiceContentTab(service);
            tabContent.appendChild(serviceContent);
        });

        tabContainer.appendChild(tabContent);
        container.appendChild(tabContainer);

        // 默认显示第一个标签页
        this._switchTab('baidu', tabHeader, tabContent);
    }

    /**
     * 创建标签页头部（包含所有服务商）
     */
    _createTabHeader() {
        const header = document.createElement('div');
        header.className = 'tab-header';

        // 百度翻译标签
        const baiduTab = this._createTabButton('baidu', tUI('百度翻译'), tUI('机器翻译'));
        header.appendChild(baiduTab);

        // 动态创建服务商标签
        this.services.forEach(service => {
            const tabButton = this._createTabButton(
                service.id,
                service.name || '未命名服务',
                service.description || ''
            );
            header.appendChild(tabButton);
        });

        // 创建"+"新增标签按钮
        const addButton = document.createElement('button');
        addButton.className = 'service-tab-add';
        addButton.innerHTML = '<i class="pi pi-plus"></i>';
        addButton.addEventListener('click', () => this._addNewService(header, header.nextElementSibling));
        header.appendChild(addButton);

        // 初始化拖拽排序
        new Sortable(header, {
            handle: '.tab-button',
            draggable: '.tab-button',
            filter: '.service-tab-add',  // 排除"+"按钮
            animation: 150,
            onEnd: async (evt) => {
                await this._updateServicesOrder();
            }
        });

        return header;
    }

    /**
     * 更新服务商顺序
     */
    async _updateServicesOrder() {
        try {
            // 从DOM读取当前标签顺序
            const header = document.querySelector('.tab-header');
            const buttons = header.querySelectorAll('.tab-button');
            const serviceIds = [];

            buttons.forEach(btn => {
                const tabId = btn.dataset.tab;
                // 排除特殊标签(如百度翻译)
                if (tabId && tabId !== 'baidu') {
                    serviceIds.push(tabId);
                }
            });

            // 调用后端API保存顺序
            const res = await fetch(APIService.getApiUrl('/services/order'), {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ service_ids: serviceIds })
            });

            const result = await res.json();

            if (result.success) {
                // 更新本地服务列表顺序
                const orderedServices = [];
                serviceIds.forEach(id => {
                    const service = this.services.find(s => s.id === id);
                    if (service) {
                        orderedServices.push(service);
                    }
                });

                // 添加未在orderedServices中的服务
                this.services.forEach(s => {
                    if (!orderedServices.find(os => os.id === s.id)) {
                        orderedServices.push(s);
                    }
                });

                this.services = orderedServices;

                logger.debug('服务商顺序已更新', { order: serviceIds });

                // 触发配置同步事件
                this.notifyConfigChange();
            } else {
                throw new Error(result.error || '更新顺序失败');
            }
        } catch (error) {
            logger.error('更新服务商顺序失败', error);
            app.extensionManager.toast.add({
                severity: "error",
                summary: "更新顺序失败",
                detail: error.message,
                life: 3000
            });
        }
    }


    /**
     * 创建单个标签按钮
     */
    _createTabButton(tabId, title, subtitle) {
        const button = document.createElement('button');
        button.className = 'tab-button';
        button.dataset.tab = tabId;

        // 标签标题
        const titleEl = document.createElement('div');
        titleEl.className = 'tab-title';
        titleEl.textContent = title;
        button.appendChild(titleEl);

        // 标签小字（介绍）
        if (subtitle) {
            const subtitleEl = document.createElement('div');
            subtitleEl.className = 'tab-subtitle';
            subtitleEl.textContent = subtitle;
            button.appendChild(subtitleEl);
        }

        // 点击切换标签
        button.addEventListener('click', () => {
            this._switchTab(tabId, button.parentElement, button.parentElement.nextElementSibling);
        });

        // 为服务商标签添加右键菜单（百度翻译和预置服务商除外）
        // 预置服务商不可编辑/删除，只有用户自定义的服务商才能使用右键菜单
        const isPresetService = APIConfigManager.PRESET_SERVICE_IDS.includes(tabId);
        if (tabId !== 'baidu' && !isPresetService) {
            this._attachServiceContextMenu(button, tabId, title);
        }

        return button;
    }

    /**
     * 切换标签页
     */
    _switchTab(tabId, header, contentContainer) {
        // 更新标签按钮状态
        header.querySelectorAll('.tab-button').forEach(btn => {
            if (btn.dataset.tab === tabId) {
                btn.classList.add('active');
            } else {
                btn.classList.remove('active');
            }
        });

        // 显示对应内容
        contentContainer.querySelectorAll('.tab-pane').forEach(pane => {
            pane.style.display = pane.dataset.tab === tabId ? 'block' : 'none';
        });
    }

    /**
     * 为服务标签附加右键菜单
     */
    _attachServiceContextMenu(button, serviceId, serviceName) {
        createContextMenu({
            target: button,
            items: [
                {
                    label: '修改服务商名称',
                    icon: 'pi-pencil',
                    onClick: () => {
                        this._editServiceName(button, serviceId, serviceName);
                    }
                },
                {
                    separator: true
                },
                {
                    label: '删除服务',
                    icon: 'pi-trash',
                    danger: true,  // 标记为危险操作，图标显示红色
                    onClick: () => {
                        this._deleteService(serviceId, serviceName);
                    }
                }
            ]
        });
    }

    /**
     * 修改服务商名称
     */
    _editServiceName(triggerButton, serviceId, currentName) {
        const service = this.services.find(s => s.id === serviceId);
        if (!service) return;

        createConfirmPopup({
            target: triggerButton,
            message: '修改服务商信息',
            icon: 'pi-pencil',
            position: 'bottom',
            confirmLabel: '保存',
            cancelLabel: '取消',
            renderFormContent: (formContainer) => {
                // 服务商名称输入框
                const nameInput = createInputGroup('服务商名称', '请输入服务商名称');
                nameInput.input.value = service.name || currentName;
                nameInput.input.dataset.fieldName = 'serviceName';
                formContainer.appendChild(nameInput.group);

                // 服务商介绍输入框
                const descInput = createInputGroup('服务商介绍', '请输入服务商介绍（可选）');
                descInput.input.value = service.description || '';
                descInput.input.dataset.fieldName = 'serviceDescription';
                formContainer.appendChild(descInput.group);
            },
            onConfirm: async (formContainer) => {
                try {
                    const nameInput = formContainer.querySelector('[data-field-name="serviceName"]');
                    const descInput = formContainer.querySelector('[data-field-name="serviceDescription"]');

                    const newName = nameInput.value.trim();
                    const newDescription = descInput.value.trim();

                    if (!newName) {
                        app.extensionManager.toast.add({
                            severity: "warn",
                            summary: "请输入服务商名称",
                            life: 2000
                        });
                        throw new Error('服务商名称不能为空');
                    }

                    // 更新服务商信息
                    if (!await this._updateService(serviceId, { name: newName, description: newDescription })) return false;

                    // 更新按钮显示
                    const titleEl = triggerButton.querySelector('.tab-title');
                    const subtitleEl = triggerButton.querySelector('.tab-subtitle');

                    if (titleEl) {
                        titleEl.textContent = newName;
                    }

                    if (subtitleEl) {
                        subtitleEl.textContent = newDescription;
                    } else if (newDescription) {
                        // 如果之前没有副标题，现在添加一个
                        const newSubtitleEl = document.createElement('div');
                        newSubtitleEl.className = 'tab-subtitle';
                        newSubtitleEl.textContent = newDescription;
                        triggerButton.appendChild(newSubtitleEl);
                    }

                } catch (error) {
                    logger.error('更新服务商信息失败', error);
                    app.extensionManager.toast.add({
                        severity: "error",
                        summary: "更新失败",
                        detail: error.message,
                        life: 3000
                    });
                    throw error;
                }
            }
        });
    }


    /**
     * 创建服务商内容标签页
     */
    _createServiceContentTab(service) {
        const pane = document.createElement('div');
        pane.className = 'tab-pane';
        pane.dataset.tab = service.id;
        pane.style.display = 'none';
        pane.style.padding = '16px';

        // 服务商配置卡片（复用现有的卡片创建逻辑）
        const card = this._createServiceCard(service);
        pane.appendChild(card);

        return pane;
    }

    /**
     * 新增服务商
     */
    async _addNewService(headerElement, contentElement) {
        // 获取触发按钮作为定位参考
        const triggerButton = headerElement.querySelector('.service-tab-add');

        // 显示确认气泡框
        createConfirmPopup({
            target: triggerButton,
            message: '创建新的服务商',
            icon: 'pi-plus-circle',
            position: 'left',
            confirmLabel: '创建',
            cancelLabel: '取消',
            renderFormContent: (formContainer) => {
                // 服务商名称输入框
                const nameInput = createInputGroup('服务商名称', '请输入服务商名称');
                nameInput.input.value = tUI('新服务商');
                nameInput.input.dataset.fieldName = 'serviceName';
                formContainer.appendChild(nameInput.group);

                // 服务商介绍输入框
                const descInput = createInputGroup('服务商介绍', '请输入服务商介绍（可选）');
                descInput.input.dataset.fieldName = 'serviceDescription';
                formContainer.appendChild(descInput.group);
            },
            onConfirm: async (formContainer) => {
                try {
                    // 获取表单数据
                    const nameInput = formContainer.querySelector('[data-field-name="serviceName"]');
                    const descInput = formContainer.querySelector('[data-field-name="serviceDescription"]');

                    const serviceName = nameInput.value.trim();
                    const serviceDescription = descInput.value.trim();

                    if (!serviceName) {
                        app.extensionManager.toast.add({
                            severity: "warn",
                            summary: "请输入服务商名称",
                            life: 2000
                        });
                        throw new Error('服务商名称不能为空');
                    }

                    // 创建服务商
                    const res = await fetch(APIService.getApiUrl('/services'), {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            type: 'openai_compatible',
                            name: serviceName,
                            description: serviceDescription,
                            base_url: 'https://api.example.com/v1',
                            api_key: ''
                        })
                    });

                    const result = await res.json();

                    if (result.success) {
                        app.extensionManager.toast.add({
                            severity: "success",
                            summary: "新服务商已创建",
                            detail: `${serviceName} ${tUI('创建成功')}`,
                            life: 3000
                        });

                        // 重新加载配置
                        if (!headerElement.isConnected || headerElement.closest('.modal-hide') || !await this._loadAllConfigs()) return;

                        // 获取新创建的服务
                        const newService = this.services.find(s => s.id === result.service_id);
                        if (newService) {
                            // 创建新标签按钮（插入到"+"按钮前）
                            const addButton = headerElement.querySelector('.service-tab-add');
                            const newTabButton = this._createTabButton(
                                newService.id,
                                newService.name || '未命名服务',
                                newService.description || ''
                            );
                            headerElement.insertBefore(newTabButton, addButton);

                            // 创建新内容标签页
                            const newContentPane = this._createServiceContentTab(newService);
                            contentElement.appendChild(newContentPane);

                            // 切换到新标签
                            this._switchTab(newService.id, headerElement, contentElement);
                        }

                        // 触发配置同步事件
                        this.notifyConfigChange();
                    } else {
                        throw new Error(result.error || '创建失败');
                    }
                } catch (error) {
                    logger.error('创建服务商失败', error);
                    app.extensionManager.toast.add({
                        severity: "error",
                        summary: "创建失败",
                        detail: error.message,
                        life: 3000
                    });
                    throw error;
                }
            }
        });
    }

    /**
     * 创建百度翻译标签页
     */
    _createBaiduTab() {
        const pane = document.createElement('div');
        pane.className = 'tab-pane';
        pane.dataset.tab = 'baidu';

        const section = createFormGroup('百度翻译配置', [
            { text: '开通百度翻译服务', url: 'https://fanyi-api.baidu.com/' }
        ]);
        section.classList.add('baidu-translate-section');

        // 为链接添加图标,与其他服务保持统一
        const linkElement = section.querySelector('.settings-service-link');
        if (linkElement) {
            const icon = document.createElement('i');
            icon.className = 'pi pi-star';
            icon.style.marginRight = '4px';
            linkElement.insertBefore(icon, linkElement.firstChild);
        }

        const appIdInput = createInputGroup('AppID', '请输入百度翻译 AppID');
        appIdInput.input.title = tUI('百度翻译应用的 AppID，不是模型服务商名称。');
        appIdInput.input.value = this.baiduConfig.app_id || '';
        const secretInput = createInputGroup('Secret Key', '请输入百度翻译密钥', 'password');
        secretInput.input.title = tUI('与 AppID 配对的百度翻译密钥。请勿分享密钥或含密钥的截图。');
        secretInput.input.value = this.baiduConfig.secret_key || '';
        for (const [input, field] of [[appIdInput.input, 'app_id'], [secretInput.input, 'secret_key']]) {
            input.addEventListener('change', async () => {
                const value = input.value.trim();
                if (!await this._saveBaiduConfig({ [field]: value }) && input.value.trim() === value) {
                    input.value = this.baiduConfig[field] || '';
                }
            });
        }

        section.appendChild(appIdInput.group);
        section.appendChild(secretInput.group);
        pane.appendChild(section);

        return pane;
    }

    /**
     * 创建通用服务商标签页（二级标签页结构）
     */
    _createServicesTab() {
        const pane = document.createElement('div');
        pane.className = 'tab-pane services-tab-pane';
        pane.dataset.tab = 'services';
        // 样式已移至CSS

        // 二级标签页导航
        const subTabNav = document.createElement('div');
        subTabNav.className = 'service-sub-tabs';
        // 样式已移至CSS

        // 二级标签页内容容器
        const subTabContent = document.createElement('div');
        subTabContent.className = 'service-sub-content';

        // 获取通用服务商（OpenAI 兼容 + Anthropic + Gemini 原生都归在通用服务商标签页下）
        const genericServices = this.services.filter(s => PROTOCOLS.some(p => p.value === s.type));

        // 创建服务商标签
        genericServices.forEach((service, index) => {
            // 创建标签按钮
            const tabButton = this._createServiceTabButton(service);
            subTabNav.appendChild(tabButton);

            // 创建标签内容
            const tabContentPane = this._createServiceTabContent(service);
            subTabContent.appendChild(tabContentPane);

            // 默认选中第一个
            if (index === 0) {
                tabButton.classList.add('active');
                tabContentPane.style.display = 'block';
            }
        });

        // 创建"+"新增标签按钮
        const addTabButton = document.createElement('button');
        addTabButton.className = 'service-tab-add';
        addTabButton.textContent = '+';
        addTabButton.addEventListener('click', () => this._addNewServiceTab(subTabNav, subTabContent));
        subTabNav.appendChild(addTabButton);

        // 如果没有任何服务商，显示空状态
        if (genericServices.length === 0) {
            const emptyHint = document.createElement('div');
            emptyHint.className = 'empty-state-hint';
            emptyHint.innerHTML = `
                <div style="font-size: 48px; margin-bottom: 16px;">📦</div>
                <div style="font-size: 16px; margin-bottom: 8px;">暂无服务商</div>
                <div style="font-size: 14px;">点击右上角"+"按钮新增第一个服务商</div>
            `;
            subTabContent.appendChild(emptyHint);
        }

        pane.appendChild(subTabNav);
        pane.appendChild(subTabContent);
        return pane;
    }

    /**
     * 创建服务商标签按钮
     */
    _createServiceTabButton(service) {
        const button = document.createElement('button');
        button.className = 'service-tab-button';
        button.dataset.serviceId = service.id;

        // 标签标题
        const title = document.createElement('div');
        title.className = 'service-tab-title';
        title.textContent = service.name || '未命名服务';

        // 标签小字（介绍）
        const subtitle = document.createElement('div');
        subtitle.className = 'service-tab-subtitle';
        subtitle.textContent = service.description || '';

        button.appendChild(title);
        if (service.description) {
            button.appendChild(subtitle);
        }

        // 点击切换
        button.addEventListener('click', () => {
            this._switchServiceTab(service.id);
        });

        return button;
    }

    /**
     * 切换服务商标签
     */
    _switchServiceTab(serviceId) {
        const container = document.querySelector('.services-tab-pane');
        if (!container) return;

        // 更新标签按钮状态
        const buttons = container.querySelectorAll('.service-tab-button');
        buttons.forEach(btn => {
            if (btn.dataset.serviceId === serviceId) {
                btn.classList.add('active');
                btn.style.background = 'var(--p-primary-500)';
                btn.style.color = 'white';
                btn.querySelector('.service-tab-title').style.color = 'white';
                const subtitle = btn.querySelector('.service-tab-subtitle');
                if (subtitle) {
                    subtitle.style.color = 'rgba(255, 255, 255, 0.8)';
                }
            } else {
                btn.classList.remove('active');
                btn.style.background = 'transparent';
                btn.style.color = 'var(--p-text-color)';
                btn.querySelector('.service-tab-title').style.color = 'var(--p-text-color)';
                const subtitle = btn.querySelector('.service-tab-subtitle');
                if (subtitle) {
                    subtitle.style.color = 'var(--p-text-muted-color)';
                }
            }
        });

        // 更新内容显示
        const panes = container.querySelectorAll('.service-content-pane');
        panes.forEach(pane => {
            pane.style.display = pane.dataset.serviceId === serviceId ? 'block' : 'none';
        });
    }

    /**
     * 创建服务商标签内容
     */
    _createServiceTabContent(service) {
        const contentPane = document.createElement('div');
        contentPane.className = 'service-content-pane';
        contentPane.dataset.serviceId = service.id;
        contentPane.style.cssText = `
            display: none;
        `;

        // 这里先创建一个简单的占位内容，后续会完善
        const card = this._createServiceCard(service);
        contentPane.appendChild(card);

        return contentPane;
    }

    /**
     * 添加新服务商标签
     */
    async _addNewServiceTab(navContainer, contentContainer) {
        // 调用后端API创建新服务商
        try {
            const res = await fetch(APIService.getApiUrl('/services'), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    type: 'openai_compatible',
                    name: tUI('新服务商'),
                    description: '',
                    base_url: 'https://api.example.com/v1',
                    api_key: ''
                })
            });

            const result = await res.json();

            if (result.success) {
                app.extensionManager.toast.add({
                    severity: "success",
                    summary: "新服务商已创建",
                    detail: tUI("请填写配置信息"),
                    life: 3000
                });

                // 重新加载配置
                if (!navContainer.isConnected || navContainer.closest('.modal-hide') || !await this._loadAllConfigs()) return;

                // 获取新创建的服务
                const newService = this.services.find(s => s.id === result.service_id);
                if (newService) {
                    // 创建新标签按钮（插入到"+"按钮前）
                    const newTabButton = this._createServiceTabButton(newService);
                    const addButton = navContainer.querySelector('.service-tab-add');
                    navContainer.insertBefore(newTabButton, addButton);

                    // 创建新内容
                    const newContentPane = this._createServiceTabContent(newService);
                    contentContainer.appendChild(newContentPane);

                    // 移除空状态提示（如果有）
                    const emptyHint = contentContainer.querySelector('.empty-state-hint');
                    if (emptyHint) {
                        emptyHint.remove();
                    }

                    // 切换到新标签
                    this._switchServiceTab(newService.id);
                }
            } else {
                throw new Error(result.error || '创建失败');
            }
        } catch (error) {
            logger.error('创建服务商失败', error);
            app.extensionManager.toast.add({
                severity: "error",
                summary: "创建失败",
                detail: error.message,
                life: 3000
            });
        }
    }

    /**
     * 创建Ollama标签页
     */
    _createOllamaTab() {
        const pane = document.createElement('div');
        pane.className = 'tab-pane';
        pane.dataset.tab = 'ollama';
        // 样式已移至CSS

        const ollamaService = this.services.find(s => s.type === 'ollama');

        if (ollamaService) {
            const card = this._createServiceCard(ollamaService);
            pane.appendChild(card);
        } else {
            const hint = document.createElement('div');
            hint.className = 'empty-state-hint-small';
            hint.textContent = 'Ollama服务未配置';
            pane.appendChild(hint);
        }

        return pane;
    }

    /**
     * 创建服务商卡片
     */
    _createServiceCard(service) {
        const card = document.createElement('div');
        card.className = 'service-card';
        card.dataset.serviceId = service.id;  // 添加serviceId到dataset

        // 服务商标题 - 根据服务名称检测是否需要添加外部链接
        const titleText = service.name || service.id;
        const descText = service.description ? ` ${tUI('信息配置')}` : '';
        const fullTitle = `1️⃣ ${titleText}${descText}`;

        // 检测服务名称,添加对应的申请链接
        const links = [];
        const serviceName = (service.name || '').toLowerCase();
        const serviceId = (service.id || '').toLowerCase();
        const searchText = `${serviceName} ${serviceId}`.toLowerCase();

        // 智谱服务检测
        if (searchText.includes('智谱') || searchText.includes('zhipu')) {
            links.push({
                text: '开通智谱API服务',
                url: 'https://www.bigmodel.cn/invite?icode=Wz1tQAT40T9M8vwp%2F1db7nHEaazDlIZGj9HxftzTbt4%3D',
                icon: 'pi-star'
            });
        }

        // 硅基流动服务检测
        if (searchText.includes('硅基') || searchText.includes('siliconflow') || searchText.includes('silicon')) {
            links.push({
                text: '开通硅基流动API服务',
                url: 'https://cloud.siliconflow.cn/i/FCDL2zBQ',
                icon: 'pi-star'
            });
        }

        // xflow服务检测
        if (searchText.includes('xflow')) {
            links.push({
                text: '开通xflow API服务',
                url: 'https://api.xflow.cc/register?aff=Z063',
                icon: 'pi-star'
            });
        }

        // 使用createFormGroup创建带链接的标题,或者普通标题
        let titleSection;
        if (links.length > 0) {
            titleSection = createFormGroup(fullTitle, links.map(link => ({
                text: link.text,
                url: link.url
            })));
            // 为链接添加图标
            const linkElements = titleSection.querySelectorAll('.settings-service-link');
            linkElements.forEach((linkElem, index) => {
                if (links[index] && links[index].icon) {
                    const icon = document.createElement('i');
                    icon.className = `pi ${links[index].icon}`;
                    icon.style.marginRight = '4px';
                    linkElem.insertBefore(icon, linkElem.firstChild);
                }
            });
        } else {
            // 没有链接时,创建普通标题
            titleSection = document.createElement('div');
            titleSection.className = 'settings-form-section';
            const titleElement = document.createElement('h3');
            titleElement.className = 'settings-form-section-title';
            titleElement.textContent = fullTitle;
            titleSection.appendChild(titleElement);
        }

        // 如果是 Ollama 服务，在标题后方添加提示 tooltip
        if (service.type === 'ollama') {
            const titleElement = titleSection.querySelector('.settings-form-section-title');
            if (titleElement) {
                // 确保 h3 可以包含其他元素，设置为 flex 以对齐图标
                titleElement.style.display = 'inline-flex';
                titleElement.style.alignItems = 'center';

                const icon = document.createElement('i');
                icon.className = 'pi pi-info-circle service-setting-info-icon';
                icon.style.marginLeft = '8px';
                icon.style.fontSize = '14px';
                icon.style.color = 'var(--p-text-muted-color)';
                icon.style.cursor = 'help';
                titleElement.appendChild(icon);
                
                createTooltip({
                    target: icon,
                    content: '建议不要在地址后方添加 /v1。不加 /v1 会走原生 Ollama API，加了 /v1 则会走 OpenAI 兼容请求格式。',
                    position: 'top'
                });
            }
        }

        card.appendChild(titleSection);

        // 基本信息
        const baseUrlInput = createInputGroup('Base URL', 'https://api.example.com/v1');
        baseUrlInput.input.title = tUI('填写服务商文档中的基础地址和版本前缀，不要再附加生成接口路径。');
        baseUrlInput.input.value = service.base_url || '';
        // 预置地址仍不可改，但允许聚焦、选中和复制。
        if (service.id === 'zhipu' || service.id === 'xFlow') {
            baseUrlInput.input.readOnly = true;
            baseUrlInput.input.title = tUI('该预置服务商的 Base URL 不可修改');
        }

        baseUrlInput.input.addEventListener('change', async (e) => {
            const value = e.target.value.trim();
            if (!await this._updateService(service.id, { base_url: value }) && e.target.value.trim() === value) {
                e.target.value = service.base_url || '';
            }
        });

        const apiKeyInput = createInputGroup('API Key', '请输入API Key', 'password');
        apiKeyInput.input.title = tUI('此服务商的访问密钥。修改后移开焦点保存，请勿公开分享。');
        apiKeyInput.input.value = service.api_key || '';

        // 失焦时保存
        apiKeyInput.input.addEventListener('blur', async (e) => {
            const newApiKey = e.target.value.trim();
            if (newApiKey !== (service.api_key || '')) {
                if (!await this._updateService(service.id, { api_key: newApiKey }) && e.target.value.trim() === newApiKey) {
                    e.target.value = service.api_key || '';
                }
            }
        });

        // ---接口协议选择---
        // 决定用哪种协议格式发请求：
        //   openai_compatible → POST {base_url}/chat/completions，Authorization: Bearer
        //   responses         → POST {base_url}/responses，Authorization: Bearer
        //   anthropic         → POST {base_url}/messages，x-api-key + anthropic-version
        //   gemini            → POST {base_url}/models/{model}:streamGenerateContent，x-goog-api-key
        // Ollama 有独立的原生分支，不在这里提供切换。
        let protocolSelect = null;
        if (service.type !== 'ollama') {
            const protocolOptions = PROTOCOLS;
            const currentProtocol = protocolOptions.find(p => p.value === service.type)?.value || 'openai_compatible';
            protocolSelect = createSelectGroup('接口协议', protocolOptions, currentProtocol);
            protocolSelect.group.title = tUI('按服务商开放的接口选择，而不是按模型名称选择；协议决定请求路径、鉴权和消息格式。');
            const streamRow = document.createElement('label');
            streamRow.className = 'pa-responses-stream';
            streamRow.hidden = currentProtocol !== 'responses';
            const stream = document.createElement('input');
            stream.type = 'checkbox';
            stream.checked = service.responses_stream !== false;
            stream.addEventListener('change', async () => {
                stream.disabled = true;
                const value = stream.checked;
                if (!await this._updateService(service.id, { responses_stream: value })) stream.checked = !value;
                stream.disabled = false;
            });
            const hint = document.createElement('small');
            hint.textContent = tUI('关闭后使用非流式 JSON。图像反推节点单独按请求模式执行。');
            streamRow.append(stream, tUI('Responses 流式输出'), hint);
            protocolSelect.streamRow = streamRow;

            // 预置服务商的协议固定，不允许修改
            if (service.id === 'zhipu' || service.id === 'xFlow') {
                protocolSelect.select.disabled = true;
                protocolSelect.group.style.opacity = '0.6';
                protocolSelect.group.style.pointerEvents = 'none';
                protocolSelect.group.title = tUI('该预置服务商的接口协议不可修改');
            } else {
                protocolSelect.select.addEventListener('change', async (e) => {
                    const newType = e.target.value;
                    const previous = protocolOptions.some(o => o.value === service.type) ? service.type : 'openai_compatible';
                    if (newType === previous) return;
                    protocolSelect.select.disabled = true;
                    protocolSelect.group.style.pointerEvents = 'none';
                    try {
                        if (!await this._updateService(service.id, { type: newType })) {
                            protocolSelect.updateOptions(protocolOptions, previous);
                        } else {
                            service.type = newType;
                            streamRow.hidden = newType !== 'responses';
                        }
                    } finally {
                        protocolSelect.select.disabled = false;
                        protocolSelect.group.style.pointerEvents = '';
                    }
                });
            }
        }

        if (protocolSelect) {
            card.append(protocolSelect.group, protocolSelect.streamRow);
        }
        card.appendChild(baseUrlInput.group);
        card.appendChild(apiKeyInput.group);

        // === 服务配置区域（简化版） ===
        // 创建配置项容器
        const settingsInlineContainer = document.createElement('div');
        settingsInlineContainer.className = 'service-settings-inline';


        // ---启用高级参数开关---
        const advancedParamsContainer = document.createElement('div');
        advancedParamsContainer.className = 'service-setting-item';

        const advancedParamsLabel = document.createElement('span');
        advancedParamsLabel.className = 'service-setting-label';
        advancedParamsLabel.textContent = tUI('启用高级参数');

        const advancedParamsIcon = document.createElement('i');
        advancedParamsIcon.className = 'pi pi-info-circle service-setting-info-icon';

        // 添加 tooltip
        createTooltip({
            target: advancedParamsIcon,
            content: tUI('开启后，图像反推标准模式发送采样参数和输出上限，具体受协议约束。关闭后仍可单独设置上限。精简模式忽略这些参数。'),
            position: 'top'
        });

        const advancedParamsLabelWrapper = document.createElement('div');
        advancedParamsLabelWrapper.className = 'service-setting-label-wrapper';
        advancedParamsLabelWrapper.appendChild(advancedParamsLabel);
        advancedParamsLabelWrapper.appendChild(advancedParamsIcon);

        // 创建开关
        const advancedParamsSwitchWrapper = document.createElement('label');
        advancedParamsSwitchWrapper.className = 'switch-wrapper';

        const advancedParamsInput = document.createElement('input');
        advancedParamsInput.type = 'checkbox';
        advancedParamsInput.checked = service.enable_advanced_params ?? false;

        const advancedParamsSlider = document.createElement('span');
        advancedParamsSlider.className = `switch-slider${advancedParamsInput.checked ? ' checked' : ''}`;

        const advancedParamsButton = document.createElement('span');
        advancedParamsButton.className = `switch-button${advancedParamsInput.checked ? ' checked' : ''}`;
        advancedParamsSlider.appendChild(advancedParamsButton);

        advancedParamsInput.addEventListener('change', async (e) => {
            const isChecked = e.target.checked;
            if (isChecked) {
                advancedParamsSlider.classList.add('checked');
                advancedParamsButton.classList.add('checked');
            } else {
                advancedParamsSlider.classList.remove('checked');
                advancedParamsButton.classList.remove('checked');
            }
            advancedParamsInput.disabled = true;
            if (!await this._updateService(service.id, { enable_advanced_params: isChecked })) {
                advancedParamsInput.checked = !isChecked;
                advancedParamsSlider.classList.toggle('checked', !isChecked);
                advancedParamsButton.classList.toggle('checked', !isChecked);
            }
            advancedParamsInput.disabled = false;
        });

        advancedParamsSwitchWrapper.appendChild(advancedParamsInput);
        advancedParamsSwitchWrapper.appendChild(advancedParamsSlider);

        advancedParamsContainer.appendChild(advancedParamsLabelWrapper);
        advancedParamsContainer.appendChild(advancedParamsSwitchWrapper);
        settingsInlineContainer.appendChild(advancedParamsContainer);

        // ---过滤思维链输出开关---
        const filterThinkingContainer = document.createElement('div');
        filterThinkingContainer.className = 'service-setting-item';

        const filterThinkingLabel = document.createElement('span');
        filterThinkingLabel.className = 'service-setting-label';
        filterThinkingLabel.textContent = tUI('过滤思维链输出');

        const filterThinkingIcon = document.createElement('i');
        filterThinkingIcon.className = 'pi pi-info-circle service-setting-info-icon';

        // 添加 tooltip
        createTooltip({
            target: filterThinkingIcon,
            content: tUI('只过滤返回内容，不关闭模型推理，也不减少已使用的 Token。训练集打标建议开启。'),
            position: 'top'
        });

        const filterThinkingLabelWrapper = document.createElement('div');
        filterThinkingLabelWrapper.className = 'service-setting-label-wrapper';
        filterThinkingLabelWrapper.appendChild(filterThinkingLabel);
        filterThinkingLabelWrapper.appendChild(filterThinkingIcon);

        // 创建开关
        const filterThinkingSwitchWrapper = document.createElement('label');
        filterThinkingSwitchWrapper.className = 'switch-wrapper';

        const filterThinkingInput = document.createElement('input');
        filterThinkingInput.type = 'checkbox';
        filterThinkingInput.checked = service.filter_thinking_output ?? true;

        const filterThinkingSlider = document.createElement('span');
        filterThinkingSlider.className = `switch-slider${filterThinkingInput.checked ? ' checked' : ''}`;

        const filterThinkingButton = document.createElement('span');
        filterThinkingButton.className = `switch-button${filterThinkingInput.checked ? ' checked' : ''}`;
        filterThinkingSlider.appendChild(filterThinkingButton);

        filterThinkingInput.addEventListener('change', async (e) => {
            const isChecked = e.target.checked;
            if (isChecked) {
                filterThinkingSlider.classList.add('checked');
                filterThinkingButton.classList.add('checked');
            } else {
                filterThinkingSlider.classList.remove('checked');
                filterThinkingButton.classList.remove('checked');
            }
            filterThinkingInput.disabled = true;
            if (!await this._updateService(service.id, { filter_thinking_output: isChecked })) {
                filterThinkingInput.checked = !isChecked;
                filterThinkingSlider.classList.toggle('checked', !isChecked);
                filterThinkingButton.classList.toggle('checked', !isChecked);
            }
            filterThinkingInput.disabled = false;
        });

        filterThinkingSwitchWrapper.appendChild(filterThinkingInput);
        filterThinkingSwitchWrapper.appendChild(filterThinkingSlider);

        filterThinkingContainer.appendChild(filterThinkingLabelWrapper);
        filterThinkingContainer.appendChild(filterThinkingSwitchWrapper);
        settingsInlineContainer.appendChild(filterThinkingContainer);

        // Ollama专属:自动释放模型开关(仅前端UI)
        if (service.type === 'ollama') {
            const autoUnloadContainer = document.createElement('div');
            autoUnloadContainer.className = 'service-setting-item';

            const autoUnloadLabel = document.createElement('span');
            autoUnloadLabel.className = 'service-setting-label';
            autoUnloadLabel.textContent = tUI('自动释放模型');

            const autoUnloadIcon = document.createElement('i');
            autoUnloadIcon.className = 'pi pi-info-circle service-setting-info-icon';

            // 添加 tooltip
            createTooltip({
                target: autoUnloadIcon,
                content: '请求完成后自动卸载模型以释放显存。⚠️ 该选项只对前端小助手生效，各节点上有各自独立的同名选项。',
                position: 'top'
            });

            const autoUnloadLabelWrapper = document.createElement('div');
            autoUnloadLabelWrapper.className = 'service-setting-label-wrapper';
            autoUnloadLabelWrapper.appendChild(autoUnloadLabel);
            autoUnloadLabelWrapper.appendChild(autoUnloadIcon);

            // 创建开关
            const autoUnloadSwitchWrapper = document.createElement('label');
            autoUnloadSwitchWrapper.className = 'switch-wrapper';

            const autoUnloadInput = document.createElement('input');
            autoUnloadInput.type = 'checkbox';
            autoUnloadInput.checked = service.auto_unload !== false;

            const autoUnloadSlider = document.createElement('span');
            autoUnloadSlider.className = `switch-slider${autoUnloadInput.checked ? ' checked' : ''}`;

            const autoUnloadButton = document.createElement('span');
            autoUnloadButton.className = `switch-button${autoUnloadInput.checked ? ' checked' : ''}`;
            autoUnloadSlider.appendChild(autoUnloadButton);

            autoUnloadInput.addEventListener('change', async (e) => {
                const isChecked = e.target.checked;
                if (isChecked) {
                    autoUnloadSlider.classList.add('checked');
                    autoUnloadButton.classList.add('checked');
                } else {
                    autoUnloadSlider.classList.remove('checked');
                    autoUnloadButton.classList.remove('checked');
                }
                autoUnloadInput.disabled = true;
                if (!await this._updateService(service.id, { auto_unload: isChecked })) {
                    autoUnloadInput.checked = !isChecked;
                    autoUnloadSlider.classList.toggle('checked', !isChecked);
                    autoUnloadButton.classList.toggle('checked', !isChecked);
                }
                autoUnloadInput.disabled = false;
            });

            autoUnloadSwitchWrapper.appendChild(autoUnloadInput);
            autoUnloadSwitchWrapper.appendChild(autoUnloadSlider);

            autoUnloadContainer.appendChild(autoUnloadLabelWrapper);
            autoUnloadContainer.appendChild(autoUnloadSwitchWrapper);
            settingsInlineContainer.appendChild(autoUnloadContainer);
        }

        card.appendChild(settingsInlineContainer);

        // LLM模型部分
        const llmSection = this._createModelSection(service, 'llm');
        card.appendChild(llmSection);

        // VLM模型部分
        const vlmSection = this._createModelSection(service, 'vlm');
        card.appendChild(vlmSection);

        return card;
    }


    /**
     * 创建模型配置部分
     */
    _createModelSection(service, modelType) {
        const section = document.createElement('div');
        section.className = 'settings-form-section';
        section.style.marginTop = '16px';

        // 标题行（包含模型类型和+按钮）
        const titleRow = document.createElement('div');
        titleRow.style.cssText = `
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 12px;
        `;

        const title = document.createElement('h5');
        title.className = 'settings-form-section-title';
        title.textContent = modelType === 'llm'
            ? tUI('2️⃣ 添加翻译、提示词优化的大语言模型 (LLM)')
            : tUI('3️⃣ 添加图像、视频反推的视觉模型 (VLM)');
        title.style.margin = '0';
        title.style.display = 'inline-flex';
        title.style.alignItems = 'center';

        const modelHintIcon = document.createElement('i');
        modelHintIcon.className = 'pi pi-exclamation-circle service-setting-info-icon';
        modelHintIcon.style.marginLeft = '8px';
        modelHintIcon.style.fontSize = '14px';
        modelHintIcon.style.color = 'var(--p-text-muted-color)';
        modelHintIcon.style.cursor = 'help';
        title.appendChild(modelHintIcon);

        createTooltip({
            target: modelHintIcon,
            content: '建议优先选择非思考模型或指令型（-instruct）模型，以减少思维链输出、截断和响应不稳定的问题。',
            position: 'top'
        });

        // 添加模型按钮
        const addButton = document.createElement('button');
        addButton.className = 'p-button p-component p-button-sm';
        addButton.innerHTML = `<span class="p-button-icon-left pi pi-plus"></span><span class="p-button-label">${tUI('添加模型')}</span>`;
        addButton.addEventListener('click', () => this._showAddModelDialog(service, modelType, modelsContainer));

        titleRow.appendChild(title);
        titleRow.appendChild(addButton);
        section.appendChild(titleRow);

        // 模型标签容器（可拖动排序）
        const modelsContainer = document.createElement('div');
        modelsContainer.className = 'models-container';
        modelsContainer.dataset.serviceId = service.id;
        modelsContainer.dataset.modelType = modelType;

        const models = modelType === 'llm' ? service.llm_models : service.vlm_models;

        if (models && models.length > 0) {
            models.forEach((model) => {
                const modelTag = this._createModelTag(model, service, modelType);
                modelsContainer.appendChild(modelTag);
            });

            // 初始化Sortable拖动排序并保存实例
            modelsContainer.sortableInstance = new Sortable(modelsContainer, {
                animation: 150,
                ghostClass: 'sortable-ghost',
                handle: '.model-tag',  // 整个标签都可以拖动
                onEnd: async (evt) => {
                    // 拖动结束后更新模型顺序
                    await this._updateModelOrder(service.id, modelType, modelsContainer);
                }
            });
        } else {
            const emptyHint = document.createElement('div');
            emptyHint.className = 'empty-hint';
            emptyHint.textContent = tUI('暂无配置模型，点击"+ 添加模型"开始配置');
            emptyHint.style.cssText = `
                font-size: 12px;
                color: var(--p-text-muted-color);
                padding: 8px;
            `;
            modelsContainer.appendChild(emptyHint);
        }

        section.appendChild(modelsContainer);

        // 移除固定的高级设置区域 - 现在点击模型标签时弹出气泡框编辑

        return section;
    }

    /**
     * 创建模型标签
     */
    _createModelTag(model, service, modelType) {
        const tag = document.createElement('div');
        tag.className = `model-tag${model.is_default ? ' default' : ''}`;
        tag.dataset.modelName = model.name;
        tag.dataset.selected = 'false';

        // 模型图标
        const iconSpan = document.createElement('i');
        iconSpan.className = 'pi pi-sparkles model-tag-icon';
        tag.appendChild(iconSpan);

        // 模型名称
        const nameSpan = document.createElement('span');
        nameSpan.className = 'model-tag-name';
        nameSpan.textContent = model.name;
        tag.appendChild(nameSpan);

        // 默认标记
        if (model.is_default) {
            const defaultBadge = document.createElement('span');
            defaultBadge.className = 'model-tag-badge';
            defaultBadge.textContent = tUI('默认');
            tag.appendChild(defaultBadge);
        }

        // 删除按钮
        const deleteBtn = document.createElement('button');
        deleteBtn.innerHTML = '×';
        deleteBtn.className = 'model-delete-btn';
        deleteBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            this._deleteModel(service, modelType, model.name, tag);
        });
        tag.appendChild(deleteBtn);

        // ---点击选中状态---
        tag.addEventListener('click', (e) => {
            // 如果点击的是删除按钮,不触发选中
            if (e.target.closest('.model-delete-btn')) {
                return;
            }
            // 移除同容器内其他标签的选中状态
            const container = tag.parentElement;
            if (container) {
                container.querySelectorAll('.model-tag.selected').forEach(t => {
                    t.classList.remove('selected');
                });
            }
            // 添加当前标签的选中状态
            tag.classList.add('selected');
        });

        // ---右键菜单---
        // 使用函数形式动态获取菜单项,确保每次显示菜单时都能获取最新的模型状态
        const getMenuItems = () => {
            // 从本地数据中获取最新的模型状态
            const models = modelType === 'llm' ? service.llm_models : service.vlm_models;
            const currentModel = models.find(m => m.name === model.name);
            const isDefault = currentModel ? currentModel.is_default : false;

            return [
                {
                    label: '设为默认模型',
                    icon: 'pi-star',
                    disabled: isDefault, // 动态获取当前是否为默认模型
                    onClick: () => {
                        this._setDefaultModel(service, modelType, model.name, tag);
                    }
                },
                { separator: true }, // 分隔线
                {
                    label: '修改模型参数设置',
                    icon: 'pi-cog',
                    onClick: () => {
                        this._selectModelForEdit(service, modelType, model.name, tag);
                    }
                }
            ];
        };

        createContextMenu({
            target: tag,
            items: getMenuItems
        });

        return tag;
    }

    /**
     * 选中模型进行编辑（弹出气泡框）
     */
    _selectModelForEdit(service, modelType, modelName, tagElement) {
        // 保存this引用
        const self = this;

        // 服务列表可能已经重载；不要继续编辑旧标签闭包中的副本。
        service = this.services.find(s => s.id === service.id) || service;
        const models = modelType === 'llm' ? service.llm_models : service.vlm_models;
        const selectedModel = models.find(m => m.name === modelName);

        if (!selectedModel) return;

        // 弹出气泡框编辑参数
        createConfirmPopup({
            target: tagElement,
            message: `模型参数设置`,
            icon: 'pi-cog',
            position: 'right',
            confirmLabel: '保存',
            cancelLabel: '取消',
            renderFormContent: (formContainer) => {
                // 为表单容器添加横向布局类
                formContainer.classList.add('model-params-form');

                if (modelType === 'vlm') {
                    const row = document.createElement('div');
                    row.className = 'pa-caption-policy';
                    const label = document.createElement('label');
                    label.textContent = tUI('图像反推节点 · 请求模式');
                    const mode = document.createElement('select');
                    mode.className = 'pa-thinking-style-select';
                    mode.dataset.fieldName = 'caption_mode';
                    const native = ['anthropic', 'gemini', 'ollama'].includes(service.type);
                    for (const [id, name] of Object.entries({ inherit: '跟随全局', standard: '标准（流式）', json: '标准（非流式）', minimal: '精简（非流式）' })) {
                        mode.add(new Option(tUI(name), id));
                    }
                    mode.value = native ? 'standard' : selectedModel.caption_mode || 'inherit';
                    if (!mode.value) mode.value = 'inherit';
                    mode.disabled = native;
                    const hint = document.createElement('div');
                    hint.className = 'pa-caption-hint';
                    hint.setAttribute('aria-live', 'polite');
                    const updateHint = () => {
                        const global = app.ui?.settings?.getSettingValue?.('PromptAssistant.Settings.CaptionRequestMode') || 'standard';
                        const effective = mode.value === 'inherit' ? global : mode.value;
                        const prefix = !native && mode.value === 'inherit'
                            ? `${Array.from(mode.options).find(o => o.value === effective)?.text || ''} · ` : '';
                        hint.textContent = prefix + (native ? tUI('该服务使用标准流式请求。') : effective === 'minimal'
                            ? tUI('精简模式：只发模型与消息，思考、采样和 Token 上限均不发送。节点可覆盖。')
                            : tUI('节点可覆盖此设置。标准模式的采样参数由服务商的高级参数开关控制。'));
                        row.classList.toggle('is-minimal', !native && effective === 'minimal');
                    };
                    mode.addEventListener('change', updateHint);
                    updateHint();
                    label.appendChild(mode);
                    row.append(label, hint);
                    formContainer.appendChild(row);
                }

                // 温度 (Temperature)
                const tempInput = createInputGroup('温度 (Temperature)', '0.0 - 2.0', 'number');
                tempInput.input.title = tUI('控制采样随机程度；通常越低越集中，越高变化越大。是否发送取决于协议和高级参数设置。');
                tempInput.input.min = '0';
                tempInput.input.max = '2';
                tempInput.input.step = '0.1';
                tempInput.input.value = selectedModel.temperature ?? 0.7;
                tempInput.input.dataset.fieldName = 'temperature';
                tempInput.group.style.width = '155px';
                formContainer.appendChild(tempInput.group);

                // 核采样 (Top-P)
                const topPInput = createInputGroup('核采样 (Top-P)', '0.0 - 1.0', 'number');
                topPInput.input.title = tUI('按累计概率限制候选词范围；较低通常更集中。部分协议不支持与温度同时发送。');
                topPInput.input.min = '0';
                topPInput.input.max = '1';
                topPInput.input.step = '0.1';
                topPInput.input.value = selectedModel.top_p ?? 0.9;
                topPInput.input.dataset.fieldName = 'top_p';
                topPInput.group.style.width = '120px';
                formContainer.appendChild(topPInput.group);

                appendOutputLimit(formContainer, service, selectedModel);

                // ---- 模型级「思考档位」勾选 ----
                // 档位一律给全（默认/关闭/低/中/高/超高/max/ultra），不做任何自动识别：
                // 第三方 OpenAI 兼容网关经常「模型名照抄、参数自定」，有的模型能收
                // reasoning_effort=xhigh，有的只能开/关，靠模型名推断必然猜错。
                // 勾选后，节点上的「思考档位」下拉框只会出现这些档位；
                // 未设置列表 = 全部可用；只勾默认 = 仅默认。
                const thinkingSection = document.createElement('div');
                thinkingSection.className = 'pa-model-thinking-levels';

                const thinkingTitle = document.createElement('div');
                thinkingTitle.className = 'pa-model-thinking-levels-title';
                thinkingTitle.textContent = tUI('思考档位');
                thinkingSection.appendChild(thinkingTitle);

                const thinkingHint = document.createElement('div');
                thinkingHint.className = 'pa-model-thinking-levels-hint';
                thinkingHint.textContent = tUI('默认档始终保留。点选其他档位，限制节点可选范围。');
                thinkingSection.appendChild(thinkingHint);

                const tagWrap = document.createElement('div');
                tagWrap.className = 'pa-thinking-level-tags';
                thinkingSection.appendChild(tagWrap);

                // 中文原文与后端 services/thinking_control.py 的 THINKING_LEVELS 保持一致
                const ALL_THINKING_LEVELS = ['默认（不干预）', '关闭', '低', '中', '高', '超高', 'max', 'ultra'];
                const DEFAULT_THINKING_LEVEL = ALL_THINKING_LEVELS[0];

                const savedLevels = Array.isArray(selectedModel.thinking_levels)
                    ? selectedModel.thinking_levels.filter((lv) => typeof lv === 'string')
                    : [];
                const selectedLevels = new Set([DEFAULT_THINKING_LEVEL, ...savedLevels.filter(lv => ALL_THINKING_LEVELS.includes(lv))]);
                // false = 还没手动勾选（表示“全部可用”）；true = 用户手动挑过
                let manualMode = savedLevels.length > 0;

                const renderTags = () => {
                    tagWrap.innerHTML = '';
                    ALL_THINKING_LEVELS.forEach((level) => {
                        const tag = document.createElement('button');
                        tag.type = 'button';
                        tag.className = 'pa-thinking-level-tag';
                        tag.dataset.level = level;
                        tag.textContent = tUI(level === '关闭' ? '关闭思考' : level);
                        tag.disabled = level === DEFAULT_THINKING_LEVEL;
                        const active = manualMode ? selectedLevels.has(level) : true;
                        if (active) tag.classList.add('active');
                        tag.setAttribute('aria-pressed', active ? 'true' : 'false');
                        tag.title = tag.disabled ? tUI('默认（不干预）') : tUI('点击切换该档位是否出现在节点的思考档位下拉框中');
                        tag.addEventListener('click', () => {
                            if (!manualMode) {
                                // 第一次点击：从“全部可用”切到手动模式，先把所有档位点亮
                                manualMode = true;
                                ALL_THINKING_LEVELS.forEach((lv) => selectedLevels.add(lv));
                            }
                            if (selectedLevels.has(level)) {
                                selectedLevels.delete(level);
                            } else {
                                selectedLevels.add(level);
                            }
                            tag.classList.toggle('active', selectedLevels.has(level));
                            tag.setAttribute('aria-pressed', String(selectedLevels.has(level)));
                        });
                        tagWrap.appendChild(tag);
                    });
                };
                renderTags();

                // ---- 思考参数「风格」----
                // 档位决定节点菜单，风格决定实际请求字段。预览使用后端的同一套映射。
                const styleSection = document.createElement('div');
                styleSection.className = 'pa-model-thinking-style';

                const styleTitle = document.createElement('div');
                styleTitle.className = 'pa-model-thinking-levels-title';
                styleTitle.textContent = tUI('思考参数风格');
                const help = document.createElement('button');
                help.type = 'button';
                help.className = 'pa-style-info';
                help.textContent = '!';
                help.title = tUI('点击查看各档位发送的参数及适用范围');
                help.setAttribute('aria-label', help.title);
                help.setAttribute('aria-expanded', 'false');
                styleTitle.appendChild(help);
                styleSection.appendChild(styleTitle);

                const styleHint = document.createElement('div');
                styleHint.className = 'pa-model-thinking-levels-hint';
                styleHint.textContent = tUI('自动按接口和模型选择参数，不保证服务商支持每一档。');
                styleSection.appendChild(styleHint);

                const styleSelect = document.createElement('select');
                styleSelect.className = 'pa-thinking-style-select';
                styleSelect.setAttribute('aria-label', tUI('思考参数风格'));
                let selectedStyle = selectedModel.thinking_style || 'auto';
                styleSelect.disabled = true;
                styleSelect.add(new Option('…', selectedStyle));
                styleSection.appendChild(styleSelect);
                const custom = document.createElement('div');
                custom.className = 'pa-style-custom';
                custom.hidden = true;
                const editor = document.createElement('textarea');
                editor.setAttribute('aria-label', tUI('自定义（按档位填写 JSON）'));
                editor.dir = 'ltr';
                editor.spellcheck = false;
                editor.maxLength = 8192;
                const savedCustom = selectedModel.thinking_custom ? JSON.stringify(selectedModel.thinking_custom, null, 2) : '';
                editor.value = savedCustom;
                const example = document.createElement('button');
                example.type = 'button';
                example.className = 'pa-token-preset';
                example.textContent = tUI('填入示例');
                const instructions = document.createElement('p');
                instructions.textContent = tUI('键名使用中文档位或 max、ultra。仅允许当前协议的思考字段；未填写的档位不发送。');
                custom.append(instructions, editor, example);
                styleSection.append(custom);
                const invalid = tUI('自定义参数无效或与当前协议不符，不发送。');
                const readCustom = () => {
                    if (selectedStyle !== 'custom' || styleSelect.disabled) return undefined;
                    try {
                        const parsed = JSON.parse(editor.value);
                        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) return parsed;
                    } catch { /* Explain invalid JSON without echoing the input. */ }
                    throw new Error(invalid);
                };

                const guide = document.createElement('div');
                guide.className = 'pa-style-guide';
                guide.hidden = true;
                const paragraph = text => {
                    const p = document.createElement('p');
                    p.textContent = tUI(text);
                    guide.appendChild(p);
                };
                const summary = document.createElement('strong');
                const note = document.createElement('p');
                const list = document.createElement('dl');
                list.dir = 'ltr';
                const modeNotice = document.createElement('p');
                modeNotice.className = 'pa-preview-warning';
                modeNotice.textContent = tUI('精简模式：只发模型与消息，思考、采样和 Token 上限均不发送。节点可覆盖。');
                guide.append(summary, note, modeNotice, list);
                paragraph('上方开关只决定节点能选哪些档。风格决定怎样把档位写入请求，不会修改模型能力。默认不发思考参数；关闭只尝试抑制，过滤思维链只影响返回文本。');
                paragraph('这是标准请求的首选参数，不是联网检测。相同参数代表档位合并；max、ultra 不保证更强。服务商可能忽略或拒绝，兼容重试可能移除参数。图像精简模式全部省略。');
                styleSection.appendChild(guide);

                let revision = 0, timer, current;
                const render = () => {
                    modeNotice.hidden = !formContainer.querySelector('.pa-caption-policy.is-minimal');
                    if (guide.hidden || !current) return;
                    const global = Number(app.ui?.settings?.getSettingValue?.('PromptAssistant.Settings.VisionMaxTokens'));
                    const follow = formContainer.querySelector('[data-field-name=max_tokens_mode]:checked').value === 'provider';
                    const always = app.ui?.settings?.getSettingValue?.('PromptAssistant.Settings.AlwaysSendMaxTokens') ?? true;
                    const sendsLimit = global > 0 || always || service.enable_advanced_params || service.type === 'anthropic'
                        || (modelType === 'llm' && service.type === 'gemini');
                    const limit = follow ? null : global > 0 ? global : formContainer.querySelector('[data-field-name=max_tokens]').valueAsNumber;
                    const protocol = PROTOCOLS.find(p => p.value === service.type)?.text || (current.family === 'chat' ? 'Ollama /v1' : 'Ollama');
                    const auto = styleSelect.value === 'auto' ? `${tUI('自动（按接口和模型）')} → ` : '';
                    summary.textContent = `${modelName} · ${tUI(protocol)}\n${auto}${tUI(current.style_label)}`;
                    const codes = current.diagnostic_codes || {};
                    const unknown = Object.values(codes).some(code => code === 'unknown' || code === 'unknown_merged');
                    note.textContent = unknown ? tUI('第三方或未知接口，支持情况需向服务商确认。') : '';
                    note.hidden = !unknown;
                    list.replaceChildren();
                    for (const [level, params] of Object.entries(current.preview)) {
                        const dt = document.createElement('dt');
                        const dd = document.createElement('dd');
                        dt.textContent = tUI(level === '关闭' ? '关闭思考' : level);
                        dd.textContent = Object.keys(params).length ? JSON.stringify(params) : tUI('不发送思考参数');
                        const budget = params.thinking?.budget_tokens ?? params.thinkingConfig?.thinkingBudget ?? params.thinking_budget;
                        const warning = (sendsLimit || params.thinking?.budget_tokens) && limit > 0 && budget > 0 && budget >= limit;
                        const code = codes[level];
                        const status = document.createElement('small');
                        status.dir = 'auto';
                        status.classList.toggle('pa-preview-warning', !!warning || ['unsupported', 'invalid', 'off', 'oss'].includes(code));
                        if (warning) status.textContent = `${tUI('思考预算达到或超过输出上限')} (${budget} ≥ ${limit})`;
                        else if (code === 'merged' || code === 'unknown_merged') {
                            const same = Object.keys(current.preview).filter(k => k !== level && JSON.stringify(current.preview[k]) === JSON.stringify(params));
                            status.textContent = `= ${same.map(k => tUI(k === '关闭' ? '关闭思考' : k)).join(' / ')}`;
                            status.title = tUI(current.diagnostics[level]);
                        } else if (!['unknown', 'default', 'preview'].includes(code)) status.textContent = tUI(current.diagnostics[level]);
                        if (status.textContent) dd.append(status);
                        list.append(dt, dd);
                    }
                };
                const preview = async (initial = false) => {
                    const id = ++revision;
                    clearTimeout(timer);
                    current = null;
                    summary.textContent = tUI('思考参数风格') + ' …';
                    note.textContent = '';
                    list.replaceChildren();
                    const query = new URLSearchParams({ raw: '1', by_id: '1', kind: modelType,
                        value: `${service.id}/${modelName}`, style: selectedStyle });
                    try {
                        const options = { cache: 'no-store', signal: AbortSignal.timeout(6000) };
                        if (!initial && selectedStyle === 'custom') {
                            options.method = 'POST';
                            options.headers = { 'Content-Type': 'application/json' };
                            options.body = JSON.stringify({ thinking_custom: readCustom() });
                        }
                        const response = await fetch(`${APIService.getApiUrl('/thinking_levels')}?${query}`, options);
                        const data = await response.json();
                        if (revision !== id || !guide.isConnected) return;
                        if (response.status === 400) throw new Error(invalid);
                        if (!response.ok || !data.preview || !data.options?.length || !data.diagnostics) throw new Error('No local preview');
                        if (initial) {
                            styleSelect.replaceChildren(...data.options.map(item => new Option(tUI(item.label), item.id)));
                            // A protocol switch must not erase a saved style from another protocol.
                            styleSelect.value = data.options.some(item => item.id === selectedStyle) ? selectedStyle : 'auto';
                            styleSelect.disabled = false;
                            editor.placeholder = JSON.stringify(data.example, null, 2);
                        }
                        custom.hidden = styleSelect.value !== 'custom';
                        example.disabled = !!editor.value.trim();
                        const mismatch = Object.values(data.diagnostic_codes || {}).includes('invalid');
                        styleHint.textContent = mismatch ? invalid : styleSelect.value !== selectedStyle
                            ? tUI('原风格不适用于当前协议，暂用自动，保留原设置。') : tUI(data.note);
                        current = data;
                        render();
                    } catch (error) {
                        if (id === revision) summary.textContent = styleHint.textContent = error.message === invalid
                            ? invalid : tUI('暂时无法预览，请确认已重启 ComfyUI。');
                    }
                };
                styleSelect.addEventListener('change', () => {
                    selectedStyle = styleSelect.value;
                    custom.hidden = selectedStyle !== 'custom';
                    if (!custom.hidden && !editor.value.trim()) {
                        ++revision;
                        current = null;
                        list.replaceChildren();
                        styleHint.textContent = summary.textContent = instructions.textContent;
                        note.textContent = '';
                        example.disabled = false;
                    } else preview();
                });
                editor.addEventListener('input', () => {
                    ++revision;
                    current = null;
                    list.replaceChildren();
                    example.disabled = !!editor.value.trim();
                    clearTimeout(timer);
                    timer = setTimeout(() => { if (editor.isConnected && !custom.hidden) preview(); }, 300);
                });
                example.onclick = () => {
                    if (!editor.value.trim()) editor.value = editor.placeholder;
                    preview();
                };
                formContainer.addEventListener('pa-limit-change', render);
                formContainer.querySelector('[data-field-name=caption_mode]')?.addEventListener('change', render);
                help.addEventListener('click', () => {
                    guide.hidden = !guide.hidden;
                    help.setAttribute('aria-expanded', String(!guide.hidden));
                    render();
                    if (!guide.hidden && styleSelect.disabled) preview(true);
                    requestAnimationFrame(() => {
                        const panel = styleSection.closest('.pa-confirm-popup-content');
                        if (panel && !guide.hidden) panel.scrollTop += styleTitle.getBoundingClientRect().top - panel.getBoundingClientRect().top - 12;
                    });
                });

                formContainer.appendChild(thinkingSection);
                formContainer.appendChild(styleSection);
                preview(true);

                formContainer.__paThinkingState = {
                    get levels() {
                        return manualMode && selectedLevels.size < ALL_THINKING_LEVELS.length ? ALL_THINKING_LEVELS.filter(lv => selectedLevels.has(lv)) : [];
                    },
                    get style() {
                        return selectedStyle;
                    },
                    get custom() {
                        // Preserve a saved profile from a different protocol when editing unrelated settings.
                        if (selectedModel.thinking_style === 'custom' && editor.value === savedCustom) return undefined;
                        return readCustom();
                    },
                };
            },
            onConfirm: async (formContainer) => {
                try {
                    // 获取表单数据
                    const temperature = parseFloat(formContainer.querySelector('[data-field-name="temperature"]').value);
                    const top_p = parseFloat(formContainer.querySelector('[data-field-name="top_p"]').value);
                    const max_tokens_mode = formContainer.querySelector('[data-field-name="max_tokens_mode"]:checked').value;
                    const entered = formContainer.querySelector('[data-field-name="max_tokens"]').valueAsNumber;
                    const max_tokens = max_tokens_mode === 'provider' && (!Number.isSafeInteger(entered) || entered < 1)
                        ? selectedModel.max_tokens ?? 4096 : entered;
                    const mode = formContainer.querySelector('[data-field-name="caption_mode"]');

                    // 验证数据
                    if (isNaN(temperature) || temperature < 0 || temperature > 2) {
                        app.extensionManager.toast.add({
                            severity: "warn",
                            summary: "温度值无效",
                            detail: "温度值应在 0 到 2 之间",
                            life: 2000
                        });
                        throw new Error('温度值无效');
                    }

                    if (isNaN(top_p) || top_p < 0 || top_p > 1) {
                        app.extensionManager.toast.add({
                            severity: "warn",
                            summary: "核采样值无效",
                            detail: "核采样值应在 0 到 1 之间",
                            life: 2000
                        });
                        throw new Error('核采样值无效');
                    }

                    if (!Number.isSafeInteger(max_tokens) || max_tokens < 1) {
                        app.extensionManager.toast.add({
                            severity: "warn",
                            summary: "最大Token数无效",
                            detail: "最大Token数应填大于等于 1 的整数",
                            life: 2000
                        });
                        throw new Error('最大Token数无效');
                    }

                    // 思考档位：[] 表示不限制（使用模型支持的全部档位）
                    const thinkingLevels = formContainer.__paThinkingState
                        ? formContainer.__paThinkingState.levels
                        : [];
                    // 思考参数风格：auto 表示按协议、地址和模型选择
                    const thinkingStyle = formContainer.__paThinkingState
                        ? (formContainer.__paThinkingState.style || 'auto')
                        : 'auto';

                    const thinkingCustom = formContainer.__paThinkingState?.custom;
                    await self._updateModelParams(service.id, modelType, modelName, {
                        temperature,
                        top_p,
                        max_tokens,
                        max_tokens_mode,
                        thinking_levels: thinkingLevels,
                        thinking_style: thinkingStyle,
                        ...(thinkingCustom !== undefined ? { thinking_custom: thinkingCustom } : {}),
                        ...(mode && !mode.disabled ? { caption_mode: mode.value } : {}),
                    });

                    // 更新本地数据
                    selectedModel.temperature = temperature;
                    selectedModel.top_p = top_p;
                    selectedModel.max_tokens = max_tokens;
                    selectedModel.max_tokens_mode = max_tokens_mode;
                    selectedModel.thinking_levels = thinkingLevels;
                    selectedModel.thinking_style = thinkingStyle;
                    if (thinkingCustom !== undefined) selectedModel.thinking_custom = thinkingCustom;
                    if (mode && !mode.disabled) selectedModel.caption_mode = mode.value;

                    // 清掉档位缓存并刷新画布上的节点，让新设置立刻生效
                    refreshAllThinkingLevelOptions();

                    app.extensionManager.toast.add({
                        severity: "success",
                        summary: "参数已更新",
                        detail: `${modelName} ${tUI('的参数已保存')}`,
                        life: 2000
                    });
                } catch (error) {
                    logger.error('更新模型参数失败', error);
                    app.extensionManager.toast.add({
                        severity: "error",
                        summary: "更新失败",
                        detail: error.message,
                        life: 3000
                    });
                    throw error;
                }
            }
        });
    }

    /**
     * 批量更新模型参数
     */
    async _updateModelParams(serviceId, modelType, modelName, params) {
        if (!serviceId) {
            logger.error("更新模型参数失败: serviceId为空");
            throw new Error("服务ID不能为空");
        }
        try {
            const url = APIService.getApiUrl(`/services/${encodeURIComponent(serviceId)}/models/parameter`);
            const res = await fetch(url, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ model_type: modelType, model_name: modelName, parameters: params }),
            });
            const result = await res.json();
            if (!res.ok || !result.success) throw new Error(result.error || `更新参数失败: ${res.status}`);

            logger.debug(`已批量更新模型参数: ${modelName}`, params);

        } catch (error) {
            logger.error('批量更新模型参数失败', error);
            throw error;
        }
    }


    /**
     * 获取可用模型列表
     */
    async _getAvailableModels(service, modelType) {
        try {
            // 调用后端API获取模型列表
            const res = await fetch(APIService.getApiUrl(`/services/${service.id}/models?model_type=${modelType}`));
            const result = await res.json();

            // 返回结果包含success、models或error
            return result;

        } catch (error) {
            logger.error(`获取模型列表异常: ${error.message}`);
            return {
                success: false,
                error: `网络错误: ${error.message}`
            };
        }
    }

    /**
     * 显示添加模型列表框（使用多选组件）
     */
    _showAddModelDialog(service, modelType, container) {
        // 获取触发按钮
        const addBtn = event.target.closest('button');

        // 使用新的多选listbox组件
        createMultiSelectListbox({
            triggerElement: addBtn,
            placeholder: `${tUI('搜索')}${modelType === 'llm' ? 'LLM' : 'VLM'}${tUI('模型...')}`,
            fetchItems: async () => {
                const result = await this._getAvailableModels(service, modelType);

                if (!result.success) {
                    throw new Error(result.error || '获取模型列表失败');
                }

                return result.models[modelType] || [];
            },
            onConfirm: async (selectedModels, searchInputValue) => {
                // 如果没有勾选模型,但搜索框有内容,则将搜索框内容作为模型名称添加
                if (selectedModels.length === 0 && searchInputValue && searchInputValue.trim()) {
                    const modelName = searchInputValue.trim();
                    await this._addModel(service, modelType, modelName, container);
                } else {
                    // 批量添加选中的模型
                    for (const modelName of selectedModels) {
                        await this._addModel(service, modelType, modelName, container);
                    }
                }
            }
        });
    }

    /**
     * 获取推荐模型列表（已移除，返回空数组）
     */
    async _getRecommendedModels(modelType) {
        // 推荐模型已移除，所有模型从服务商API获取
        return [];
    }

    /**
     * 添加模型
     */
    async _addModel(service, modelType, modelName, container) {
        try {
            // 调用后端API添加模型
            const res = await fetch(APIService.getApiUrl(`/services/${service.id}/models`), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    model_type: modelType,
                    model_name: modelName,
                    temperature: 0.7,
                    top_p: 0.9,
                    max_tokens: 4096
                })
            });

            const result = await res.json();

            if (!result.success) {
                throw new Error(result.error || '添加模型失败');
            }

            // 更新本地数据
            const modelList = modelType === 'llm' ? service.llm_models : service.vlm_models;
            if (!modelList) {
                if (modelType === 'llm') {
                    service.llm_models = [];
                } else {
                    service.vlm_models = [];
                }
            }

            const updatedList = modelType === 'llm' ? service.llm_models : service.vlm_models;
            updatedList.push({
                name: modelName,
                is_default: updatedList.length === 0,
                temperature: 0.7,
                top_p: 0.9,
                max_tokens: 4096
            });

            // 移除空提示
            const emptyHint = container.querySelector('.empty-hint');
            if (emptyHint) {
                emptyHint.remove();
            }

            // 添加新标签
            const newTag = this._createModelTag({
                name: modelName,
                is_default: updatedList.length === 1
            }, service, modelType);
            container.appendChild(newTag);

            // 初始化或更新Sortable（确保新添加的标签可以拖动）
            // 先销毁旧的Sortable实例（如果存在）
            if (container.sortableInstance) {
                container.sortableInstance.destroy();
            }

            // 创建新的Sortable实例
            container.sortableInstance = new Sortable(container, {
                animation: 150,
                ghostClass: 'sortable-ghost',
                handle: '.model-tag',
                onEnd: async (evt) => {
                    await this._updateModelOrder(service.id, modelType, container);
                }
            });

            app.extensionManager.toast.add({
                severity: "success",
                summary: "模型已添加",
                life: 2000
            });

        } catch (error) {
            logger.error('添加模型失败', error);
            app.extensionManager.toast.add({
                severity: "error",
                summary: "添加失败",
                detail: error.message,
                life: 3000
            });
        }
    }

    /**
     * 删除模型
     */
    async _deleteModel(service, modelType, modelName, tagElement) {
        // 使用createSettingsDialog创建确认窗口
        createSettingsDialog({
            title: `<i class="pi pi-exclamation-triangle" style="margin-right: 8px; color: var(--p-orange-500);"></i>${tUI('确认删除')}`,
            isConfirmDialog: true,
            dialogClassName: 'confirm-dialog',
            saveButtonText: tUI('删除'),
            saveButtonIcon: 'pi-trash',
            isDangerButton: true,
            cancelButtonText: tUI('取消'),
            renderContent: (content) => {
                content.className = 'confirm-dialog-content-simple';

                const confirmMessage = document.createElement('p');
                confirmMessage.className = 'confirm-dialog-message-simple';
                confirmMessage.textContent = `${tUI('确定要删除模型')} "${modelName}" ${tUI('吗？')}`;

                content.appendChild(confirmMessage);
            },
            onSave: async () => {
                try {
                    // 调用后端API删除模型
                    const res = await fetch(APIService.getApiUrl(`/services/${service.id}/models/${modelType}/${encodeURIComponent(modelName)}`), {
                        method: 'DELETE'
                    });

                    const result = await res.json();

                    if (!result.success) {
                        throw new Error(result.error || '删除模型失败');
                    }

                    // 更新本地数据
                    const models = modelType === 'llm' ? service.llm_models : service.vlm_models;
                    const index = models.findIndex(m => m.name === modelName);
                    if (index >= 0) {
                        models.splice(index, 1);
                    }

                    // 移除标签
                    tagElement.remove();

                    // 如果删除后为空，显示空提示
                    const container = tagElement.parentElement;
                    if (container && container.children.length === 0) {
                        const emptyHint = document.createElement('div');
                        emptyHint.className = 'empty-hint';
                        emptyHint.textContent = tUI('暂无配置模型，点击"+ 添加模型"开始配置');
                        emptyHint.style.cssText = `
                            font-size: 12px;
                            color: var(--p-text-muted-color);
                            padding: 8px;
                        `;
                        container.appendChild(emptyHint);
                    }

                    app.extensionManager.toast.add({
                        severity: "success",
                        summary: "模型已删除",
                        life: 2000
                    });

                    return true; // 允许关闭对话框

                } catch (error) {
                    logger.error('删除模型失败', error);
                    app.extensionManager.toast.add({
                        severity: "error",
                        summary: "删除失败",
                        detail: error.message,
                        life: 3000
                    });
                    return false; // 阻止关闭对话框
                }
            }
        });
    }

    /**
     * 设置默认模型
     */
    async _setDefaultModel(service, modelType, modelName, tagElement) {
        try {
            // 调用后端API设置默认模型
            const res = await fetch(APIService.getApiUrl(`/services/${service.id}/models/default`), {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    model_type: modelType,
                    model_name: modelName
                })
            });

            const result = await res.json();

            if (!result.success) {
                throw new Error(result.error || '设置默认模型失败');
            }

            // 更新本地数据
            const models = modelType === 'llm' ? service.llm_models : service.vlm_models;
            models.forEach(m => {
                m.is_default = m.name === modelName;
            });

            // ---直接更新DOM，无需重新加载---
            const container = tagElement?.parentElement;
            if (container) {
                // 移除所有标签的默认状态
                container.querySelectorAll('.model-tag').forEach(tag => {
                    tag.classList.remove('default');
                    // 移除旧的默认标记
                    const oldBadge = tag.querySelector('.model-tag-badge');
                    if (oldBadge) {
                        oldBadge.remove();
                    }
                });

                // 为新的默认模型添加样式和标记
                if (tagElement) {
                    tagElement.classList.add('default');
                    // 在名称后面添加默认标记
                    const nameSpan = tagElement.querySelector('.model-tag-name');
                    if (nameSpan) {
                        const defaultBadge = document.createElement('span');
                        defaultBadge.className = 'model-tag-badge';
                        defaultBadge.textContent = tUI('默认');
                        nameSpan.after(defaultBadge);
                    }
                }
            }

            app.extensionManager.toast.add({
                severity: "success",
                summary: `${tUI('已设置')} "${modelName}" ${tUI('为默认模型')}`,
                life: 2000
            });

        } catch (error) {
            logger.error('设置默认模型失败', error);
            app.extensionManager.toast.add({
                severity: "error",
                summary: "设置失败",
                detail: error.message,
                life: 3000
            });
        }
    }

    /**
     * 更新模型顺序
     */
    async _updateModelOrder(serviceId, modelType, container) {
        try {
            const modelTags = container.querySelectorAll('.model-tag');
            const newOrder = Array.from(modelTags).map(tag => tag.dataset.modelName);

            // 调用后端API更新顺序
            const res = await fetch(APIService.getApiUrl(`/services/${serviceId}/models/order`), {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    model_type: modelType,
                    model_names: newOrder
                })
            });

            const result = await res.json();

            if (!result.success) {
                throw new Error(result.error || '更新模型顺序失败');
            }

            app.extensionManager.toast.add({
                severity: "success",
                summary: "模型顺序已更新",
                life: 2000
            });

        } catch (error) {
            logger.error('更新模型顺序失败', error);
            app.extensionManager.toast.add({
                severity: "error",
                summary: "更新失败",
                detail: error.message,
                life: 3000
            });
        }
    }

    /**
     * 删除服务商
     */
    async _deleteService(serviceId) {
        const owner = this._editor;
        // 查找服务名称
        const service = this.services.find(s => s.id === serviceId);
        const serviceName = service ? service.name : serviceId;

        // 使用createSettingsDialog创建确认窗口
        createSettingsDialog({
            title: `<i class="pi pi-exclamation-triangle" style="margin-right: 8px; color: var(--p-orange-500);"></i>${tUI('确认删除')}`,
            isConfirmDialog: true,
            dialogClassName: 'confirm-dialog',
            saveButtonText: tUI('删除'),
            saveButtonIcon: 'pi-trash',
            isDangerButton: true,
            cancelButtonText: tUI('取消'),
            renderContent: (content) => {
                content.className = 'confirm-dialog-content-simple';

                const confirmMessage = document.createElement('p');
                confirmMessage.className = 'confirm-dialog-message-simple';
                confirmMessage.textContent = `${tUI('确定要删除服务商')} "${serviceName}" ${tUI('吗？')}`;

                content.appendChild(confirmMessage);
            },
            onSave: async () => {
                try {
                    const res = await fetch(APIService.getApiUrl(`/services/${serviceId}`), {
                        method: 'DELETE'
                    });

                    const result = await res.json();

                    if (result.success) {
                        app.extensionManager.toast.add({
                            severity: "success",
                            summary: "删除成功",
                            life: 3000
                        });

                        // 重新加载配置并刷新UI
                        if (!await this._loadAllConfigs(owner)) return;

                        // 查找并移除对应的标签和内容
                        const tabButton = owner.container.querySelector(`.tab-button[data-tab="${CSS.escape(serviceId)}"]`);
                        if (tabButton) {
                            tabButton.remove();
                        }

                        const tabPane = owner.container.querySelector(`.tab-pane[data-tab="${CSS.escape(serviceId)}"]`);
                        if (tabPane) {
                            tabPane.remove();
                        }

                        // 自动切换到百度翻译标签
                        const header = owner.container.querySelector('.tab-header');
                        const contentContainer = owner.container.querySelector('.tab-content');
                        if (header && contentContainer) {
                            this._switchTab('baidu', header, contentContainer);
                        }

                        // 如果是最后一个服务商，显示空提示
                        const listContainer = owner.container.querySelector('.services-list');
                        if (listContainer && this.services.length === 0) {
                            const emptyHint = document.createElement('div');
                            emptyHint.style.cssText = `
                                text-align: center;
                                padding: 40px;
                                color: var(--p-text-muted-color);
                            `;
                            emptyHint.textContent = tUI('暂无服务商，点击"新增服务商"开始配置');
                            listContainer.appendChild(emptyHint);
                        }

                        // 触发配置同步事件
                        this.notifyConfigChange();

                        return true; // 允许关闭对话框
                    } else {
                        throw new Error(result.error || '删除失败');
                    }
                } catch (error) {
                    logger.error('删除服务商失败', error);
                    app.extensionManager.toast.add({
                        severity: "error",
                        summary: "删除失败",
                        detail: error.message,
                        life: 3000
                    });
                    return false; // 阻止关闭对话框
                }
            }
        });
    }

    /**
     * 更新服务商配置
     */
    async _updateService(serviceId, updates) {
        try {
            const res = await fetch(APIService.getApiUrl(`/services/${serviceId}`), {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(updates)
            });

            const result = await res.json();

            if (!res.ok || !result.success) {
                throw new Error(result.error || '更新失败');
            }

            // 同步更新本地内存中的服务商数据
            const service = this.services.find(s => s.id === serviceId);
            if (service) {
                Object.assign(service, updates);
            }

            // 触发配置同步事件
            this.notifyConfigChange();

            logger.debug('服务商配置已更新', serviceId);

            // 显示成功提示
            app.extensionManager.toast.add({
                severity: "success",
                summary: "服务商配置已更新",
                life: 2000
            });
            if ('name' in updates || 'type' in updates || 'base_url' in updates) refreshAllThinkingLevelOptions();
            return true;
        } catch (error) {
            logger.error('更新服务商失败', error);
            app.extensionManager.toast.add({
                severity: "error",
                summary: "更新失败",
                detail: error.message,
                life: 3000
            });
            return false;
        }
    }



    /**
     * 加载掩码后的API Key
     * @param {string} serviceId 服务商ID
     * @returns {Promise<string|null>} 掩码后的API Key
     */
    async _loadMaskedApiKey(serviceId) {
        try {
            const res = await fetch(APIService.getApiUrl(`/services/${serviceId}/masked`));
            const result = await res.json();

            if (result.success && result.service) {
                return result.service.api_key_masked || null;
            }

            return null;
        } catch (error) {
            logger.error('加载掩码API Key失败', error);
            return null;
        }
    }
}

// 导出API配置管理器实例
export const apiConfigManager = new APIConfigManager(); 
