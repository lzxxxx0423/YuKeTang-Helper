# 雨课堂 · 随堂题自动作答助手

监听雨课堂网页，老师发出随堂题后自动识别、自动提交，桌面弹窗 + 手机推送实时提醒。**现已提供 Windows 桌面版与 Android 独立手机版（无需电脑）。**

[下载 Windows 版](https://github.com/lzxxxx0423/YuKeTang-Helper/releases/latest) · [下载 Android 版](https://github.com/lzxxxx0423/YuKeTang-Helper/releases/tag/android-v0.2.0) · [Android 介绍](#android-手机版apk无需电脑) · [演示模式](#演示模式无需-api-key) · [常见问题](#常见问题)

> **免责声明**：本项目仅供学习浏览器自动化与大模型调用技术使用。用它代替本人作答可能违反你所在学校的纪律和雨课堂用户协议，**后果由使用者自负**。仓库不包含任何真实题目、课程数据或平台内部信息；请勿把你的 `config.yaml`（含 API key）和 `.browser-profile/`（含登录态）提交到任何公开仓库。

**运行环境：Windows 10/11（桌面版） · Android 8.0+（手机独立版）**（Mac/Linux 请自行改造）。

## 安装教程（Windows 桌面版）

### 方式一：下载安装包（推荐，不用自己配环境）

1. 打开 [Releases](https://github.com/lzxxxx0423/YuKeTang-Helper/releases/latest)，下载最新的 `YuKeTangHelper-Setup-x.y.z.exe`
2. **双击运行** → 中文向导一路「下一步」→ 完成（用户级安装，不需要管理员权限）
3. 首次启动会**自动创建运行环境并安装依赖**（1–3 分钟，黑窗口里有进度，别关）
4. 面板自动弹出，即可开始配置（见 [首次使用](#首次使用)）

> 未签名的 exe 首次运行可能弹 SmartScreen「Windows 已保护你的电脑」→ 点 **更多信息 → 仍要运行** 即可。
> 卸载：开始菜单「卸载 YuKeTang-Helper」，或 设置 → 应用 → 已安装的应用。

安装包默认装到 `%LOCALAPPDATA%\YuKeTangHelper`，也可以在向导里改成别的目录（如 `D:\YuKeTangHelper`）。

### 方式二：源码运行（适合想改代码的人）

需要 **Python 3.10+**（安装时务必勾选 **Add Python to PATH**）。然后任选一种：

**A. 下载 ZIP**

1. 仓库页 → 绿色 **Code** → **Download ZIP** → 解压到任意目录
2. 双击目录里的 **`启动.bat`**：首次会自动建 `.venv` 并装依赖，之后直接启动

**B. 用 git**

```bash
git clone https://github.com/lzxxxx0423/YuKeTang-Helper.git
cd YuKeTang-Helper
```

然后双击 `启动.bat`，或手动执行：

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python main.py --panel
```

**浏览器**：程序会自动探测本机 Edge / Chrome，无需额外安装；两者都没有时才执行 `python -m playwright install chromium`。

### 前置要求

| 项目 | 要求 |
|---|---|
| 系统 | Windows 10 / 11 |
| Python | 3.10 及以上（安装包方式首次启动也会用到） |
| 浏览器 | 本机 Edge 或 Chrome（一般系统自带 Edge） |
| 大模型 | 任选一个 **多模态（能读图）** 的 OpenAI 兼容端点 + API Key |

支持的厂商见下方 [模型设置](#模型设置)。

### 首次使用

1. **启动面板**：安装版点桌面图标；源码版双击 `启动.bat`
2. **填 API Key**：面板右侧「模型设置」→ 选厂商 → 填 Key → 保存
3. **开始监听**：点「开始监听」→ 弹出的浏览器窗口里**扫码登录雨课堂**
4. **保持运行**：之后全自动；浏览器窗口可以最小化（面板上「隐身运行」），关掉黑窗口等于退出

想先看流程、不花 API 费用：[演示模式](#演示模式无需-api-key)。

### 演示模式（无需 API Key）

双击 `演示模式.bat`：本地起一个假模型服务，不连真实页面也能看到「检测 → 识别 → 决策 → 通知」的完整流程。

> 假模型的答案不可信，只用于验证环境是否装好；演示模式下**绝不会真的点击提交**。

### 常见问题

**Q：双击 `启动.bat` 一闪而过 / 提示 `failed to create venv`？**
A：没装 Python，或装时没勾 "Add to PATH"。装好 Python 3.10+ 后重开窗口再试。

**Q：`pip install` 很慢或超时？**
A：换国内镜像，在 `启动.bat` 的 pip 命令后加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`，或手动执行
`.venv\Scripts\pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`。

**Q：提示缺少 Playwright 浏览器内核？**
A：执行 `python -m playwright install chromium`；或者装个 Edge/Chrome，程序会直接用它们。

**Q：面板窗口没弹出来？**
A：手动打开浏览器访问 `http://127.0.0.1:47821/`（端口被占用时会自动顺延到 47822–47824，看黑窗口里打印的地址）。

**Q：登录态失效 / 提示重新扫码？**
A：在浏览器窗口重新扫码登录后重启程序。登录态存在 `.browser-profile/`，删掉就要重新扫码。

**Q：SmartScreen 提示"未知发布者"？**
A：点「更多信息 → 仍要运行」。个人项目未购买代码签名证书，属正常现象。

**Q：能在 Mac / Linux 上用吗？**
A：桌面版不能（弹窗、通知和启动脚本都是 Windows 专用的）；Android 手机请直接看下方 [Android 手机版](#android-手机版apk无需电脑)。

## Android 手机版（APK，无需电脑）

独立原生 Android 客户端（Kotlin + Jetpack Compose），支持在 **Android 8.0+** 手机上脱离电脑直接监听随堂题、识题提交与接收推送。

- **下载地址**：前往 [android-v0.2.0 Release](https://github.com/lzxxxx0423/YuKeTang-Helper/releases/tag/android-v0.2.0) 下载 `YuKeTangHelper-Android-0.2.0.apk`（约 11 MB）。
- **版本独立**：Android 版使用 `android-vX.Y.Z` 标签发布，与 Windows 版 `Latest` Release 互不覆盖。

### Android 版核心特性
- **手机原生简洁视图 + 底层桌面引擎**：「课堂」页默认展示原生卡片（「正在上课」高亮一键进入、登录态、标签切换、快捷干跑、最近一题原图与作答预览）；底层持续保留 1280px 桌面 WebView 稳定收题与点击提交，顶部可随时一键切回「完整网页」。
- **原生后台微信扫码 + `sessionid` 免重扫**：点击「微信扫码登录」后，App 在后台通过原生 `OkHttp` WebSocket（`wss://<host>/wsapp/`）等待微信确认并自动 `POST /pc/web_login` 换取 `sessionid` 落盘备份（约 14 天内免重扫）；也支持在「课堂 / 设置」页直接**粘贴浏览器 `sessionid` 或整段 Cookie** 登录。
- **后台保活与双通道监听**：前台服务 + `WakeLock` / `WifiLock` + `1×1px` 透明悬浮窗宿主；WebSocket 唤醒 + `MutationObserver` + 轮询兜底 + 幂等去重 + 提交冷却防重复点击。
- **多通道推送**：手机本地高优先级通知 + **PushPlus（个人微信）** / 企业微信 / 钉钉 / 通用 JSON Webhook；设置页测试按钮直接返回 HTTP 状态与 `errcode` / `code` 明细。
- **内置 GitHub 自动检测更新**：已默认绑定本仓库，启动时每 6 小时静默检测最新包含 `.apk` 的正式 Release，支持应用内进度条下载安装与可选下载加速镜像前缀。
- **全功能齐备**：同样支持 OpenAI 兼容多模态模型、`max_tokens=0` 防推理截断、演示模式（绝不点击真实页面）、Room 历史留痕、离线选图试跑与 `failures.log`。

### Android 版首次配置
1. 安装 APK 后进入 **设置 → 1. 手机后台保活**：依次开启通知、悬浮窗、电池优化白名单，并在系统设置里开启自启动 / 允许后台高耗电 / 多任务加锁。
2. 在 **设置 → 2. 视觉大模型** 填入多模态 API Key（或先开启「演示模式」跑通流程）。
3. 进入 **课堂** 页，选择 **粘贴 sessionid** 或 **微信扫码登录**（弹出「雨课堂登录成功」通知后切回助手即可）。
4. （可选）在 **设置 → 5. 通知推送** 选择 **PushPlus(微信)** 或 **企业微信**，点击「保存并发送一条测试通知」确认。

> **升级提示**：当前公开包为 **Debug 调试签名**。后续更新请直接**覆盖安装**，不要先卸载旧版，以免清空已保存的 API Key、推送与登录态。若未来切换为正式 Release 签名，系统会要求卸载重装一次。

## 功能

- **检测**：MutationObserver 主通道 + 1 秒轮询兜底；多标签课程页全覆盖；src 归一化去重 + 提交冷却，PPT 翻页不会误触发
- **识别**：抓题图原图（带浏览器 cookie 下载，失败退回元素截图），调视觉大模型，强约束 JSON 输出
- **决策**：置信度阈值、页面选项数与模型判定数交叉校验、答不出来时的兜底策略
- **提交**：字母转 DOM 下标点选 + 点提交按钮；雨课堂"答完按钮隐藏"的特殊判定
- **通知**：桌面大弹窗 + 企业微信/钉钉/任意 webhook（Android 版另支持 PushPlus 个人微信推送）
- **留痕**：每题一个 `runs/` 目录（原图 + 整页截图 + meta.json 诊断信息）+ SQLite 历史 + 持久化失败日志 `data/failures.log`
- **面板**：本地网页控制台（应用窗口形态），实时状态 / 日志 / 历史 / 模型设置 / 离线试识别

## 模型设置

面板右侧「模型设置」卡片里直接选厂商、填 API Key：

| 厂商 | 示例多模态模型 |
|---|---|
| DeepSeek | deepseek-flash |
| 通义千问 | qwen-vl-max / qwen3-vl-plus |
| 智谱 GLM | glm-4v-plus / glm-4.5v |
| Kimi | moonshot-v1-128k-vision-preview |
| 豆包 | doubao-1.5-vision-pro-32k |
| OpenAI | gpt-4o / gpt-4o-mini |
| Gemini | gemini-2.5-flash |
| OpenRouter / 自定义 | 任何 OpenAI 兼容端点 |

**必须是多模态（能读图）模型。** 已知的纯文本模型（如 deepseek-chat、glm-4-air）会在保存和启动时直接被拦下；不在名单里的模型请点「测试多模态」——程序会发一张小测试图验证端点确实接受图片输入。命令行也可以：`python main.py --check-model`。

## 失败处理模式

模型答不出来或置信度不足时，两种模式任选（面板单选 / `decision.fallback_mode`）：

- `auto`：按 `random_on_failure` / `submit_low_confidence` 自动处理——随机选一个提交，或低置信也照交
- `manual`：一律**不提交**，推送 `manual_review` 提醒（桌面 + 手机），等你手动作答

## 命令行

| 命令 | 作用 |
|---|---|
| `python main.py --panel` | 图形面板（推荐），加 `--mock` 演示 |
| `python main.py --check-model` | 校验配置的模型是否支持图片输入 |
| `python main.py --dry-run -f x.png` | 只识别不点页面，验证模型配置 |
| `python main.py --stats` | 最近答题记录 |
| `python main.py` | 无面板直接监听（调试用） |

## 目录结构

```
main.py            入口（CLI / 面板 / dry-run）
ykt/
  app.py           应用编排：后台监听线程 + 面板 API 方法
  panel.py         本地控制台（随机 token 鉴权、SSE 推送、模型设置）
  browser.py       Playwright 持久化浏览器 + 登录探活
  watcher.py       MutationObserver + 轮询双通道监听、去重/冷却
  grabber.py       题图抓取（原图下载 / 元素截图降级）
  solver.py        OpenAI 兼容视觉调用 + 容错 JSON/判断题解析 + 截断自愈 + 失败分类
  pipeline.py      决策与编排（置信度/选项数校验、fallback 模式）
  submitter.py     页面点击与提交判定
  models.py        厂商预设 + 多模态静态分类 + 在线校验
  notify.py        桌面弹窗 + webhook（后台线程不阻塞监听）
  store.py         runs 留痕 + SQLite + 持久化失败日志（failures.log）
  state.py         面板状态（线程安全）
  settings.py      配置加载/合并/保存
  config_template.py  首次运行自动生成的缺省配置
  mockllm.py       本地假模型（演示模式）
installer/
  YuKeTangHelper.iss          安装包构建脚本（Inno Setup）
  Languages/ChineseSimplified.isl  安装向导简体中文语言包
  build.md                    构建与发布说明
config.example.yaml  配置模板（复制为 config.yaml 使用）
dev/               开发期调试脚本（用 YKT_PORT 环境变量或默认 47821 连面板）
fixtures/          演示用题图
```

## 给维护者：打包与发版

### Windows 桌面版
1. 改 `installer/YuKeTangHelper.iss` 里的 `MyAppVersion`
2. 用 Inno Setup 编译（命令行）：
   ```powershell
   & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" "installer\YuKeTangHelper.iss"
   ```
3. 产物在 `installer\Output\`（已被 `.gitignore` 排除，不随仓库提交）
4. GitHub → Releases → 新建 tag（如 `v0.2.3`）→ 上传 exe → 发布

详细步骤见 [`installer/build.md`](installer/build.md)。

### Android 手机版
1. 递增 `app/build.gradle.kts` 里的 `versionCode` 与 `versionName`
2. 构建 APK（重命名为 `YuKeTangHelper-Android-x.y.z.apk`）
3. GitHub → Releases → 新建 tag **`android-vx.y.z`** → 上传 `.apk` → **取消勾选 "Set as the latest release"**（避免覆盖 Windows 版 `Latest`）→ 发布；Android 客户端会自动扫描最新包含 `.apk` 的正式 Release。

## 安全说明（给贡献者/审查者）

- 面板只绑 `127.0.0.1`，且所有 `/api/*` 与 `/events` 都要求启动时随机生成的 token（恒定时间比较），防恶意网页借面板操作浏览器。**注意**：token 内嵌在首页 HTML 里，同机其他进程可以读到——它能挡住跨域网页攻击，挡不住本机恶意进程（本机被控时你的 cookie 本来就已失守）
- `/api/eval`（在已登录页面执行任意 JS）**默认关闭**，需 `dev.enable_remote_eval: true` 显式开启，仅给 `dev/` 调试脚本用
- 面板日志/历史渲染全部走 `textContent`，模型输出和页面内容无法注入 XSS
- 监听只处理 `watch.allowed_domains` 内的页面；题图下载只允许 http(s) 且限 8MB
- LLM 端点强制 https（本机调试地址例外）；`/api/try` 上传限 16MB
- webhook 发送在后台线程，超时不会冻结监听循环。**注意：题干文本会随 webhook 发给第三方（企业微信/钉钉），介意就不要配 `webhook_url`**
- 配置面板回写只接受显式传入的字段，不回读旧文件
- `.gitignore` 已排除：登录态 profile、`config.yaml`、`.panel-token`、`runs/`（题目截图）、`data/`（答题历史）、`debug/`、`installer/Output/`

## 已知边界

- 只做过雨课堂（长江雨课堂域名）实测；其他学校分站若 DOM 结构不同，需调整 `watch.image_container_selectors` / `options.selectors`
- 面板回写 `config.yaml` 会丢失手写注释（完整注释看 `config.example.yaml`）
- `test_*.py` 是开发期手动脚本，不是 pytest 测试
- Windows 安装包不含 Python 与浏览器，依赖本机环境；如需"零依赖"，需要把 Python 嵌入包一起打进安装包
- Android 版当前为调试签名包且仅做单账号支持，后续视需要补齐正式签名与配置导入/导出

## 许可证

MIT
