// A separate browsing context keeps guide shortcuts, text selection and wheel events
// out of the graph without installing a global keyboard handler or a modal backdrop.
import { getCurrentUiLanguage, tUI } from '../utils/uiI18n.js';
import { APIService } from '../services/api.js';

const apiPath = '设置 › ✨提示词小助手 › 配置 › API管理器';
const modelPath = apiPath + ' › 服务商 › 右键模型 › 修改模型参数设置';
const topics = [
    ['入门', '首次配置：从服务商到第一次出词', apiPath, '先选择或添加服务商，按服务商文档填写协议、Base URL 和密钥，再把真实模型 ID 加到 LLM（翻译、优化）或 VLM（图像、视频）列表。回到设置的「配置」选择用途对应的服务。节点上另有本次运行使用的服务下拉框。'],
    ['入门', '在画布上使用小助手', '画布 › 支持的文本框或图像节点 › 小助手图标', '展开图标，在文本框旁使用翻译、优化、历史或标签；在图像旁使用中英文反推。可在设置的「系统」改变创建时机，在「界面」改变展开位置，在「小助手功能开关」单独关闭不需要的工具。'],
    ['入门', '翻译、节点帮助和笔记', '提示词输入框 › 翻译；侧边栏 › 节点帮助；Markdown 笔记', '文本翻译支持百度和 LLM；双语混合文本的方向和标点、空格、换行在「翻译功能设置」调整。节点帮助翻译针对文档，不会更改节点名称或参数值。需要输出给下游节点时，请使用工作流里的提示词翻译节点。'],
    ['入门', '历史记录、撤销和重做', '提示词输入框 › 小助手 › 历史记录', '查看以前的文本，选择记录恢复内容，或用撤销、重做逐步切换。操作前确认当前输入框。清理所有缓存会删除浏览器中保存的历史，不能靠重新打开面板恢复。'],
    ['入门', '标签库、收藏和自定义标签', '提示词输入框 › 小助手 › 标签工具', '选择词库或分类，也可搜索标签。点击标签操作当前提示词，右键菜单提供收藏；自定义标签还可编辑、删除。分类旁的加号用于新建标签，刷新按钮用于重新同步标签状态。'],
    ['API 与规则', '服务商名称、介绍和凭据', apiPath, '名称用于区分渠道，介绍可留空。Base URL 是基础地址而非完整的生成端点，API Key 是该服务的访问凭据，修改密钥后移开焦点以保存。预置的只读地址可以复制。百度翻译使用自己的 AppID 和 Secret Key，不填入模型的 API Key 栏。不要分享含密钥的截图或配置。'],
    ['API 与规则', '接口协议与 404', apiPath + ' › 接口协议 / Base URL', '按网关实际开放的接口选 OpenAI 兼容（Chat）、OpenAI Responses、Anthropic Messages 或 Gemini 原生，不按模型名字猜。Ollama 地址不加 /v1 使用原生接口，加 /v1 走兼容接口。404 先核对地址、版本前缀和模型 ID；不要重复拼接 /chat/completions、/responses 或 /messages。'],
    ['API 与规则', 'OpenAI Responses：流式与非流式', apiPath + ' › 服务商 › 接口协议', '仅当服务商开放 /v1/responses 时手动选择；不会自动切换协议。支持文本、单图、多图和视频抽帧，图片输入需视觉模型。请求发送 store: false，不提供连续对话或工具代理。图像反推节点按请求模式；其他请求看服务商页的 Responses 流式选项，开启用 SSE，关闭用非流式 JSON。'],
    ['API 与规则', '添加、排序与修改模型', apiPath + ' › LLM 或 VLM 模型列表', '把提供商的模型标识加到用途对应的列表；拖动标签调整顺序，右键模型打开参数设置。相同名称的文本与视觉模型可以有不同参数。只添加名称不会赋予模型识图能力。'],
    ['API 与规则', '温度、核采样和输出长度', modelPath, 'Temperature 调整采样随机程度；Top-P 限制参与采样的候选词累计概率。是否实际发送由协议、服务商高级参数及请求模式决定。最大输出 Token 数是单次生成预算，不是字数或上下文长度；思考和正文可能共用。点 12 个常用预设中的数字快速填入，再点恢复手动值；「更多档位」另有 131072 等 6 个预设。「恢复默认」回到已保存的模式和数值。'],
    ['API 与规则', '跟随服务商默认与自定义输出上限', modelPath + ' › 最大输出 Token 数 › !', '跟随服务商默认：保留手动值，但不发送输出上限，跳过全局上限及「总是发送」。这不等于无限输出。Anthropic Messages 必须填上限，只能自定义。自定义时若要使用各模型的数值，请把全局最大 Token 数设为 0。图像反推精简模式始终省略上限。'],
    ['API 与规则', '输出上限字段与兼容重试', modelPath + ' › 最大输出 Token 数', '发送上限时，OpenAI 官方 Chat 使用 max_completion_tokens，Responses 使用 max_output_tokens，Anthropic Messages 使用 max_tokens。兼容性降级重试可能去掉采样或思考参数，但保留已经发送的上限。'],
    ['API 与规则', '思考档位、参数风格与 ! 预览', modelPath + ' › 思考参数风格 › !', '接口协议决定请求格式，风格把档位翻译成请求字段。例如同选「高」，通用风格发送 reasoning_effort="high"，Qwen 开关只发 enable_thinking=true。高亮按钮只控制节点菜单，升级保留原有勾选和设置。默认不干预，关闭只是尝试，过滤不等于关闭。点 ! 查看首选参数，不会调用模型。档位合并表示参数相同；渠道未知时请核对服务商文档。'],
    ['API 与规则', '选择风格或按档位自定义 JSON', modelPath + ' › 思考参数风格', '优先用自动。按协议可选不发送思考参数、OpenRouter、Claude 自适应或预算、Gemini 等级或预算、Qwen 预算、GLM、Responses 等。自定义只允许协议对应的思考字段，键名用关闭、低、中、高、超高、max、ultra。例如 Responses 可填 {"高":{"reasoning":{"effort":"high"}}}。默认档和未填写的档位不发送思考参数。'],
    ['API 与规则', '视觉模型请求模式和计时', modelPath + ' › 图像反推请求模式', '图像反推节点取值顺序：节点明确选择 > 视觉模型覆盖 > 全局设置。OpenAI 兼容（Chat）和 Responses 可用标准流式、标准非流式和精简非流式。精简不发采样、思考或输出上限；并非强制模型不思考。分阶段计时和控制台流式进度是两项独立设置。'],
    ['API 与规则', '高级参数、过滤和 Ollama 卸载', apiPath + ' › 服务商开关', '高级参数控制采样字段；最大 Token 数还有独立策略。过滤思维链不是关闭模型推理，也不能退回已消耗的 Token。前端小助手的 Ollama 自动释放与工作流节点上的自动卸载独立；连续运行时可关闭以减少重复加载。'],
    ['API 与规则', '添加、分类和保存规则', '设置 › ✨提示词小助手 › 配置 › 规则 › 规则管理器', '选择优化、中文反推、英文反推或视频反推，填写名称和规则正文。分类可留空；显示位置决定规则出现在前端小助手、节点还是两者。编辑框的保存先更新列表，再保存外层管理器才写入配置。节点打开自定义规则时改用节点自己的正文。'],
    ['排错', '看不到节点、模型或新选项', '工作流 › 添加节点 › ✨Prompt Assistant；设置 › 配置', '先检查对应的 LLM/VLM 列表、规则显示位置和模型允许的思考档。升级插件后重启 ComfyUI 并强制刷新浏览器。不要同时安装具有同一节点类型的官方版和改版。'],
    ['排错', '节点参数的悬停说明出现太慢', 'ComfyUI 设置 › 搜索「工具提示延迟」（Tooltip Delay）', '这个值是等待的毫秒数，不是说明的显示时长。默认 1500 毫秒；想让说明更快出现，可以试试 300 毫秒。它影响所有节点，不只影响提示词小助手。'],
    ['排错', '输出截断、超时与缓存', '设置 › ✨提示词小助手 › 配置 › 全局最大Token数 / 输出与截断', '输出截断可检查模型上限及思考预算；精简模式不会发送上限。超时与截断不同：后者收到了不完整的内容，前者没有及时收到响应。需要重新运行节点时改变 seed；它影响工作流缓存，不保证模型复现同一答案。'],
];

