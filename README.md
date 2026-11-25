# 雨课堂 · 随堂题自动作答助手

监听雨课堂网页，老师发出随堂题后自动识别、自动提交，桌面弹窗 + 手机推送实时提醒。

> **免责声明**：本项目仅供学习浏览器自动化与大模型调用技术使用。用它代替本人作答可能违反你所在学校的纪律和雨课堂用户协议，**后果由使用者自负**。仓库不包含任何真实题目、课程数据或平台内部信息；请勿把你的 `config.yaml`（含 API key）和 `.browser-profile/`（含登录态）提交到任何公开仓库。

**运行环境：Windows**（弹窗、通知、启动脚本都依赖 Windows；Mac/Linux 请自行改造）。

## 快速开始

**前提：Windows + Python 3.10+。浏览器用你本机已装的就行**——程序自动探测，优先用 Edge、其次 Chrome，都没有才用 Playwright 自带内核（首次会提示 `python -m playwright install chromium`）。

```bash
pip install -r requirements.txt
cp config.example.yaml config.yaml   # 然后填 llm.api_key（也可以在面板里填）
```

双击「启动.bat」（等价于 `python main.py --panel`，首次运行自动建 venv 装依赖）→ 弹出应用面板 →
在「模型设置」卡片选厂商填 key 保存 → 点「开始监听」→ 浏览器窗口扫码登录 → 之后全自动。

不想马上用真账号？双击「演示模式.bat」：本地起一个假模型服务，不开真页面也能看到完整流程。

## 功能

- **检测**：MutationObserver 主通道 + 1 秒轮询兜底；多标签课程页全覆盖；src 归一化去重 + 提交冷却，PPT 翻页不会误触发
- **识别**：抓题图原图（带浏览器 cookie 下载，失败退回元素截图），调视觉大模型，强约束 JSON 输出
- **决策**：置信度阈值、页面选项数与模型判定数交叉校验、答不出来时的兜底策略
- **提交**：字母转 DOM 下标点选 + 点提交按钮；雨课堂"答完按钮隐藏"的特殊判定
- **通知**：桌面大弹窗 + 企业微信/钉钉/任意 webhook
- **留痕**：每题一个 `runs/` 目录（原图 + 整页截图 + meta.json）+ SQLite 历史
- **面板**：本地网页控制台（应用窗口形态），实时状态 / 日志 / 历史 / 模型设置 / 离线试识别

### 模型设置（v2 新增）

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

### 失败处理模式（v2 新增）

模型答不出来或置信度不足时，两种模式任选（面板单选 / `decision.fallback_mode`）：

- `auto`（原有模式）：按 `random_on_failure` / `submit_low_confidence` 自动处理——随机选一个提交，或低置信也照交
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
  solver.py        OpenAI 兼容视觉调用 + JSON 强约束解析 + 截断自愈
  pipeline.py      决策与编排（置信度/选项数校验、fallback 模式）
  submitter.py     页面点击与提交判定
  models.py        厂商预设 + 多模态静态分类 + 在线校验
  notify.py        桌面弹窗 + webhook（后台线程不阻塞监听）
  store.py         runs 留痕 + SQLite
  state.py         面板状态（线程安全）
  settings.py      配置加载/合并/保存
  config_template.py  首次运行自动生成的缺省配置
  mockllm.py       本地假模型（演示模式）
config.example.yaml  配置模板（复制为 config.yaml 使用）
dev/               开发期调试脚本（用 YKT_PORT 环境变量或默认 47821 连面板）
fixtures/          演示用题图
```

## 安全说明（给贡献者/审查者）

- 面板只绑 `127.0.0.1`，且所有 `/api/*` 与 `/events` 都要求启动时随机生成的 token（恒定时间比较），防恶意网页借面板操作浏览器。**注意**：token 内嵌在首页 HTML 里，同机其他进程可以读到——它能挡住跨域网页攻击，挡不住本机恶意进程（本机被控时你的 cookie 本来就已失守）
- `/api/eval`（在已登录页面执行任意 JS）**默认关闭**，需 `dev.enable_remote_eval: true` 显式开启，仅给 `dev/` 调试脚本用
- 面板日志/历史渲染全部走 `textContent`，模型输出和页面内容无法注入 XSS
- 监听只处理 `watch.allowed_domains` 内的页面；题图下载只允许 http(s) 且限 8MB
- LLM 端点强制 https（本机调试地址例外）；`/api/try` 上传限 16MB
- webhook 发送在后台线程，超时不会冻结监听循环。**注意：题干文本会随 webhook 发给第三方（企业微信/钉钉），介意就不要配 `webhook_url`**
- 配置面板回写只接受显式传入的字段，不回读旧文件
- `.gitignore` 已排除：登录态 profile、`config.yaml`、`.panel-token`、`runs/`（题目截图）、`data/`（答题历史）、`debug/`

## 已知边界

- 只做过雨课堂（长江雨课堂域名）实测；其他学校分站若 DOM 结构不同，需调整 `watch.image_container_selectors` / `options.selectors`
- 面板回写 `config.yaml` 会丢失手写注释（完整注释看 `config.example.yaml`）
- `test_*.py` 是开发期手动脚本，不是 pytest 测试

## 许可证

MIT
