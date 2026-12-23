# OsuAudioCheck

本地桌面音频小工具：检查音频是否**疑似升频**、按规则检查是否**合规**，并把音频转换成合规的 **MP3 / Ogg Vorbis**。所有处理都在本机完成，不联网、不上传。

界面基于 Python 标准库 `tkinter` / `ttk`，不引入第三方 UI 依赖。

## 功能

- **升频检查**：通过频谱分析找出有效带宽截止点，提示是否疑似由 44.1 kHz 或 48 kHz 升频而来，并绘制频谱图。
- **RC 合规检查**：逐项检查 5 条规则并给出总结论（合规 / 不合规 / 待确认）及依据。
- **音频转换**：转换为 MP3 或 Ogg Vorbis，自动选择规则允许范围内尽可能高的质量；转换后自动复测，只有通过全部规则的成品才会放入输出目录，原始文件不会被修改或覆盖。
- **BPM 检测**：内置的纯 Python 版 BPM 检测（移植自 [TimingAnalyz](https://github.com/Coosu/TimingAnalyz) 的 C# 算法，不调用外部 exe），保留 top 5 分组（tempo + count）输出；在第四个“BPM 检测”页签中，通过页签右上角的“BPM 检测”按钮手动触发，分析期间分组列显示“分析中… / Analyzing...”，完成后显示结果并高亮 samples 数最高的分组；每行第三列提供“详情”按钮，点击后弹出 offset 列表，第一条为起始 BPM（`0` + 初始 BPM），之后按时间顺序列出每个 BPM 变化点的 offset（整数毫秒，不含单位）与对应 BPM；分析出错时会在窗口右下角弹出提示框说明原因。
- **来源记录**：本工具转出的文件会附带 `<文件名>.provenance.json`（含 SHA-256、源规格、转换参数），用于后续核验“不得向上编码”和低码率兜底。
- **多语言界面**：简体中文 / 繁體中文 / English / Русский，可在窗口右上角切换。
- **外观与体验**：浅色 / 深色主题一键切换（初始跟随系统）、高分屏 DPI 适配、后台线程处理保持界面响应、自定义应用图标。
- **跨会话记忆**：音频文件列表与界面语言选择会自动保存，重新打开后恢复。

<img width="1392" height="924" alt="image" src="https://github.com/user-attachments/assets/f761a2f1-3086-458b-8178-5d5c270625b7" />
<img width="1384" height="392" alt="image" src="https://github.com/user-attachments/assets/c6285ab1-c5fe-40ea-940c-e2596d36767f" />
<img width="1378" height="375" alt="image" src="https://github.com/user-attachments/assets/698d21fd-29e8-40da-83e3-a2f6b70c9852" />


## 安装（内置 FFmpeg）

运行 `build.ps1`（PowerShell）：

<img width="165" height="32" alt="image" src="https://github.com/user-attachments/assets/c3e5207f-d1ad-4207-aa3d-7a461190f475" />

```powershell
# 假设 PyInstaller 已装好（脚本会自动补装），FFmpeg 目录中应含 ffmpeg.exe 和 ffprobe.exe
.\build.ps1 -FfmpegDir "E:\path\to\ffmpeg\bin"
```

说明：

- 脚本会创建项目根目录下的 `bin\`，把 `ffmpeg.exe` / `ffprobe.exe` 复制进去，并用 PyInstaller 打成**单文件**（`--windowed` 无控制台窗口），输出在 `dist\OsuAudioCheck.exe`。
- exe 会带上 `assets\app.ico`（作为窗口图标），且 `bin\` 与 `assets\` 也会复制到 `dist\`（exe 同目录），供程序定位 FFmpeg 与加载资源。
- 运行 `dist\OsuAudioCheck.exe` 即可；无需手动设置 `PATH`，程序会从 exe 同目录的 `bin\` 定位 FFmpeg。
- `build.ps1` 默认使用 `.venv\Scripts\python.exe`（若不存在则用系统 `py`）；如需指定 python，用 `-Python <路径>`。

## 使用打包后的 exe

构建完成后，在 `dist\` 里运行exe即可：

<img width="621" height="113" alt="image" src="https://github.com/user-attachments/assets/bf8920bd-4f77-4ef4-afa3-5199c76b248f" />


```text
OsuAudioCheck.exe
bin\ffmpeg.exe
bin\ffprobe.exe
assets\app.ico
assets\app.png
```

- 无需安装 Python 或任何 pip 包。
- 程序会从 exe 同目录的 `bin\` 定位 FFmpeg/ffprobe；`assets\` 用于设置窗口图标（`_set_window_icon()`）。
- 音频文件列表与界面语言仍按原规则持久化（见“数据与配置位置”一节）：Windows 下存于 `%APPDATA%\AudioCheckTool\files.json` 与 `settings.json`。


## 环境要求

- Python 3.11 及以上（Windows 建议使用 python.org 安装包，自带 Tkinter）
- [NumPy](https://numpy.org/)（唯一的运行时 pip 依赖）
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

1. **添加音频**：点击“添加音频”多选文件，或“添加音频文件夹”递归扫描常见音频格式。支持 `.mp3 .ogg .oga .flac .wav .m4a .aac .opus .wma .aiff .aif .alac .ape .wv .tta .mka`。
2. **检查**：在文件列表中选中文件后点击“检查”，运行升频检查与规则检查。
   - **升频检查** 页签：查看声明规格、实测带宽、判定结论和频谱图。
   - **RC检查** 页签：查看 5 条规则明细与总结论。
3. **音频转换**：切到 **音频转换** 页签，选中文件会出现在列表中：
   - 输出文件夹留空时，输出到每个源文件旁的 `converted/` 目录；也可指定统一输出目录。
   - 选择目标格式（MP3 / Ogg Vorbis）与采样率、码率（默认“自动”）。
   - 点击“开始转换”，结果与输出路径会逐行显示。
4. **BPM 检测**：在文件列表中选中音频，切到 **BPM 检测** 页签后点击页签内的 **BPM 检测** 按钮手动触发；结果显示在该页签中，页签包含 **文件 / 分组 / offset详情** 三列，保留原算法的 top 5 分组（tempo + count），并高亮样本数（samples）最高的 BPM 分组。点击每行的 **详情** 按钮可打开该文件的 offset 列表弹窗（Offset / BPM 两列）：第一条记录为起始 BPM（offset 为 `0`），之后按时间顺序记录每次 BPM 变化点的 offset 与对应 BPM；offset 为整数毫秒纯数字（例如 `14158`、`138631`，不带单位）。分析中、分析失败或无结果时该按钮处于禁用状态；弹窗支持关闭按钮与 `Esc` 关闭，并适配当前语言与主题。该功能由 `bpm.py` 内置实现（使用 numpy 与自带的 ffmpeg 解码），无需额外安装外部工具。
5. 工具栏的 **刷新** 会移除已丢失的文件并更新仍存在文件的信息；**删除** 仅从列表移除（不删除磁盘文件），会先弹窗确认；**清空** 清空列表。

## 合规规则

| 规则 | 要求 |
| --- | --- |
| FORMAT | 必须是 `.mp3`（实际编码 `mp3`）或 `.ogg`（实际编码 `vorbis`） |
| BITRATE_MAX | MP3 平均码率 ≤ 192 kbps；Ogg Vorbis ≤ 208 kbps |
| SAMPLE_RATE_MAX | 采样率 ≤ 48 kHz |
| BITRATE_MIN_OR_HIGHEST_SOURCE | 存在更高质量源时平均码率 ≥ 128 kbps；低于 128 kbps 仅允许在确认源文件本身已是可获得的最高质量源时成立 |
| NO_UP_ENCODING | 不得从较低采样率或有损源的较低码率向上编码（依赖有效来源记录） |

每条规则的详细判定语义见 [`tech_spec.md`](tech_spec.md) 第 6 节。

## 数据与配置位置

| 内容 | Windows | 其他平台 |
| --- | --- | --- |
| 文件列表（`files.json`） | `%APPDATA%\AudioCheckTool\files.json` | `~/.audio_check_tool/files.json` |
| 界面设置（`settings.json`，保存语言） | `%APPDATA%\AudioCheckTool\settings.json` | `~/.audio_check_tool/settings.json` |

- `files.json`：规范化绝对路径的 JSON 数组；列表变化时立即写入并原子替换。
- `settings.json`：形如 `{"lang": "zh-CN"}`，切换语言时立即写入；配置缺失或非法时回退简体中文。
- 检查结果、输出路径、质量档位、主题等不会持久化。

## 项目结构

```text
.
├── app.py            # Tkinter 界面、多语言切换、线程调度与配置持久化
├── bpm.py            # TimingAnalyz的bpm检测功能
├── analyzer.py       # ffprobe 探测、平均码率测量、频谱分析与升频判定
├── compliance.py     # 5 条合规规则与来源记录读取
├── converter.py      # 受规则约束的 MP3 / Ogg Vorbis 转换与来源记录写入
├── i18n.py           # 简体中文 / 繁體中文 / English / Русский 文案
├── assets/
│   ├── app.ico       # 多尺寸窗口/任务栏图标
│   └── app.png       # 256×256 PNG 图标（非 Windows 回退）
├── tests/            # pytest 测试（开发依赖，非运行时依赖）
├── requirements.txt  # 运行时依赖（numpy）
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

- 本工具只做离线本地处理，不提供在线下载、播放器、标签编辑、封面嵌入、任务暂停/取消/断点续转等功能。
- 升频结论只是基于频谱证据的提示，真实高解析录音也可能因录制设备限制而缺少高频。
- 来源记录是本工具的辅助凭证，并非防篡改审计。
- 转换会保留文本元数据并丢弃封面。
- Windows exe 打包见“打包成 exe（单文件 onefile，内置 FFmpeg）”一节。

更完整的需求、判定语义与界面规格见 [`tech_spec.md`](tech_spec.md)。
