# 打包与发布说明（让用户点一下 Release 就能装）

目标：GitHub Release 里放一个 `YuKeTangHelper-Setup-x.y.z.exe`，用户下载 → 双击 → 下一步 → 装好，桌面出现图标。

## 一、本地构建（一次性，约 5 分钟）

1. Inno Setup 6 已装在本机：`C:\Program Files (x86)\Inno Setup 6\ISCC.exe`
   （本机 GitHub 直连不通，安装包是通过镜像下载的官方 exe：
   `https://ghfast.top/https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe`。
   换机器时也可从 `https://jrsoftware.org/isdl.php` 下载。）
   简体中文语言包已随仓库放在 `installer\Languages\ChineseSimplified.isl`，无需另装。

2. 命令行编译（推荐，可放进 CI）：

   ```powershell
   & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" "D:\UserData\Desktop\yuketang-helper\installer\YuKeTangHelper.iss"
   ```

   或打开 **Inno Setup Compiler** → `File → Open` → 选 `YuKeTangHelper.iss` → 按 **F9**。

3. 产物：`installer\Output\YuKeTangHelper-Setup-0.2.0.exe`（约 2 MB，因为不含 Python 与浏览器）

## 二、在干净环境验证（必须做）

在一台**没装本项目、没用过本项目**的机器/虚拟机上：

1. 双击 Setup.exe → 下一步 → 完成 → 勾选"立即启动"
2. 首次启动 `启动.bat` 会自动建 `.venv` 并 `pip install`（1–3 分钟，控制台有进度）
3. 面板弹出说明安装成功；如果控制台提示 `failed to create venv`，说明该机器缺 Python（见"已知限制"）

## 三、发布到 GitHub Release

1. 仓库页 → **Releases** → **Draft a new release**
2. **Choose a tag** 填 `v0.2.0` → **Create new tag**（每次发版版本号递增，并把 `.iss` 里 `MyAppVersion` 同步改掉）
3. 标题：`v0.2.0 · 首个安装版`
4. 正文：写清"需要 Windows 10/11 + Python 3.10+；首次启动会自动装依赖"
5. **Attach binaries** 上传 `YuKeTangHelper-Setup-0.2.0.exe`
6. **Publish release**

之后 Releases 页就有一个可下载的 Setup.exe；用户"点一下（下载）+ 双击（安装）"即可。

## 四、用户侧体验与已知限制

- **SmartScreen 提示**：未签名的 exe 首次运行会弹"Windows 已保护你的电脑"，用户点 **更多信息 → 仍要运行** 即可。想彻底消除需要代码签名证书（个人项目一般先不买）。
- **Python 依赖**：安装包不带 Python。干净机器若没有 Python 3.10+，首次启动会在控制台报错并提示安装。若要"完全零依赖"，需要把 Python 嵌入包一起打进安装包（体积 +30MB，且 `.iss` 要改成用内嵌解释器建 venv），属于下一阶段工作。
- **浏览器**：自动使用本机 Edge/Chrome；都没有才需要 `python -m playwright install chromium`。
- **代理/慢网**：`pip` 走官方源在部分校园网很慢，可在 `启动.bat` 里给 pip 加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

## 五、替代方案（不想用 Inno Setup 时）

- 只做绿色版：把项目文件夹压成 zip 传到 Release，用户在 Release 正文里按"下载 ZIP → 解压 → 双击 启动.bat"操作；
- 或提供 `install.ps1` 一行安装：`irm https://github.com/Liang-zuoxian/YuKeTang-Helper/releases/latest/download/install.ps1 | iex`。

两种都不需要 Inno Setup，但用户要多点几下，体验不如 Setup.exe。
