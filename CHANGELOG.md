# 更新日志（本改版）

本仓库 `liangci-ai/ComfyUI-Prompt-Assistant-Custom` 是 [yawiii/ComfyUI-Prompt-Assistant](https://github.com/yawiii/ComfyUI-Prompt-Assistant) 的社区改版（GPL-3.0，见 [NOTICE.md](./NOTICE.md)）。
以下记录只描述**本仓库相对上游基线**的差异；上游自身的历史更新见 [README.md](./README.md) 的「📣更新 → 上游历史更新记录」。

* 上游基线：`2.0.6`（commit `9e1c6f2`）
* 本仓库首个发布版本：`2.1.0`（2026-11-04）

---

## [2.4.1](https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom/releases/tag/v2.4.1) — 2027-01-02

在本改版 2.4.0 上选择性吸收 [上游 2.0.7](https://github.com/yawiii/ComfyUI-Prompt-Assistant/releases/tag/2.0.7) 的改进，保留定制的模型协议、输出上限、思考参数和原生 16 个动态图片端口。

* **画布**：图像助手共享画布监听、动画帧和低频检查。在 LiteGraph 下每帧共享画布边界，跳过屏外节点的坐标转换，位置和缩放未变时不重复写样式。
* **历史**：节点卸载、工作流切换和关闭助手只释放界面资源；历史与标签缓存仍可手动清除，沿用原有容量限制。刷新后内容与最近一次记录相同时也能恢复撤销位置。
* **标签**：按完整分类路径处理同名项。CSV 读取不使用浏览器缓存；保存前核对读取时的文件版本，写入同目录临时文件再原子替换。文件损坏、被删除或版本冲突时不覆盖。进程内的保存会串行校验，不提供跨进程文件锁。
* **界面与版本**：隔离主题变量，跟随当前对话框层级显示弹窗，清理意外遗留的模型多选遮罩。通过本地只读接口显示版本，启动不再生成版本脚本，离线也能显示已安装版本。
* **ComfyUI 兼容性**：使用宿主的 `api.apiURL()` 生成插件接口地址，避免新版 ComfyUI 对无 `/api` 前缀的请求发出弃用警告。视频抽帧仍由 `api.fetchApi()` 添加前缀。
* **网络提示**：区分连接被拒、连接/读取/发送超时、证书和响应异常等情况，减少错误信息中地址及密钥的暴露。Ollama 仅返回思考内容时单独提示。
* **旧工作流**：在前端载入时识别原版 2.0.6/2.0.7 图像反推节点的旧图片口和控件布局，映射到原生动态输入。混合或未知布局不强制转换，不批量改写磁盘上的工作流。此转换不作用于绕过前端直接提交的 API 请求。

升级后重启 ComfyUI，并强制刷新所有已打开的页面。旧页面缺少 CSV 版本，服务器会拒绝保存；遇到冲突请先复制尚未保存的输入，刷新后再编辑。

## [2.4.0](https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom/releases/tag/v2.4.0) — 2027-01-02

* **输出上限**：模型参数面板提供 12 个常用预设和 6 个「更多档位」，也可手填正整数。「跟随服务商默认」保留手动值，但不发送上限，忽略全局覆盖和「总是发送」；「自定义输出上限」优先使用全局正数，设为 `0` 则按模型配置。Anthropic Messages 必填 `max_tokens`。发送上限时，OpenAI 官方 Chat 使用 `max_completion_tokens`，Responses 使用 `max_output_tokens`。兼容性降级重试保留已发送的上限。
* **可选 OpenAI Responses**：手动选择 `/v1/responses`，支持文本、单图、多图和视频抽帧，发送 `store: false`。服务商页的 Responses 流式选项控制 SSE 流式或 JSON 非流式；图像反推节点改按请求模式。不会自动切换协议，不提供连续对话或工具代理。
* **思考参数**：保留已有档位勾选和设置。按协议提供「不发送思考参数」、OpenRouter、Claude 自适应或预算、Gemini 等级或预算、Qwen 预算、GLM、Responses 等风格。自定义 JSON 以中文档位名（如 `高`）或 `max`、`ultra` 为键，仅接受当前协议允许的思考字段。
* **预览**：点击思考参数风格旁的 **!** 查看每档首选字段、档位合并、思考预算冲突和未知渠道提示。预览不调用模型，不保证服务商接受这些参数。兼容性重试成功后会提示本次移除的字段。[配置示例](README.md#responses-guide)

## [2.3.0] — 2026-12-29

* **使用说明**：在「设置 → ✨提示词小助手 → 使用说明」点击带边框的「打开使用说明」，可搜索节点参数、设置路径和排错提示。说明窗口支持移动、缩放，并可与 API 管理器分别关闭。
* **节点提示**：补充输入、输出及设置项说明。在 ComfyUI 设置中搜索「工具提示延迟」可调整所有节点的悬停等待时间；插件不改写此全局值。
* **图像反推**：可按节点、视觉模型或全局设置选择请求模式（节点优先）；支持分阶段计时。OpenAI 兼容服务可用非流式请求；精简模式不发送思考、采样和 Token 上限。

### 2026-12-28：模型参数与运行稳定性

* 文本和视觉模型在「超高」后新增 `max`、`ultra`，四类带思考控件的节点同步生效。按渠道、模型和文本/视觉用途分别读写；保留旧工作流和已有档位白名单。
* 模型参数面板新增 **!** 说明，逐档显示标准请求拟发送的字段。预览与请求共用风格映射，区分原生和兼容协议、开关与预算，并明确精简模式的例外。12 种语言同步更新。
* 修复快速切换模型时旧响应覆盖新状态、部分流式响应丢失末段、取消或删除节点后仍使用旧结果，以及多控件、标签、帮助翻译和嵌套弹窗的状态清理问题。
* 修复部分规则、服务名解析、缓存失效和视频选帧的边界情况；常规选择器不再返回完整密钥。管理器仍可编辑密钥，本改动不替代 ComfyUI 的访问控制。
* 进一步修复 API 管理器关闭后重开时的旧请求串写、帮助翻译取消后的半截预览、嵌套菜单延迟隐藏，以及 Gemini 3.1 Flash Image / Flash Lite Image 的低中档位映射。

### 2026-12-02

### ✨ 新增 / 变更

* **模型参数气泡：最大Token数档位扩到 262144** —— `1024 / 2048 / … / 32768` 之后新增 `65536 / 131072 / 262144`；输入框不再限制上下限（任意正整数都保留），并新增 **「恢复默认」** 按钮（恢复为该模型当前已保存的 `max_tokens`）
* **档位支持「点选 / 取消」** —— 点一下填入该值；再点一次取消选中并回到你上次手动输入的数值；手动输入的数字刚好等于某档位时，该档位自动点亮
* **设置项更名** —— `反推任务最大Token数` → **`全局最大Token数覆盖（含反推）`**；行为不变（`>0` 时对所有请求生效，`0` = 跟随各模型配置），更名只为消除「名字只说反推、实际影响全部请求」的误解
* **初始默认值调整**（只影响全新安装 / 新建服务）：`过滤思维链输出` = 开；`启用高级参数` = 关；`总是发送最大Token数` = 开（前端与后端默认值同步修改）

## [2.2.1] — 2026-12-03

### 变更

* **移除 API 管理器里的「关闭思维链」开关**。思考是否开启、强度多大，统一由节点上的「思考档位」决定；模型级「思考标签」仍决定节点下拉框里能选哪些档位。
* **节点「默认」档改为「默认（不干预）」**：完全不发送思考参数，由供应商/模型自身的默认行为决定；旧工作流里保存的「默认（跟随服务设置）」自动按新语义处理。
* **节点「关闭」档对齐旧开关**：发抑制参数（`thinking.type=disabled`、`enable_thinking=false`、`think=false`、`thinkingConfig.thinkingBudget=0`、`reasoning_effort=minimal`），并在需要时附加「不要思考」的提示指令；Gemini 原生协议下 Flash / Flash-Lite 发 `thinkingBudget: 0`，Pro 系因官方不支持关闭而只做提示词约束。
* **悬停说明（小感叹号）修复**：补齐 `--p-surface-400…900` 变量兜底，`.pa-tooltip` 改为实心底色 + 描边 + 阴影 + 限宽自动换行，不再与页面内容重叠。

### 说明

* 「过滤思维链输出」开关保留，行为不变（只控制思考内容是否展示）。
* 服务配置里旧的 `disable_thinking` 字段不再被节点读取，留在配置文件里不影响运行。

## [2.2.0] — 2026-12-03

### ✨ 新增 / 变更

* **思考档位改为「全手动 + 6 档」，不再自动识别模型能力**
  * 档位扩充为：`默认（跟随服务设置）` / `关闭` / `低` / `中` / `高` / `超高`
  * **节点下拉框不再按模型名裁剪**：2.1.1 靠模型名推断能力，导致例如 `DeepSeek-V4.1-Flash` 只出现「默认 / 关闭 / 中」，而该模型实际支持 `high` / `xhigh`
  * 某个模型能用哪几档，改为完全由用户在 **API 管理器 → 右键模型 → 修改模型参数设置 → 思考档位** 里勾选：
    * 勾选过的模型 → 节点下拉框只显示这些档位（「默认」始终保留）
    * 一个都不勾 → 6 档全部可选
  * 新增 **思考参数风格** 单选（与档位同面板），用于「模型名照抄、参数自定」的第三方网关：
    * `自动（按模型名推断）` / `reasoning_effort` / `thinking 预算（Claude）` / `Gemini thinkingConfig（仅原生）` / `thinking.type 开关（GLM·DeepSeek 原生）` / `enable_thinking（Qwen·通义）` / `think（Ollama）`
  * `自动` 的默认映射调整：DeepSeek / GLM / Qwen 改走 `reasoning_effort`（第三方 OpenAI 兼容网关兼容性最好，且能表达 `high` / `xhigh`）；Claude 走思考预算；原生 Gemini 走 `thinkingConfig`；Ollama 走 `think`
  * 风格与档位都保存在模型配置里（`thinking_style` / `thinking_levels`），后端 10 秒短缓存；保存后自动清缓存并刷新画布上已打开的相关节点
  * 猜错不会失败：服务层收到 400 仍会自动剔除思考参数后重试（原有降级链不变）
* **API 管理器弹窗可缩放 / 调整大小**
  * 弹窗八个方向可拖拽缩放，右下角有缩放角标；尺寸按 `dialogClassName` 记在 `localStorage`，下次打开沿用
* **修好「打开 API 管理器就把 ComfyUI 设置面板关掉」**
  * 新版 ComfyUI 的 `onRekaPointerDownOutside` 只认 `data-dismissable-layer` / `data-reka-popper-content-wrapper` / `data-toast-kind` / `data-toast-dock`
  * 插件的弹窗、遮罩、下拉面板、右键菜单、确认气泡、多选列表全部补上 `data-dismissable-layer`，点插件界面不再误关底层设置弹窗

### 🛠 修复

* 节点 `思考档位` tooltip 改写为「由你在 API 管理器里勾选」，不再声称「自动只显示模型支持的档位」
* `server.py` 的 `/thinking_levels` 接口不再做能力裁剪：默认返回 6 档全集，`raw=1` 用于编辑面板

---

## [2.1.1] — 2026-12-02

### ✨ 新增

* **节点「思考档位」（4 个节点）**：`PromptExpand` / `PromptTranslate` / `ImageCaptionNode` / `VideoCaptionNode` 在服务（模型）下拉框下方新增 `思考档位`
  * 档位：`默认（跟随服务设置）`／`关闭`／`中`／`高`／`极高`
  * 前端会按当前所选模型向后端查询能力，并**就地裁剪下拉框可选项**；当前选中档位在新模型上不可用时自动回落到「默认」并写日志
  * 各服务商参数映射：
    * OpenAI 推理模型（`gpt-5*` / `o3` / `o4` 等）→ `reasoning_effort: minimal/medium/high`（无「极高」）
    * Anthropic（Claude）→ `thinking.budget_tokens`: 中 4096 / 高 8192 / 极高 16384
    * Gemini 原生协议 → `thinkingConfig.thinkingBudget`: 关闭 0 / 中 4096 / 高 12288 / 极高 24576（Pro 系列与认不出的模型不给「关闭」档，避免 `budget=0` 被拒）
    * Qwen → `enable_thinking` 开/关；GLM / DeepSeek → `thinking.type` 开/关
    * Ollama → `think: false/true`
    * 认不出的模型 → 只保留「默认」，绝不猜参数
  * 兼容性：`默认（跟随服务设置）` 完全等价于旧行为（仍由服务级「关闭思维链」开关控制）
  * `fingerprint_inputs` 已纳入该参数 ⇒ 切换档位会触发重新执行
* **Google Gemini 原生协议**（第三个「接口协议」选项）
  * `services/gemini_protocol.py`：`POST {base_url}/models/{model}:streamGenerateContent?alt=sse`，认证用 `x-goog-api-key`（同时带 `Authorization: Bearer` 兼容中转）
  * 消息转换：system → `systemInstruction`，assistant → `model`，相邻同角色合并；data URL 图片 → `inlineData`，远程图片 URL → `fileData`
  * 请求体：`contents/parts`、`generationConfig`（`maxOutputTokens`、可选 `temperature/topP`）、`thinkingConfig`
  * 错误分级降级：L1 去采样参数 → L2 去 `thinkingConfig` → L3 只保留 `maxOutputTokens`
  * 流式解析：`thought: true` 的 part 归为思考过程（前端显示为思考），普通 part 归为正文；`finishReason` 异常与 `promptFeedback.blockReason` 转为明确错误
  * 用 `GET /v1beta/models` 拉取模型列表；`config_manager` 接受 `type = "gemini"`；API 管理器新增协议选项与通用服务分组

### 🎨 界面

* 修复设置面板开关「看不出开/关」：补齐 PrimeVue 运行时缺失的 `--p-primary-*` / `--p-surface-*` / 列表选中色 / 语义色等 100+ 变量兜底；`.switch-slider` 关闭态改为明确的灰色 + 边框 + 内阴影，开启态用主题色 + 外发光
* 修复模型列表「只有名字没有分界」：`.model-tag` 增加边框、圆角、选中描边；`.model-tag.default` 用主题色底 + 白字
* 下拉选项之间加分隔线（`:last-child` 除外）、选中项加粗；设置行加 hover 底色/圆角；服务卡片、标签页、模型区、对话框头部与底部统一阴影/圆角/分隔线

### 🔧 其它

* `services/vlm.py` / `services/llm.py` 新增 `thinking_level` 透传参数，10 处思维链参数构造统一走 `resolve_thinking_params`
* `server.py` 新增 `GET /api/thinking_levels?value=服务名/模型名` 能力查询接口
* 12 语言 `locales/*/nodeDefs.json` 为 4 个节点新增 `thinking_level`（含档位显示名映射）

---

## [2.1.0] — 2026-11-04

### ✨ 新增

* **图像反推：图片压缩开关**（三个控件位于节点「视觉服务」上方）
  * `压缩模式`：自动（按图片数量阶梯压缩，1 张默认最长边 1024 / JPEG 75，张数越多越小）／关闭（原图直发）／自定义
  * `压缩最大边长`（256–8192，步长 64）：仅「自定义」生效，等比缩放、只缩不放
  * `压缩质量`（40–100，步长 5）：仅「自定义」生效
  * 新增输出端口 **`实际发送尺寸`**：输出本次真正发给 AI 的尺寸与体积（如 `1536x2304→683x1024（缩放 0.445x） 4KB`），方便把 AI 返回的坐标换算回原图；关闭压缩时显示「未压缩」
  * 「关闭」时不再缩放、也不再被服务层二次 JPEG 压缩（仍以节点原本的 q95 JPEG 发送）
  * 「关闭」仍保留安全兜底：单张长边 > 4096px，或所有图片 base64 总量 > 24MB 时，自动改按「自动」压缩一次并打印告警，避免服务商拒收
* **max_tokens 全局控制**
  * 设置 → 提示词小助手 → `反推任务最大Token数`：`0` = 使用「API 管理器」里该模型自己的「最大Token数」；填正数则强制使用该值
  * 设置 → `总是发送最大Token数`：即使没开「启用高级参数」，普通请求也带上 `max_tokens`（部分服务商默认值很小，长文本会被提前截断）
  * 视觉任务不再把 `max_tokens` 硬压到 1500（旧行为导致长描述被截断），两边都没配置时兜底默认值为 8192
* **图像反推：动态多图输入端口** `image_0` ~ `image_15`：连上一个后在下方自动新增空端口

### 🐛 修复

* **设置界面：选择框重复且重叠**
  新版 ComfyUI 前端不再提供 PrimeVue 的 `.p-hidden-accessible` 隐藏样式，插件为兼容旧版而生成的「隐藏原生 `<select>`」因此完全可见，与自绘下拉框同时显示；同时新版前端把 `type: () => ...` 的自定义设置项渲染进普通 `<div>`，而插件仍返回 `<tr>/<td>`，脱离表格上下文后布局异常。
  已改为纯 `div` 结构、改用插件自有隐藏类（全局生效），并加并发令牌防止异步刷新时重复插入下拉框。
* **设置界面：API 管理器弹窗背景透明**
  弹窗样式依赖 PrimeVue 运行时注入的 `--p-dialog-*` 变量；未挂载 PrimeVue Dialog 时这些变量为空，导致 `background-color` 失效。
  已在 `:root` 用 ComfyUI 主题变量兜底并映射到 `--p-dialog-*`。
* **设置界面：ComfyUI 设置弹窗开着时，插件弹窗点不动（含左上角 ✕）**
  ComfyUI 的设置弹窗（reka-ui `DialogContent`，modal）会把 `document.body` 的 `pointer-events` 置为 `none`，而插件弹窗是 `body` 的直接子节点，继承后整层无法命中。
  已给弹窗与遮罩显式 `pointer-events: auto`；并给弹窗/下拉面板/右键菜单补 `role`，避免点击插件弹窗时被判定为「弹窗外部点击」而把底层 ComfyUI 设置弹窗一并关掉。
* **`locales` 节点定义过期**
  `KontextPresetNode` 仍是旧的 VLM 结构（输入键 `image` / `kontext_preset`，输出说明写成「创意转换指令」），实际节点只有 `kontext` 输入、输出 `system_prompt`；9 个语言的图像反推节点还是旧的 `image` 单端口骨架（缺 `images` / `multi_image_mode` / `image_0..15`），导致名称与悬停说明完全不生效。12 个语言已全部同步修正。
* **静态资源路径写死**
  `rulesConfigManager.js` 把 Sortable 库路径写死为 `/custom_nodes/comfyui_prompt_assistant/js/lib/Sortable.min.js`，插件目录改名（本仓库为 `ComfyUI-Prompt-Assistant-Custom`）或在 Linux 上会 404，导致规则列表拖拽排序失效。已改为按模块自身 URL 解析。
* **文案问题**
  API 管理器「tonken」错字、自动卸载说明语句不通；设置分类名与设置项名多余的前导空格。

### 💬 悬停说明（tooltip）全面重写

* 5 个节点（翻译 / 提示词优化 / 图像反推 / 视频反推 / Kontext 预设）的**输入与输出端口**说明全部改写为中文精确描述，写明实际阈值、默认值、生效条件与常见坑；补齐原先缺失的 `target_language`、`seed`、`kontext` 等。
* `seed` 的说法纠正为「输出是确定的，固定种子结果相同；改成随机或递增才会强制重跑」，避免「控制随机性」的误导。
* **12 个语言的 `locales/*/nodeDefs.json` 同步**（这才是 ComfyUI 里实际显示的节点名称与悬停文本来源，Python schema 里的 tooltip 只是兜底），并给「压缩模式」三个选项补充本地化显示名。
* **12 个语言的 `locales/*/ui.json` 由 369 键补到 407 键**，覆盖设置分类、API 管理器、标签管理、抽帧工具、剪贴板提示等界面文案。
* 前端按钮/图标的 `title` 与 `aria-label` 补全（弹窗关闭、数字增减、展开更多、静音/取消静音等）。

### 🔧 其它

* 「关于」面板：版本徽标改为指向本仓库的 releases，新增本仓库徽标，明确区分「本改版仓库」与「原作者仓库」；版本检查改为对比本仓库 `pyproject.toml`。
* 版本号 `2.0.6` → `2.1.0`（`pyproject.toml`）；`[project.urls]` 指向本仓库，并新增 `Upstream`。
* 新增 [NOTICE.md](./NOTICE.md)：按 GPLv3 §5(a) 声明本仓库为修改版及修改日期，保留原作者署名与许可证。
* 新增 `.gitignore` 规则，避免本地备份（`_locales_backup/`、`*.bak*`）与个人配置被误提交。
