# OsuAudioCheck

本地桌面音频小工具：检查音频是否**疑似升频**、按规则检查是否**合规**、把音频转换成合规的 **MP3 / Ogg Vorbis**，并提供 **音频下载工具(beta)** 将网易云音乐的单曲 / 歌单下载到本地并内置预览。检查与转换都在本机完成，不联网、不上传；只有音频下载工具会访问网易云音乐接口。

界面基于 Python 标准库 `tkinter` / `ttk`，不引入第三方 UI 依赖。

## 功能

- **升频检查**：通过频谱分析找出有效带宽截止点，提示是否疑似由 44.1 kHz 或 48 kHz 升频而来，并绘制频谱图。
- **RC 合规检查**：逐项检查 5 条规则并给出总结论（合规 / 不合规 / 待确认）及依据。
- **音频转换**：转换为 MP3 或 Ogg Vorbis，自动选择规则允许范围内尽可能高的质量；转换后自动复测，只有通过全部规则的成品才会放入输出目录，原始文件不会被修改或覆盖。
- **拖放添加**：支持把音频文件（或包含音频的文件夹）从资源管理器直接拖入“文件列表”区域；拖动经过时列表区域的背景与边框会变色并显示“松开以添加音频”提示，松开即加入列表，非音频文件会被忽略。
- **BPM 检测**：内置的纯 Python 版 BPM 检测（移植自 [TimingAnalyz](https://github.com/Coosu/TimingAnalyz) 的 C# 算法，不调用外部 exe），保留 top 5 分组（tempo + count）输出；在第四个“BPM 检测(beta)”页签中，通过页签右上角的“BPM 检测”按钮手动触发，分析期间分组列显示“分析中… / Analyzing...”，完成后显示结果并高亮 samples 数最高的分组；每行第三列提供“详情”按钮，点击后弹出 offset 列表，第一条为起始 BPM（`0` + 初始 BPM），之后按时间顺序列出每个 BPM 变化点的 offset（整数毫秒，不含单位）与对应 BPM；分析出错时会在窗口右下角弹出提示框说明原因。
- **音频下载工具(beta)**：点击工具栏右端的淡粉色渐变按钮 **音频下载工具(beta)** 进入独立下载页（点击“返回”回到主界面，文件列表状态保持不变，下载任务继续在后台运行）。支持网易云音乐单曲与歌单分享链接 / 分享文案 / `163cn.tv` 短链，仅保留网易云音乐（不支持 QQ 音乐）；歌单固定使用模式 2 多线程下载，依次解析歌单曲目并通过 eapi 接口获取所选音质的链接，写入指定的保存文件夹（目录会被记住）。下载页提供 8 档音质选择：标准 / 较高 / 极高 / 无损 / Hi-Res（默认）/ 高清环绕声 / 沉浸环绕声 / 超清母带。可选填写 Cookie（仅本次运行使用、不落盘，支持 `MUSIC_U` 等会员 / 无损凭据），匿名访问遇到版权或会员限制时会标记失败 / 跳过；接口返回试听片段时标记为“试听片段”。下载支持取消、失败重试与 `.part` 临时文件原子写入，重名自动加序号；下载完成的本地音频可在下载页选中后用 **播放 / 暂停 / 重播** 图标按钮（或双击）内置轻量试听（FFmpeg 解码为临时 WAV + Windows `winsound` 异步播放，暂停后从原位置切片续播），并支持 **拖拽进度条** 定位 / 续播与 **音量调节**（0–100%，默认 100%，对当前与后续预览生效，音量与切片按当前偏移实时重算）；退出时自动清理临时文件。下载列表的序号 / 歌曲 / 歌手 / 状态 / 进度列与表头居中显示，支持右键菜单：**查看音频信息**（歌曲 / 歌手 / 专辑 / 音质 / 路径 / 格式 / 采样率 / 码率 / 时长 / 大小）与 **在资源管理器中打开**（定位到本地文件）。分享链接、保存到与 Cookie 三个输入框均支持右键菜单（剪切 / 复制 / 粘贴 / 全选，按选区与剪贴板状态动态启用）。
- **来源记录**：本工具转出的文件会附带 `<文件名>.provenance.json`（含 SHA-256、源规格、转换参数），用于低码率兜底规则判定。
- **多语言界面**：简体中文 / 繁體中文 / English / Русский，可在窗口右上角切换（下载页同样适配）。
- **外观与体验**：浅色 / 深色主题一键切换（初始跟随系统）、高分屏 DPI 适配、后台线程处理保持界面响应、自定义应用图标。
- **跨会话记忆**：音频文件列表、界面语言选择与音频下载保存目录会自动保存，重新打开后恢复；Cookie 不会保存。

<img width="1392" height="924" alt="image" src="https://github.com/user-attachments/assets/f761a2f1-3086-458b-8178-5d5c270625b7" />
<img width="1384" height="392" alt="image" src="https://github.com/user-attachments/assets/c6285ab1-c5fe-40ea-940c-e2596d36767f" />
<img width="1378" height="375" alt="image" src="https://github.com/user-attachments/assets/698d21fd-29e8-40da-83e3-a2f6b70c9852" />


## 安装（Windows 安装包）

普通用户直接使用安装包即可，**无需安装 Python 或 FFmpeg**。

👇

[![Download Setup](https://img.shields.io/badge/Download-v0.0.3-blue)](https://github.com/YeLing11111/osu-audio-check-tool/releases/download/v0.0.3/OsuAudioCheck-Setup-0.0.3.exe)
1. 从 GitHub Releases 下载 `OsuAudioCheck-Setup-0.0.3.exe`（或最新版本）。
2. 双击运行安装包。如果 Windows SmartScreen 提示“Windows 已保护你的电脑”，点击“更多信息”→“仍要运行”（安装包目前未做代码签名）。
3. 按安装向导操作：
   - 选择安装模式：默认“仅为我安装”，不需要管理员权限；如需安装到公共目录，可选择“为所有用户安装”。
   - 在“选择目标位置”页面可以点击“浏览”或直接修改安装目录。默认是 `%LOCALAPPDATA%\Programs\OsuAudioCheck`，也可以改成例如 `D:\Apps\OsuAudioCheck`。如果所选目录没有写入权限，向导会提示更换目录。
   - 默认创建开始菜单快捷方式，可勾选是否创建桌面快捷方式。
4. 点击“安装”，完成后可勾选“立即运行 OsuAudioCheck”。
5. 以后双击桌面快捷方式，或从开始菜单启动 **OsuAudioCheck** 即可。

安装包已内置 Python 运行时、numpy、tkinterdnd2（含 tkdnd 拖放库）、requests、pycryptodome、`ffmpeg.exe`、`ffprobe.exe` 与图标资源，目标电脑无需安装 Python、FFmpeg，也无需配置 `PATH`。

- **静默安装 / 指定目录（可选）**：

  ```powershell
  OsuAudioCheck-Setup-0.0.3.exe /VERYSILENT /DIR="D:\Apps\OsuAudioCheck"
  ```

- **卸载**：在 Windows“设置 → 应用 → 已安装的应用”中找到 OsuAudioCheck 卸载，或从开始菜单卸载。卸载会删除安装目录与快捷方式，但默认保留 `%APPDATA%\AudioCheckTool` 中的文件列表与语言设置；如需彻底清理请手动删除该目录。

### 免安装版（dist 目录）

构建时也会在 `dist\` 生成免安装版：

```text
dist\
├── OsuAudioCheck.exe
├── bin\ffmpeg.exe
├── bin\ffprobe.exe
└── assets\app.ico / app.png
```

将 `OsuAudioCheck.exe` 连同同目录的 `bin\`、`assets\` 一起复制到任意位置，双击 `OsuAudioCheck.exe` 即可运行（不要只单独复制 exe）。

## 开发者构建（build.ps1）

需要 Windows、Python 3.11+、[Inno Setup 6](https://jrsoftware.org/isinfo.php)，以及一份包含 `ffmpeg.exe` / `ffprobe.exe` 的 FFmpeg 目录。

1. 安装 Inno Setup 6（仅打包机器需要）：

   ```powershell
   winget install --id JRSoftware.InnoSetup -e
   ```

2. 在项目根目录（能看到 `build.ps1` 的目录）运行：

   ```powershell
   .\build.ps1 -FfmpegDir "E:\tools\ffmpeg\bin" -Version "0.0.3"
   ```

   - 脚本会自动安装 `requirements.txt` 依赖与 PyInstaller，然后用 PyInstaller 生成 `dist\OsuAudioCheck.exe` 并复制 `bin\`、`assets\`，最后调用 Inno Setup 生成 `dist\OsuAudioCheck-Setup-0.0.3.exe`。
   - `-FfmpegDir` 必须指向包含 `ffmpeg.exe` 和 `ffprobe.exe` 的目录（不是压缩包或上一级目录）。
   - `-Version` 指定安装包版本号（默认 `0.0.3`）。
   - `-Python` 指定使用的 Python（默认优先 `.venv\Scripts\python.exe`，否则用 `py`）。
   - `-InnoSetup` 指定 `ISCC.exe` 路径（默认自动查找常见安装位置和 `PATH`）。
   - `-SkipInstaller` 只生成免安装版 exe，不生成安装包。
   - 如果 PowerShell 提示“在此系统上禁止运行脚本”，改用：

     ```powershell
     powershell -ExecutionPolicy Bypass -File .\build.ps1 -FfmpegDir "E:\tools\ffmpeg\bin"
     ```

常见问题：

- `找不到 ...\ffmpeg.exe`：检查 `-FfmpegDir` 是否指向解压后的 `bin` 目录。
- 找不到 `ISCC.exe`：先执行 `winget install --id JRSoftware.InnoSetup -e`，或通过 `-InnoSetup` 指定路径。
- 构建失败：确认当前 Python 环境依赖已安装，必要时删除 `build\`、`dist\` 后重试。


## 环境要求

- Python 3.11 及以上（Windows 建议使用 python.org 安装包，自带 Tkinter）
- [NumPy](https://numpy.org/)、[tkinterdnd2](https://pypi.org/project/tkinterdnd2/)（拖放支持）、[requests](https://pypi.org/project/requests/) 与 [pycryptodome](https://pypi.org/project/pycryptodome/)（音频下载工具的网易云接口与加密；`pip install -r requirements.txt` 会一并安装）
- FFmpeg / ffprobe，且包含 `libmp3lame` 与 `libvorbis` 编码器

### FFmpeg 定位顺序

程序按以下顺序查找 `ffmpeg` 与 `ffprobe`：

1. 环境变量 `AUDIO_TOOL_FFMPEG_DIR` 指定的目录（两者放在同一目录）。
2. 程序所在目录下的 `bin/`（PyInstaller 打包后为 `sys._MEIPASS/bin/`）。
3. 系统 `PATH`。

启动时会检查编码器是否齐全；若环境异常，状态栏会显示红色“● 环境异常”，并在启动时提示缺失项。

## 安装与运行

```bash
pip install -r requirements.txt
python app.py
```

Windows 上如果 `python` 指向较旧版本，可用 `py app.py`。

Linux 如缺少 Tkinter，可先安装：`sudo apt install python3-tk`（不同发行版包名略有差异）。

## 使用方式

顶部工具栏下方是一份共享文件列表，四个页签展示同一批选中文件的结果：

1. **添加音频**：点击“添加音频”多选文件、“添加音频文件夹”递归扫描，或把音频文件/文件夹从程序外部拖入“文件列表”区域（拖动悬停时区域会变色并显示松开提示，松开后加入列表）。支持 `.mp3 .ogg .oga .flac .wav .m4a .aac .opus .wma .aiff .aif .alac .ape .wv .tta .mka`。
2. **检查**：在文件列表中选中文件后点击“检查”，运行升频检查与规则检查。
   - **升频检查** 页签：查看声明规格、实测带宽、判定结论和频谱图。
   - **RC检查** 页签：查看 5 条规则明细与总结论。
3. **音频转换**：切到 **音频转换** 页签，选中文件会出现在列表中：
   - 输出文件夹留空时，输出到每个源文件旁的 `converted/` 目录；也可指定统一输出目录。
   - 选择目标格式（MP3 / Ogg Vorbis）与采样率、码率（默认“自动”）。
   - 点击“开始转换”，结果与输出路径会逐行显示。
4. **BPM 检测(beta)**：在文件列表中选中音频，切到 **BPM 检测(beta)** 页签后点击页签内的 **BPM 检测** 按钮手动触发；结果显示在该页签中，页签包含 **文件 / 分组 / offset详情** 三列，保留原算法的 top 5 分组（tempo + count），并高亮样本数（samples）最高的 BPM 分组。点击每行的 **详情** 按钮可打开该文件的 offset 列表弹窗（Offset / BPM 两列）：第一条记录为起始 BPM（offset 为 `0`），之后按时间顺序记录每次 BPM 变化点的 offset 与对应 BPM；offset 为整数毫秒纯数字（例如 `14158`、`138631`，不带单位）。分析中、分析失败或无结果时该按钮处于禁用状态；弹窗支持关闭按钮与 `Esc` 关闭，并适配当前语言与主题。该功能由 `bpm.py` 内置实现（使用 numpy 与自带的 ffmpeg 解码），无需额外安装外部工具。
5. 工具栏的 **刷新** 会移除已丢失的文件并更新仍存在文件的信息；**删除** 仅从列表移除（不删除磁盘文件），会先弹窗确认；**清空** 清空列表。
6. **音频下载工具(beta)**：点击工具栏右端的淡粉色渐变按钮进入下载页；粘贴网易云音乐单曲 / 歌单分享链接或整段分享文案（支持 `163cn.tv` 短链），选择保存文件夹（会记住上次目录），在“下载音质”下拉框选择 8 档音质之一（默认第 5 项 Hi-Res），可选填写 Cookie（仅本次运行使用、不落盘），点击 **开始下载**。下载列表逐首显示状态与进度，可随时 **取消下载**；完成后选中歌曲，用列表上方右侧的 **播放 / 暂停 / 重播** 图标按钮（或双击）即可内置试听：暂停后再次点击播放会从暂停位置继续，重播从头开始；预览区提供可拖拽的 **播放进度条**（显示 `当前 / 总时长`，播放或暂停中均可点击 / 拖动定位，拖到末尾即停止）与 **音量滑条**（0–100%，默认 100%，在播放中调整会从当前位置立即按新音量续播）。分享链接、保存到、Cookie 三个输入框内右键可呼出 **剪切 / 复制 / 粘贴 / 全选** 菜单。下载列表各列（序号 / 歌曲 / 歌手 / 状态 / 进度）与表头居中显示；在下载列表中右键歌曲，可 **查看音频信息** 或在 **资源管理器中打开** 并定位到已下载文件。歌单固定使用模式 2 多线程下载；试听片段会在状态列标注“试听片段”并提示填写 Cookie 获取完整版。点击 **返回** 回到主界面，文件列表与正在进行的下载任务不受影响。

## 合规规则

| 规则 | 要求 |
| --- | --- |
| FORMAT | 必须是 `.mp3`（实际编码 `mp3`）或 `.ogg`（实际编码 `vorbis`） |
| BITRATE_MAX | MP3 平均码率 ≤ 192 kbps；Ogg Vorbis ≤ 208 kbps |
| SAMPLE_RATE_MAX | 采样率 ≤ 48 kHz |
| BITRATE_MIN_OR_HIGHEST_SOURCE | 存在更高质量源时平均码率 ≥ 128 kbps；低于 128 kbps 仅允许在确认源文件本身已是可获得的最高质量源时成立 |
| NO_UP_ENCODING | 依据升频检查结果：未发现升频即通过，疑似升频（高度疑似 44.1 kHz 或更低规格升频 / 疑似 48 kHz 升频）即未通过，无法确定则待确认 |

每条规则的详细判定语义见 [`tech_spec.md`](tech_spec.md) 第 6 节。

## 数据与配置位置

| 内容 | Windows | 其他平台 |
| --- | --- | --- |
| 文件列表（`files.json`） | `%APPDATA%\AudioCheckTool\files.json` | `~/.audio_check_tool/files.json` |
| 界面设置（`settings.json`，保存语言与下载目录） | `%APPDATA%\AudioCheckTool\settings.json` | `~/.audio_check_tool/settings.json` |

- `files.json`：规范化绝对路径的 JSON 数组；列表变化时立即写入并原子替换。
- `settings.json`：形如 `{"lang": "zh-CN", "download_dir": "D:\\Music"}`，切换语言或开始 / 选择下载目录时立即写入（保留其他键）；配置缺失或非法时回退简体中文。
- 音频下载 Cookie 仅保存在当前运行内存中，不会写入任何配置文件。
- 检查结果、输出路径、质量档位、主题等不会持久化。

## 项目结构

```text
.
├── app.py            # Tkinter 界面、多语言切换、线程调度与配置持久化
├── bpm.py            # TimingAnalyz的bpm检测功能
├── analyzer.py       # ffprobe 探测、平均码率测量、频谱分析与升频判定
├── compliance.py     # 5 条合规规则与来源记录读取
├── converter.py      # 受规则约束的 MP3 / Ogg Vorbis 转换与来源记录写入
├── netease.py        # 网易云音乐链接解析、weapi/eapi 接口与音频下载（无 Tkinter 依赖）
├── audio_preview.py  # 已下载音频的内置轻量预览（FFmpeg 解码 + winsound）
├── i18n.py           # 简体中文 / 繁體中文 / English / Русский 文案
├── build.ps1         # 一键构建免安装 exe 与 Windows 安装包
├── installer/        # Inno Setup 安装包脚本与中文语言文件
├── assets/
│   ├── app.ico       # 多尺寸窗口/任务栏图标
│   └── app.png       # 256×256 PNG 图标（非 Windows 回退）
├── tests/            # pytest 测试（开发依赖，非运行时依赖）
├── requirements.txt  # 运行时依赖（numpy、tkinterdnd2、requests、pycryptodome）
├── tech_spec.md      # 完整技术规格
└── README.md
```

## 运行测试

```bash
pip install pytest
python -m pytest -q
```

部分测试依赖本机可用的 FFmpeg 及所需编码器；若检测不到环境，相关用例会自动跳过。


## 说明与限制

- 本工具只做本地离线处理，除 **音频下载工具(beta)** 外不联网；不提供 QQ 音乐下载、下载前在线试听、标签编辑、封面嵌入、下载任务暂停/断点续传等功能。内置预览仅支持已下载完成的本地音频（Windows 使用 `winsound` 异步播放，暂停 / 拖动进度后通过临时切片从目标位置续播，音量通过重写切片按比例缩放 PCM 实现；非 Windows 平台会提示不支持）。
- 升频结论只是基于频谱证据的提示，真实高解析录音也可能因录制设备限制而缺少高频。
- 来源记录是本工具的辅助凭证，并非防篡改审计。
- 转换会保留文本元数据并丢弃封面。
- Windows exe 打包见“打包成 exe（单文件 onefile，内置 FFmpeg）”一节。

更完整的需求、判定语义与界面规格见 [`tech_spec.md`](tech_spec.md)。