const normalize = text => String(text).normalize('NFKC').toLowerCase();
function score(entry, query) {
    const fields = [entry.title, entry.path, entry.body, entry.alias].map(x => normalize(x || ''));
    let sum = 0;
    for (const word of normalize(query).trim().split(/\s+/).filter(Boolean)) {
        if (fields[0].includes(word)) { sum += 6; continue; }
        if (fields.some(s => s.includes(word))) { sum += 3; continue; }
        // Bounded gaps keep short abbreviations useful without matching arbitrary paragraphs.
        const letters = Array.from(word);
        if (letters.length < 2 || letters.length > 32) return -1;
        const near = s => {
            for (let i = s.indexOf(letters[0]); i !== -1; i = s.indexOf(letters[0], i + 1)) {
                let pos = i, j = 1;
                for (; j < letters.length; j++) {
                    const next = s.slice(pos + 1, pos + 5).indexOf(letters[j]);
                    if (next < 0) break;
                    pos += next + 1;
                }
                if (j === letters.length) return true;
            }
            return false;
        };
        if (!fields.some(near)) return -1;
        sum++;
    }
    return sum;
}

function addNodeDocs(entries, definitions) {
    for (const [id, node] of Object.entries(definitions)) {
        const path = '工作流 › 添加节点 › ✨Prompt Assistant › ' + node.display_name;
        entries.push({ group: '节点参数', title: node.display_name, path, body: node.description, alias: id });
        for (const side of ['inputs', 'outputs']) {
            Object.entries(node[side] || {}).forEach(([key, param]) => entries.push({
                group: '节点参数', title: `${node.display_name} · ${param.name || key}`,
                path: `${path} › ${side === 'inputs' ? '输入' : '输出'} › ${param.name || key}`,
                body: param.tooltip || node.description, alias: `${id} ${key} ${Object.keys(param.options || {}).join(' ')}`,
            }));
        }
    }
}

