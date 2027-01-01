> # ⚠️ 社区改版仓库（Fork）· 非官方
>
> | | |
> |---|---|
> | **原作者** | [yawiii](https://github.com/yawiii) · [yawiii/ComfyUI-Prompt-Assistant](https://github.com/yawiii/ComfyUI-Prompt-Assistant) |
> | **本仓库** | [liangci-ai/ComfyUI-Prompt-Assistant-Custom](https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom) |
> | **基于上游** | `2.0.6`（commit `9e1c6f2`） |
> | **本仓库版本** | [V2.4.1 正式版](https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom/releases/tag/v2.4.1) |
> | **改了哪些** | [CHANGELOG.md](CHANGELOG.md)（画布优化、标签保存保护、历史记录、模型协议与参数等） |
> | **许可证** | [GPL-3.0](LICENSE) · 与上游一致，未添加任何额外限制 |
> | **问题反馈** | 本改版的问题请提到 [本仓库 Issues](https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom/issues)，**请不要打扰原作者** |
>
> 这是个人自用的改版，不是官方仓库、也未经原作者背书。下方的视频教程、交流群等链接属于**原作者**的资源，本改版作者不维护这些资源，也不代表原作者的立场。

## 📦 安装（本改版）

**手动安装**：[下载 V2.4.1 安装包](https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom/releases/download/v2.4.1/ComfyUI-Prompt-Assistant-Custom-v2.4.1.zip)，将压缩包内的 `ComfyUI-Prompt-Assistant-Custom` 文件夹解压到 `ComfyUI/custom_nodes/`，不要再嵌套一层。使用 ComfyUI 的 Python 环境安装插件目录内 `requirements.txt` 所列依赖，然后重启 ComfyUI 并强制刷新所有已打开的 ComfyUI 标签页。

**Git 安装**（方便后续拉取更新）：

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom.git
```

也可以在 ComfyUI-Manager 里用「通过 Git URL 安装」填上面的地址。装好后重启 ComfyUI；以后更新：

```bash
cd ComfyUI/custom_nodes/ComfyUI-Prompt-Assistant-Custom
git pull
```

> ⚠️ 本改版的节点标识（节点类型名）与上游**完全一致**，可以和上游版本互相替换使用；但**不要同时装两份**，否则会出现节点重名冲突。
> 卸载前请先备份个人配置。正常安装使用 `ComfyUI/user/default/prompt-assistant/`；若启动日志提示「回退到插件配置目录」，请先备份插件目录内的 `config/`、`rules/` 和 `tags/`，以免随插件一同删除。


<div align="center">

<h1 align="center">ComfyUI Prompt Assistant ✨ 提示词小助手 V2.4.1 <sub>（社区改版）</sub></h1>


<a href="https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom"><img alt="改版仓库 stars" src="https://img.shields.io/github/stars/liangci-ai/ComfyUI-Prompt-Assistant-Custom?label=%E6%94%B9%E7%89%88stars&labelColor=%23FFFFFF&color=blue"></a>
<a href="https://github.com/yawiii/ComfyUI-Prompt-Assistant"><img alt="原作者仓库" src="https://img.shields.io/badge/%E5%8E%9F%E4%BD%9C%E8%80%85-yawiii-lightgrey?style=flat&logo=github&labelColor=%23FFFFFF"></a>
<a href="https://space.bilibili.com/520680644"><img alt="bilibili" src="https://img.shields.io/badge/%E8%AF%A6%E7%BB%86%E8%A7%86%E9%A2%91%E6%95%99%E7%A8%8B-blue?style=flat&logo=bilibili&logoColor=2300A5DC&labelColor=%23FFFFFF&color=%2307A3D7"></a>
<a href="https://data.xflow.cc/wechat.png"><img alt="weChat" src="https://img.shields.io/badge/%E5%8E%9F%E4%BD%9C%E8%80%85%E4%BA%A4%E6%B5%81%E7%BE%A4-blue?logo=wechat&logoColor=green&labelColor=%23FFFFFF&color=%2307A3D7"></a>
<a href="https://github.com/liangci-ai/ComfyUI-Prompt-Assistant-Custom/issues"><img alt="bug" src="https://img.shields.io/badge/Bug-%E6%9C%AC%E6%94%B9%E7%89%88%E5%8F%8D%E9%A6%88-orange"></a>

</div>

<div align="center">

[简体中文](README.md) | [English](README.en.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [Русский](README.ru.md) | [繁體中文](README.zh-TW.md)

</div>

<h4 align="center">🎉🎉全新版本的提示词小助手上线啦！功能更强，响应速度更快！适配ComfyUI node2.0！🎉🎉</h4>

> 本改版从上游 `2.0.6` 开始独立维护，选择性吸收了 [上游 2.0.7](https://github.com/yawiii/ComfyUI-Prompt-Assistant/releases/tag/2.0.7) 的优化。下面先列**本改版**的更新，之后才是上游的历史记录。

> 支持调用云端大模型API、本地Ollama大模型。实现提示词、Markdown节点、节点文档翻译；提示词优化、图像反推和视频反推；常用标签收藏、历史记录等功能。是一个全能all in one的提示词插件！


## **📣更新**

### 本改版（社区改版）更新日志

**2.4.1（2027-01-02）**：图像助手合并画布更新，跳过屏外定位。删除节点、切换工作流或关闭助手不再主动删除历史记录。标签按完整分类路径编辑；保存时若检测到 CSV 已被修改，会拒绝覆盖。请先复制本次输入，刷新后在最新内容上重新修改。升级后请重启 ComfyUI，并强制刷新所有已打开的 ComfyUI 标签页。[完整更新日志](CHANGELOG.md)

**2.4.0（2027-01-02）**：可按服务商选择 [OpenAI Responses](#responses-guide)，按模型设置[输出上限](#output-guide)和[思考参数风格](#thinking-guide)。保留原有设置和档位勾选，不自动切换协议。升级后重启 ComfyUI 并强制刷新浏览器。

**2.3.0（2026-12-29）**：在「设置 → ✨提示词小助手 → 使用说明」点击「打开使用说明」，可搜索节点参数和配置路径。图像反推支持按节点、模型或全局选择请求模式。模型参数面板新增 `max`、`ultra` 档位；点击「思考参数风格」旁的 **!** 可预览各档位拟发送的参数，不调用模型。[思考档位说明](#thinking-guide) · [完整更新日志](CHANGELOG.md)

<details>
<summary><strong>[2026-12-03] 🔥V2.2.1（本改版）</strong></summary>

**思考控制改为「完全由节点决定」**

* **移除 API 管理器里的「关闭思维链」开关**，是否思考、思考多强，只由节点上的「思考档位」决定；各模型在 API 管理器里勾选的档位标签仍然决定下拉框里能选哪几档。
* 节点「思考档位」的语义现在是明确的：

  | 档位 | 实际效果 |
  | --- | --- |
  | 默认（不干预） | **不发送任何思考参数**，完全按该供应商/模型的默认行为（默认思考就思考，默认不思考就不思考）。新节点默认就是这个档位。 |
  | 关闭 | 等同于旧版打开「关闭思维链」：发抑制参数（`thinking.type=disabled` / `enable_thinking=false` / `think=false` / `thinkingBudget=0` / `reasoning_effort=minimal`），必要时附加「不要思考」指令。 |
  | 低 / 中 / 高 / 超高 | 按该模型设置的「思考参数风格」翻译成 `reasoning_effort` / `thinking.budget_tokens` / `thinkingConfig.thinkingBudget` 等参数。 |

* 「过滤思维链输出」开关保留不变：它只管**要不要把模型的思考内容显示出来**，与开不开思考无关。
* 兼容性：旧工作流里存下来的「默认（跟随服务设置）」会自动按「默认（不干预）」处理，不会因为档位值变了而失效。

**悬停说明不再和内容重叠**

* API 管理器里小感叹号的悬停说明原来底色取自 `--p-surface-700`，新版 ComfyUI 前端不再产出 `--p-surface-*`，导致底色为空、文字压在内容上。
* 现在补了 `--p-surface-400…900` 兜底，并把 `.pa-tooltip` 改成实心底色 + 描边 + 阴影 + 限宽 320px、自动换行，看起来就是一个小弹窗。

</details>

<details>
<summary><strong>[2026-12-03] 🔥V2.2.0（本改版）</strong></summary>

完整改动说明见 [CHANGELOG.md](CHANGELOG.md)，这里列要点：

**思考档位：改为全手动 6 档（重要）**
* 档位：`默认（跟随服务设置）` / `关闭` / `低` / `中` / `高` / `超高`
* **不再按模型名自动猜能力**：之前 `DeepSeek-V4.1-Flash` 只显示「默认/关闭/中」，实际它支持 `high`/`xhigh`
* 模型能用哪几档，由你在 **API 管理器 → 右键模型 → 修改模型参数设置 → 思考档位** 里勾选；不勾 = 全部可选（「默认」始终可用）
* 同一面板新增 **思考参数风格**（`reasoning_effort` / Claude 预算 / Gemini `thinkingConfig` / `thinking.type` / `enable_thinking` / Ollama `think`），用在「模型名照抄、参数自定」的第三方网关；不确定就留「自动」

**界面**
* API 管理器弹窗支持八方向拖拽缩放（尺寸会被记住）
* 修好「打开 API 管理器就把 ComfyUI 设置面板关掉」：插件所有浮层补上 `data-dismissable-layer`，与新版前端的外点判定对齐

</details>

<details>
<summary><strong>[2026-12-02] 🔥V2.1.1（本改版）</strong></summary>

完整改动说明见 [CHANGELOG.md](CHANGELOG.md)，这里列要点：

**新增**
* **节点「思考档位」**（4 个节点，位于服务/模型下拉框下方）——`默认（跟随服务设置）`／`关闭`／`中`／`高`／`极高`，并按当前所选模型自动裁剪可用档位：OpenAI 推理模型最高到「高」，Claude 用思考预算 4096/8192/16384，Gemini 原生用 `thinkingBudget` 0/4096/12288/24576（Pro 系列不可关闭），Qwen/GLM/DeepSeek 只有开/关，Ollama 用 `think`；认不出的模型只保留「默认」。
* **Google Gemini 原生协议**——API 管理器「接口协议」新增第三项 `Google Gemini 原生 (/v1beta/models/{model}:generateContent)`：请求体走 `contents/parts`（data URL 图片自动转 `inlineData`）、`systemInstruction`、`generationConfig`、`thinkingConfig`，支持 SSE 流式与流式思考过程、`GET /v1beta/models` 模型列表、错误分级降级；原有 OpenAI 兼容与 Anthropic 协议完全不受影响。

**改进（界面）**
* 设置面板与 API 管理器配色修正：补齐 100+ 个 PrimeVue/ComfyUI 变量的兜底值（`--p-primary-*`、`--p-surface-*`、列表选中色、语义色等）——「关闭思维链」「启用高级参数」「过滤思维链」等开关现在有明确的开（主题色）/ 关（灰色）对比。
* 模型列表（`model-tag`）加边框与选中描边，不再只有文字、连成一片。
* 下拉选项之间加分隔线；设置项行加 hover 底色与圆角；服务卡片 / 标签页 / 模型区 / 对话框头尾统一阴影与圆角。

**兼容性**
* 「思考档位 = 默认（跟随服务设置）」等价于旧行为：仍只受服务级「关闭思维链」开关控制，旧工作流行为不变。

</details>

<details>
<summary><strong>[2026-11-04] 🔥V2.1.0（本改版）</strong></summary>

完整改动说明见 [CHANGELOG.md](CHANGELOG.md)，这里列要点：

**新增**
* **图像反推：图片压缩开关**（在节点「视觉服务」上方）——`压缩模式`（自动/关闭原图/自定义）、`压缩最大边长`、`压缩质量`；新增输出端口 `实际发送尺寸`，方便把 AI 返回的坐标换算回原图。

  ![图像反推节点：压缩模式 / 压缩最大边长 / 压缩质量，右侧新增「实际发送尺寸」输出](docs/images/v2.1.0-image-caption-compress.png)

* **max_tokens 全局控制**——设置里新增「反推任务最大Token数」「总是发送最大Token数」；视觉任务不再被硬压到 1500 token，长描述不再被截断。

  ![设置面板：总是发送最大Token数开关；底部「关于」显示版本 2.1.0 与本改版徽标](docs/images/v2.1.0-settings-max-tokens.png)

* **图像反推动态多图端口**——连接 `image_0` 后自动在下方新增空端口。

**修复**
* 设置界面：选择框重复/重叠、API 管理器弹窗背景透明、ComfyUI 设置弹窗开着时插件弹窗点不动（含关闭按钮）。
* 12 语言节点定义里 `Kontext预设` 的过期结构与图像反推节点的旧单图骨架（导致名称/悬停说明不生效）。
* 规则管理器里写死的静态资源路径（目录改名后在 Linux 上 404）。

**改进**
* 5 个节点的输入/输出悬停说明全部改写（含阈值、默认值、生效条件），12 语言同步；界面文案补全（`ui.json` 369 → 407 键）。
* 关闭压缩时保留安全兜底：单图长边 > 4096px 或图片总量过大时自动压缩并告警，避免服务商拒收。

</details>

### 上游历史更新记录

<details open>
<summary><strong>[2026-04-21] 🔥V2.0.6</strong></summary>

**Changes:**
* **V3 架构升级**：全面重构节点底层逻辑，适配 ComfyUI V3 API 标准，大幅提升响应速度与运行稳定性。

**Fixes:**
* **视频反推报错修复**：修复由于部分模型（如 Qwen3.5-Plus）被误判为不支持多图分析而导致的报错问题。现在支持根据模型名智能推断推上限并进行自动截断，不再弹出报错中断任务。
* **Ollama 请求优化与修复**：优化 Ollama 请求逻辑，支持智能路由（`base_url` 不加 `/v1` 走原生 API，加 `/v1` 走 OpenAI 兼容 API），同时修复流式过滤逻辑导致部分模型返回空内容引发崩溃的报错问题。
* **子图挂载优化**：修复子图（Subgraph）节点在 Node 2.0 (Vue) 和 LiteGraph 模式下无法创建小助手或挂载不稳定的问题，支持子图中多个同名输入框的精确匹配。

</details>

<details>
<summary><strong>V2.0.5</strong></summary>

**Changes:**

* **节点随机种子**：为所有节点添加了统一的随机种子实现节点重复执行，移除通过触发词“[R]”机制实现可重复执行的机制；
  
  
* **前端UI新增多语言支持**：感谢@rafek1241
添加了 ui-i18n 功能，目前支持（中、英、日、韩、法、西、俄、德等）；

**Fixes:**
* **节点宽度被锁死**：修复 node2.0 下导致节点无法修改宽度问题。

* **置灰内置服务商 baseUrl输入框**：避免误修改导致请求出现移除。

* **网络异常报错**：修复因为强制直连机制，导致 xflow 等中转站请求出现网络异常报错。
* **图像节点✨图标移至右侧**:避免node2.0 下与节点 id 信息重叠。

</details>
<details>
<summary><strong>V2.0.4</strong></summary>


* **bug修复**：修复标签和历史功能无法使用的问题；

</details>
<details>
<summary><strong>V2.0.3</strong></summary>


* **小助手UI**：修复子图节小助手创建不稳定的情况，图像节点丢失图像的情况下无法创建小助手的情况；
  
* **Ollama**：修复因为代理原因导致HTTP502错误

</details>
<details>
<summary><strong>V2.0.2</strong></summary>

* **标签模块**：修复格式问题，现在可以在自由新建分类和管理标签了。修复预设创建和迁移出错问题；
  
* **小助手UI**：优化node2.0下的挂载方法，修复子图无法创建小助手和某些情况下不稳定的问题，并提升性能；
  
* **交互优化**：请求过程新增流式输入效果、优化交互细节；
  
* **翻译模块**：新增混合语言翻译规则参数，可以设置默认翻译成中文\英文、完善了节点文档翻译；

* **内置规则**：修复部分规则，出现中英混合、kontext输出没有翻译等问题；
  
* **API请求**：修复gemimi-3-pro无法请求的问题；修复ollama404问题；
  
* **节点优化**：完善视频反推节点；
  
* **控制台日志**：优化日志输出，修复进度日志无限输出的bug；
 
* **依赖更新**：避免缺少依赖无法启动问题；

</details>
<details>
<summary><strong>V2.0.0</strong></summary>

* **调用优化**：全面重构小助手，提升API、Ollama调用和稳定度、响应速度；
  
* **UI优化**：重构前端小助手组件，更加稳定，支持**node2.0**模式，可以自定义显示位置、拖动按钮排序；
  
* **标签模块优化**：全新标签机制。改为加载csv模式，支持多到csv随时切换、支持标签收藏；
* **规则模块优化**：全新配置窗口、支持分类、定义规则显示的位置；加入多个预置规则；
* **API服务模块优化**：全新**api**配置界面。支持自定义服务、支持添加多个模型作为备选；扩写、翻译、反推可独立选择服务
* **节点重构**：重构所有节点，支持多语言，添加视频反推节点（**beta**）；
* **用户配置文件迁移**：迁移到 `\user\default\prompt-assistant` 避免重装时用户数据丢失；
* **新增功能**：节点文档翻译、markdown节点翻译

</details>

<details>
<summary><strong>V1.x.x</strong></summary>

<details>
<summary><strong>V1.2.x </strong></summary>

<details>

<summary>[2025-11-12]  V1.2.3 </summary>

* 修复ollama和自定义服务时，返回为空的问题；
* Ollama改用原生接口，更好支持qwen3vl；
* 新增http api作为保底，避免出现请求异常;

</details>

<details>

<summary>[2025-10-14]  V1.2.2 </summary>

* 移除兼容代码，不再支持comfyUI0.3.27以下的版本。避免小助手UI出现问题；
* 修复扩写、翻译使用302.ai服务时报错问题，ollama无法自动释放问题；
* 所有节点添加独立的ollama释放选项；
* 移除llm和vlm的强制直连参数，避免偶发请求报错问题，在设置界面中添加是否直连选项；
* 优化控制台日志输出格式，显示更加清晰直观；

</details>

<details>

<summary>[2025-10-14]V1.2.1 </summary>

* 优化小助手UI的反应灵敏度；
* 增强api请求重试机制；
* 设置界面新增翻译标点符号、自动移除多余空格、移除多余连续点号、保留换行符等选项；
* 标签窗口记忆窗口大小，记忆上次选中的分类，以及标签栏滚动；
* API配置界面，新增自动获取模型列表功能；
* Ollama新增自动释放显存选项；
* 修复预览任意节点在列表情况无法为每个文本框创建小助手的bug。

</details>

<details>

<summary>[2025-9-16]V1.2.0 </summary>

* 新增提示词扩写节点
* 新增302.AI、Ollama服务
* 标签面板新增记忆功能
* 右键菜单支持快速切换服务
* 针对某些主流模型支持关闭思维链
* 优化反推和翻译节点
* 新增交流反馈入口徽标
* 修复下拉菜单bug
* 修复标签面板搜索标签无法插入bug
* 修复base\_url裁剪错误，解决偶发性请求报错

</details>
</details>

<details>

<summary><strong>V1.1.x </strong></summary>

<details>

<summary>[2025-8-28]V1.1.3 </summary>

* 优化小助手UI，实现自动避开滚动条，避免重叠误触
* 修复标签弹窗无滚动条，内容显示不全的问题

</details>

<details>

<summary>[2025-8-23]V1.1.2 </summary>

* 重构节点，解决执行时产生多队列和重复执行的问题
* API配置界面添加模型参数，某些报错可以尝试调整最大token数解决
* 简化图像反推流程，提升反推速度
* 修复了标签按需加载时，无法搜索到未加载的标签

</details>

<details>

<summary>[2025-8-10]V1.1.1 </summary>

-修复图像反推节点报错

</details>

<details>

<summary>[2025-8-10]V1.1.0 </summary>

* 修改了UI交互
* 支持所有兼容OpenAI SDK API
* 新增自定自定义规则
* 新增自定义标签
* 新增图像反推、Kontext预设、翻译节点节点

</details>

</details>

<details>

<summary><strong>V1.0.x</strong> </summary>

<details>

<summary>[2025-6-24]V1.0.6： </summary>

* 修复了一些界面bug

</details>

<details>

<summary>[2025-6-24]V1.0.5： </summary>

* 修复新版创建使用选择工具栏创建kontext节点时，出现小助手UI异常问题
* 修复可能网络环境问题造成的智谱无法服务无法使用问题
* 修复可能出现实例清除出错导致工作流无法加载问题
* 修复AIGODLIKE-COMFYUI-TRANSLATION汉化插件导致标签弹窗打开卡住的问题
* 新增标签面板可以调整大小
* 优化UI资源加载机制

</details>

<details>

<summary>[2025-6-24]V1.0.3： </summary>

* 重构了api请求服务，避免apikey暴露在前端
* 修改了配置的保存和读取机制，解决配置无法保存问题
* 修复了少许bug

</details>

<details>

<summary>[2025-6-21]V1.0.2：</summary>

* 修复了少许bug

</details>

<details>

<summary>[2025-6-15]V1.0.0:</summary>

* 一键插入tag
* 支持llm扩写
* 支持百度翻译和llm翻译切换
* 图片反推提示词
* 历史、撤销、重做

</details>

</details>

</details>

## **✨ 功能介绍**
#### 💡提示词优化+翻译

`支持预设多套提示词优化规则（如扩写、qwen-edit指令优化，kontext指令优化并翻译等`

`无语设置目标语言，自动中英互译，自带翻译缓存功能，避免重复翻译导致原文偏差`

![翻译扩写](https://github.com/user-attachments/assets/a37b715e-ecfd-47d6-a4b8-a0b1e6bb9fcd) 


#### 🖼图像反推

`在图像节点上快速实现将图片反推成提示词，支持（中/英），支持多种反推风格（如自然语言、Tag风格...）`

![反推](https://github.com/user-attachments/assets/3713ddc5-4e2e-4412-88ee-077d86f21b99)


#### 🔖标签、短语预设与收藏

`可将常用标签、短语、Lora触发词收集，快速插入。标签可收藏、自定义、排序、并且支持多套标签切换。`

![标签功能](https://github.com/user-attachments/assets/944173be-8167-42eb-93d9-e0c05256ccf8)


#### 🕐历史、撤销、重做

`可以按句为单位记录（输入框失焦触发记录），撤销和重做提示词，支持跨节点查看提示词历史记录。`

![历史](https://github.com/user-attachments/assets/85868b9e-1bf5-4789-9a71-97af80ef2bc8)


#### 📜Markdown和节点文档翻译

`支持翻译note节点和Markdown节点，并保持格式`

![markdown](https://github.com/user-attachments/assets/c2ac1266-f8c1-4b27-ba41-13c5b5e5e689)

`支持翻译英文节点文档（beta：仅在英文节点才会出现翻译按钮）`

![nodedoc](https://github.com/user-attachments/assets/32c9a712-20c3-4b5e-b331-bfb885b7b5d4)



### 📒节点介绍
节点分类`✨Prompt Assistant`

#### **🔹翻译节点**
`✨Prompt Assistant → 提示词翻译`

<img width="1700" height="700" alt="翻译节点" src="https://github.com/user-attachments/assets/9dbc9fc9-1b91-43b6-822e-d598b2c8168f" />


#### **🔹提示词优化节点**
`✨Prompt Assistant → 提示词优化`

<img width="1700" height="911" alt="扩写节点" src="https://github.com/user-attachments/assets/ea821506-d684-4526-9119-621bb0467ddf" />


#### **🔹图像反推节点**
`✨Prompt Assistant → 图像反推提示词`

`可以反推图像、结合视觉模型优化图像编辑指令`

<img width="1700" height="800" alt="图像反推节点" src="https://github.com/user-attachments/assets/8ff3ac96-724a-48d0-8e15-23fe0b28bec1" />

<img width="1700" height="800" alt="编辑模型配合视觉理解" src="https://github.com/user-attachments/assets/a95dc0f4-1d46-438f-a242-4087f6e8361a" />




#### **🔹视频反推节点**
`✨Prompt Assistant → 视频反推提示词`

<img width="1700" height="1080" alt="视频反推节点" src="https://github.com/user-attachments/assets/0143096b-24d5-4308-82ff-e0a99144db0b" />
<img width="1700" height="1102" alt="选取帧工具" src="https://github.com/user-attachments/assets/96c2bd08-b26c-4df1-b32c-be8e20328c97" />





## **📦 安装方法**

### ⚠️旧版本迁移注意事项

`如果您安装过提示词小助手2.0之前的版本，请注意备份原插件目录下的config目录。避免api配置、自定义规则、自定义标签数据丢失！`

如果您之前是通过**Manager**安装则直接更新即可，如果您使用的是手动安装，建议删除旧的插件目录（记得备份config目录！！）将新的插件放入到`custom\custom_nodes`目录，再将需要恢复的配置文件放回config目录

#### **从ComfyUI Manager中安装**

在Manager中输入`Prompt Assistant`或`提示词小助手`，点击`Install`，选择最新版本安装。

<img width="1800" height="1098" alt="安装" src="https://github.com/user-attachments/assets/167eb467-a77d-4a37-a95b-e935ca354284" />



#### **克隆代码仓库**


1. 导航到您的ComfyUI自定义节点文件夹:
   ```bash
   cd ComfyUI/custom_nodes
   ```

2. 克隆这个代码仓库:
   ```bash
   git clone https://github.com/yawiii/ComfyUI-Prompt-Assistant.git
   ```

3. 重启 ComfyUI：

#### **下载插件压缩包**

1.  从[克隆仓库](https://github.com/yawiii/comfyui_prompt_assistant/releases)中下载最新版本

    解压缩到 `ComfyUI/custom_nodes` 目录下

    `⚠️注意：建议将插件目录名称修改为：prompt-assistant，以符合ComfyUI规范`
<img width="600" height="276" alt="github安装" src="https://github.com/user-attachments/assets/99783a78-6e0b-42aa-8f9e-7146ebcef5fd" />


2. 重启 ComfyUI

### 数据自动迁移

新版本能自动将用户的api配置、自定义规则、自定义标签进行升级和迁移。您可以根据自己的需要，将要做迁移的文件，放置在`prompt-assistant\config`目录下。如果不选择迁移，重新安装后，API配置信息，需要重新手动配置！ 可迁移文件有
新版本的小助手配置文件储存在`ComfyUI\user\default\prompt-assistant`目录下，

<img width="600" height="419" alt="迁移" src="https://github.com/user-attachments/assets/90b8f90f-51df-4537-b735-ae07c3cdff7f" />






## **⚙️ 配置说明**

### 配置API Key，并配置模型

<img width="1593" height="1119" alt="进入配置页面" src="https://github.com/user-attachments/assets/ea01c0bc-fe0f-40be-991c-d7833965213a" />

<img width="1569" height="1137" alt="apI配置窗口" src="https://github.com/user-attachments/assets/9d982773-2939-480b-a691-bb89a227a9ff" />


### 服务说明

您可以需求新增服务商，或者选择内置的服务商进行使用：

`⚠️免责声明：本插件仅提供API调用工具，第三方服务责任与本插件无关，插件所涉用户配置信息均存储于本地。对于因账号使用产生的任何问题，本插件不承担责任！`


​**百度翻译（机器翻译**​）：[百度通用文本翻译申请入口](https://fanyi-api.baidu.com/product/11)

`速度快，但是翻译质量一般。使用魔法时可能会导致无法请求每个月有免费500w额度`


**​智谱（大语言模型模型）：​**[智谱API申请入口](https://www.bigmodel.cn/invite?icode=Wz1tQAT40T9M8vwp%2F1db7nHEaazDlIZGj9HxftzTbt4%3D)

`速度快，无限额度；注意：模型有审查，如果请求内容违规，会返回空结果。并非插件bug。最近智谱开始限制请求频率了。`


**​xFlow-API聚合：​**[xFlow API申请入口](https://api.xflow.cc/register?aff=Z063)

`提供各类模型API聚合（如Gemini、nano Bannana、Grok、ChatGTP...），实现一个APIkey调用所有主流大模型，无需解决网络问题；`

**其他服务商可自行添加**

<a id="responses-guide"></a>

### 何时选择 OpenAI Responses

只有服务商开放 `/v1/responses` 时，才在 **设置 → 提示词小助手 → 配置 → API 管理器 → 服务商 → 接口协议** 选择 **OpenAI Responses**。OpenAI 官方 Base URL 示例：`https://api.openai.com/v1`。如果网关只支持 `/v1/chat/completions`，继续用 OpenAI 兼容协议；请求失败不会自动换协议。

* 这是单次生成请求，发送 `store: false`，不提供连续对话或工具代理。文本任务用 LLM；单图、多图和视频抽帧用支持相应图片输入的 VLM，不上传整段视频。
* **图像反推节点**按请求模式选择流式或非流式，优先级是节点明确选择 → 视觉模型覆盖 → 全局设置。**其他请求**按服务商页的 Responses 流式选项：开启接收 SSE，关闭接收非流式 JSON。

<a id="output-guide"></a>

### 设置最大输出 Token 数

在 API 管理器中右键文本或视觉模型，点 **修改模型参数设置**。上限是单次生成预算，不是目标字数或上下文长度；部分模型的思考与正文共用额度。

* **跟随服务商默认**：保留手动值，但不发送上限，忽略全局覆盖和「总是发送」。这不等于无限输出。Anthropic Messages 必填 `max_tokens`，只能选自定义。
* **自定义输出上限**：可手填正整数，也可点 12 个常用预设，展开「更多档位」另有 6 个。例如 `128000` 与 `131072` 是不同数值。全局最大 Token 数为正时优先，设为 `0` 才按模型取值。是否发送还取决于协议、请求模式和高级参数或「总是发送」开关。
* 发送上限时，OpenAI 官方 Chat 用 `max_completion_tokens`，Responses 用 `max_output_tokens`。兼容性重试可能去掉采样或思考字段，但会保留已发送的上限。图像反推的精简模式不发送上限。

<a id="thinking-guide"></a>

### 模型的思考档位和参数风格

1. 进入 **设置 → 提示词小助手 → API 管理器**，选渠道，右键一个文本或视觉模型，点 **修改模型参数设置**。上面的八个档位控制节点下拉框允许选什么：**默认（不干预）、关闭、低、中、高、超高、max、ultra**。「默认」始终保留。已有的自定义勾选不会自动扩大；若要在该模型上使用新档，勾上并保存即可。
2. **思考参数风格**决定如何把档位写进请求。不确定时保留「自动」。可选项取决于协议，包括不发送思考参数、OpenRouter、Claude 自适应或预算、Gemini 等级或预算、Qwen 预算、GLM、Responses 等。Claude 手动预算须小于最大输出 Token 数。
3. 点击旁边的 **!** 可逐档查看标准请求拟发送的字段，不调用模型。「档位合并」表示多档发送相同参数，例如开关型风格的 `max`、`ultra` 都表示开启。「渠道未知」表示需要核对服务商文档，不代表模型一定支持或不支持。「关闭」只是尝试关闭；「不发送思考参数」则将决定权交给服务商。
4. **自定义（按档位填写 JSON）**只接受当前协议允许的思考字段，不能填写完整请求体。键名使用 `关闭`、`低`、`中`、`高`、`超高`、`max`、`ultra`，不要把 `高` 写成 `high`。例如 Responses 可填 `{"高":{"reasoning":{"effort":"high"}}}`；默认档和未填写的档位不发送思考参数。
5. 图像反推的**精简（非流式）**模式不发思考、采样或输出上限，切回标准模式才会使用所选档位。「过滤思维链输出」只控制返回文本，不会关闭思考。


### 使用 Google Gemini 原生协议

API 管理器里新建/编辑一个通用服务商，在「接口协议」下拉里选择 **`Google Gemini 原生 (/v1beta/models/{model}:generateContent)`**：

1. Base URL 填 `https://generativelanguage.googleapis.com`（留空也会自动用这个；填了 `/v1beta` 也认）
2. API Key 填 Google AI Studio 的 key
3. 模型名填 `gemini-2.5-flash` / `gemini-2.5-pro` / `gemini-3-pro-preview` 等（带不带 `models/` 前缀都行）
4. 节点只按你在 API 管理器中勾选的档位显示，不会自动探测 Gemini 的能力。可点击「思考参数风格」旁的 **!** 查看所选模型的 `thinkingBudget` 或 `thinkingLevel` 映射；「关闭」可选不代表模型支持彻底关闭。

> 只想用 `chat/completions` 兼容端点时，继续选「OpenAI 兼容」，Base URL 填 `https://generativelanguage.googleapis.com/v1beta/openai` 即可；两种方式互不影响。


## **🎀特别感谢以下朋友！**

感谢群友为V2.0.0版本提供规则模板：阿丹、CJL、诺曼底


