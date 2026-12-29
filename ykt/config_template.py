"""缺省 config.yaml 模板（config 文件不存在时自动生成）。

与 settings.DEFAULTS 保持同步；完整注释版见仓库根目录 config.example.yaml。
"""

CONFIG_TEMPLATE = """\
# ============ 浏览器 ============
browser:
  user_data_dir: "./.browser-profile"
  headless: false
  channel: ""
  locale: "zh-CN"
  timezone: "Asia/Shanghai"
  viewport: { width: 1600, height: 1000 }
  slow_mo: 0
  start_url: "https://changjiang.yuketang.cn/"
  login_grace_seconds: 90
  resume_last_page: true
  alive_selectors: [".user-avatar", ".avatar"]
  alive_fail_threshold: 2

# ============ 监听 ============
watch:
  image_container_selectors:
    - ".page-exercise img.cover"
    - ".page-exercise img"
    - ".exercise img, .question img, .problem img"
    - "[class*='question'] img, [class*='exercise'] img"
  poll_interval_ms: 1000
  observer_debounce_ms: 400
  dedupe_ttl_seconds: 30
  cooldown_after_submit_seconds: 5
  scan_existing_on_start: false
  min_options: 2
  allowed_domains: ["yuketang.cn"]

# ============ 调试 ============
dev:
  enable_remote_eval: false

# ============ 作答 ============
options:
  selectors:
    - ".page-exercise .options-label"
    - ".slide__wrap .options-label"
    - ".options-label"
    - ".option-item, .choice-item, .answer-item"
  submit_selectors:
    - ".page-exercise .submit-btn"
    - ".slide__wrap .submit-btn"
    - ".submit-btn, .confirm-btn, .answer-submit"
  order_matches_dom: true
  option_order_map: {}
  click_settle_ms: 350

# ============ 大模型 ============
llm:
  provider: "custom"        # 面板用的预设厂商标识，真正生效的是下面三项
  base_url: "https://api.deepseek.com/v1"
  api_key: "sk-REPLACE_ME"
  model: ""
  temperature: 0.0
  max_tokens: 0             # 0 = 不下发该参数（推理模型防截断）
  timeout_seconds: 60
  retries: 1
  extra_headers: {}
  include_page_context: false

# ============ 决策 ============
decision:
  confidence_threshold: 0.85
  # fallback_mode:
  #   auto   = 模型答不出来/低置信时按下面两项自动处理（原有模式）
  #   manual = 一律不提交，推送给你人工判断
  fallback_mode: "auto"
  random_on_failure: true        # 仅 fallback_mode=auto 时生效
  submit_low_confidence: false   # 仅 fallback_mode=auto 时生效
  retry_on_option_mismatch: true
  abort_on_mismatch: true
  multi_choice_min_selected: 2

# ============ 通知 ============
notify:
  enabled: true
  desktop: true
  desktop_mode: "popup"
  popup_width: 340
  popup_height: 112
  popup_seconds: 6
  kind: "wecom"
  webhook_url: ""
  events:
    submitted: true
    random_submitted: true
    low_confidence: true
    manual_review: true
    session_dead: true
    error: true
  timeout_seconds: 10

# ============ 存储 ============
storage:
  runs_dir: "./runs"
  db_path: "./data/answers.db"
  error_log_path: "./data/failures.log"
  keep_days: 30
"""