let active = null;
export function openUsageGuide(settings, opener) {
    if (active?.frame.isConnected) { active.raise(); return; }
    const life = new AbortController();
    const { signal } = life;
    const frame = document.createElement('iframe');
    frame.className = 'pa-usage-guide';
    frame.title = tUI('使用说明');
    frame.setAttribute('data-dismissable-layer', '');
    document.body.appendChild(frame);
    const doc = frame.contentDocument;
    doc.documentElement.lang = getCurrentUiLanguage();
    const css = doc.createElement('link');
    css.rel = 'stylesheet'; css.href = new URL('../css/usageGuide.css', import.meta.url).href;
    doc.head.append(css);
    const colors = getComputedStyle(frame);
    for (const key of ['--pa-dialog-background', '--pa-dialog-color', '--pa-dialog-border-color', '--p-primary-400']) {
        const value = colors.getPropertyValue(key).trim();
        if (value) doc.documentElement.style.setProperty(key, value);
    }
    function el(tag, text, parent) {
        const n = doc.createElement(tag);
        if (text != null) n.textContent = text;
        parent?.append(n); return n;
    }
    const body = doc.body;
    body.setAttribute('role','dialog'); body.setAttribute('aria-label',frame.title);
    const header = el('header', null, body);
    el('strong', frame.title, header); const closeBtn = el('button', '×', header);
    closeBtn.setAttribute('aria-label', tUI('关闭')); closeBtn.title = tUI('关闭');
    const search = el('input', null, body); search.type = 'search';
    search.placeholder = '搜索功能、参数或路径，例如：思考、seed、视频 抽帧'; search.setAttribute('aria-label','搜索使用说明');
    const nav = el('nav', null, body); nav.setAttribute('aria-label','说明分类');
    const status = el('small', null, body); status.setAttribute('role','status');
    const main = el('main', null, body); main.tabIndex = 0;
    const footer = el('footer','拖动标题移动 · 拖动右下角缩放 · Esc 关闭', body);
    const grip = el('span', '◢', footer); grip.title = '调整说明窗口大小';
    const entries = topics.map(([group,title,path,body]) => ({group,title,path,body}));
    for (const s of settings.filter(s => s.type !== 'hidden')) {
        const choices = Array.isArray(s.options) ? s.options.map(o => o.text || o).join(' / ') : '';
        entries.push({ group:'设置', title:s.name, path:['设置', ...s.category].join(' › '), alias:s.id,
            body:[s.tooltip, choices && '可选：' + choices].filter(Boolean).join('\n') });
    }
    let group = '全部', nodeStatus = '正在读取节点说明…';
    function render() {
        main.replaceChildren(); main.scrollTop = 0;
        const matches = entries.filter(e => group === '全部' || e.group === group)
            .map(e => [score(e,search.value),e]).filter(([s]) => s >= 0).sort((a,b) => b[0] - a[0]);
        status.textContent = `${matches.length} 条说明${nodeStatus ? ' · ' + nodeStatus : ''}`;
        if (!matches.length) el('p', '没有找到匹配项。试试更短的词，或切到「全部」。', main);
        const fragment = doc.createDocumentFragment();
        for (const [,entry] of matches) {
            const card = el('article',null,fragment);
            el('h3', entry.title, card); el('small',entry.path,card); el('p',entry.body,card);
        }
        main.append(fragment);
        for (const button of nav.children) button.setAttribute('aria-pressed', String(button.textContent === group));
    }
    for (const category of ['全部','入门','设置','API 与规则','节点参数','排错']) {
        el('button',category,nav).onclick = () => {group=category;render();};
    }
    search.oninput = render; render();
    fetch(APIService.getApiUrl('/guide/nodes/' + encodeURIComponent(getCurrentUiLanguage())), { signal })
        .then(r => {if (!r.ok) throw Error(); return r.json();})
        .then(data => {if (!signal.aborted) {addNodeDocs(entries,data); nodeStatus='';render();}})
        .catch(() => {if (!signal.aborted) {nodeStatus='节点说明未加载，请重启 ComfyUI 后重新打开';render();}});

    const margin = 6;
    const clamp = (n,min,max) => Math.max(min,Math.min(n,max));
    function place(x,y,w,h) {
        const mw=Math.max(1,innerWidth-2*margin), mh=Math.max(1,innerHeight-2*margin);
        w=clamp(w,Math.min(300,mw),mw); h=clamp(h,Math.min(220,mh),mh);
        x=clamp(x,margin,innerWidth-w-margin); y=clamp(y,margin,innerHeight-h-margin);
        Object.assign(frame.style,{left:`${x}px`,top:`${y}px`,width:`${w}px`,height:`${h}px`});
    }
    place(innerWidth*.43,innerHeight*.12,Math.min(650,innerWidth*.78),Math.min(660,innerHeight*.8));
    function attachDrag(handle,resize) {
        let start;
        handle.onpointerdown = e => {
            if (e.button!==0 || e.target===closeBtn) return;
            e.preventDefault(); const r=frame.getBoundingClientRect();
            start={id:e.pointerId,x:e.screenX,y:e.screenY,r};handle.setPointerCapture(e.pointerId);
        };
        handle.onpointermove = e => {
            if (!start || e.pointerId!==start.id) return;
            const {r}=start, dx=e.screenX-start.x, dy=e.screenY-start.y;
            if (resize) place(r.x,r.y,r.width+dx,r.height+dy);
            else place(r.x+dx,r.y+dy,r.width,r.height);
            schedule();
        };
        handle.onlostpointercapture = () => {start=null;};
    }
    attachDrag(header,false); attachDrag(grip,true);
    window.addEventListener('resize',()=>{const r=frame.getBoundingClientRect();place(r.x,r.y,r.width,r.height);},{signal});

    // Do not change the host's z-index/inert flags or disable its modal mask. When a
    // host dialog is active, only its panel footprint occludes the modeless guide.
    const panels = '[data-reka-dialog-content], [data-testid="settings-dialog"], .p-dialog, .pa-settings-root, dialog[open]';
    let peer = null, raf = 0;
    function syncOcclusion() {
        raf=0;
        if (!peer?.isConnected || peer.closest('.modal-hide')) {frame.style.clipPath='';return;}
        const a=frame.getBoundingClientRect(), b=peer.getBoundingClientRect();
        const x=clamp(b.left-a.left,0,a.width), y=clamp(b.top-a.top,0,a.height);
        const r=clamp(b.right-a.left,0,a.width), d=clamp(b.bottom-a.top,0,a.height);
        frame.style.clipPath = r<=x || d<=y ? '' : `polygon(evenodd,0 0,100% 0,100% 100%,0 100%,0 0,${x}px ${y}px,${x}px ${d}px,${r}px ${d}px,${r}px ${y}px,${x}px ${y}px)`;
        // A scale/translate transition moves the hit target without changing the layout
        // size or emitting more mutations. Track the painted rectangle until it settles.
        if (peer.getAnimations().some(a=>a.playState==='running')) schedule();
    }
    const schedule=()=>{if (!raf) raf=requestAnimationFrame(syncOcclusion);};
    const ro=new ResizeObserver(schedule);ro.observe(frame);
    const mo=new MutationObserver(schedule);
    function findTopPanel() {
        return [...document.querySelectorAll('.pa-settings-root')].filter(panel => {
            if (panel.inert || panel.closest('.modal-hide')) return false;
            const rect = panel.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0;
        }).at(-1) || null;
    }
    const opened=new MutationObserver(records=>{
        for (const rec of records) for (const n of rec.addedNodes) {
            if (n instanceof Element && n.matches(panels) && !n.inert) setPeer(n);
        }
        if (peer && !peer.isConnected) setPeer(findTopPanel());
    });
    function setPeer(n) {
        if(peer) ro.unobserve(peer);
        mo.disconnect();cancelAnimationFrame(raf);raf=0;peer=n;
        if(peer){ro.observe(peer);mo.observe(peer,{attributes:true,attributeFilter:['class','style']});}
        syncOcclusion();
    }
    opened.observe(document.body,{childList:true,subtree:true});
    function raise() { setPeer(null); search.focus({preventScroll:true}); }
    // A click on the visible part raises the guide without stealing focus from
    // the clicked control. Covered pixels stay owned by the host panel.
    doc.addEventListener('pointerdown',()=>{if(peer)setPeer(null);},{capture:true,signal});
    for (const event of ['transitionrun','transitionend','animationstart','animationend']) {
        document.addEventListener(event,e=>{if (peer && (e.target===peer || peer.contains(e.target))) schedule();},{capture:true,signal});
    }
    function behind(e) {const p=e.target.closest?.(panels);if(p&&!p.inert)setPeer(p);}
    document.addEventListener('pointerdown',behind,{capture:true,signal});
    document.addEventListener('focusin',behind,{capture:true,signal});
    // Keep Reka's document-level focus trap from treating the iframe as the canvas.
    const focusGuard=e=>{if ((e.type==='focusout'?e.relatedTarget:e.target)===frame)e.stopPropagation();};
    for(const t of ['focusout','focusin']) document.body.addEventListener(t,focusGuard,{signal});
    function close() {
        const restore=document.activeElement===frame;
        life.abort();ro.disconnect();mo.disconnect();opened.disconnect();cancelAnimationFrame(raf);frame.remove();active=null;
        if(restore&&opener?.isConnected) opener.focus({preventScroll:true});
    }
    closeBtn.onclick=close;
    doc.addEventListener('keydown',e=>{if(e.key==='Escape'&&!e.isComposing){e.preventDefault();close();}},{signal});
    active={frame,raise};raise();
}
