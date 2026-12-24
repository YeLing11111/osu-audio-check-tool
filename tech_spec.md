# 音频升频检查与合规转换工具 — 技术规格

- 文档版本：1.0（已确认，可直接据此实现）
- 日期：2026-12-22
- 适用读者：后续负责实现的 Agent / 开发者
- 文档地位：本文档是唯一需求与设计依据，取代此前对话中的所有早期方案。实现时若发现歧义，优先遵守本文档；需要变更时先更新本文档。

---

## 0. 一页摘要

做一个**单窗口本地桌面小工具**，主要解决三件事：

1. 检查音频是否疑似由较低采样率升频而来（“假高音质”）。
2. 按给定规则检查音频文件是否合规。
3. 把本地音频自动转成**合规的 MP3 或 Ogg Vorbis**，输出目录可修改。

另提供 **音频下载工具(beta)**：解析网易云音乐单曲 / 歌单分享链接（固定模式 2 多线程），下载音频到指定文件夹，并对已下载的本地音频提供内置轻量预览。

技术栈：**Python 3.11+、Tkinter/ttk、NumPy、tkinterdnd2、requests、pycryptodome、FFmpeg/ffprobe**。运行时第三方 Python 依赖为 NumPy、tkinterdnd2（外部文件拖放）、requests 与 pycryptodome（网易云接口与加密）。不做插件系统、不做数据库、不做前后端分离；不打包 Node 运行时，网易云接口与加密逻辑以纯 Python 实现。

目标源码结构（源码文件 + 测试）。下文的 `audio-tool/` 表示项目根目录；如果工作区为空，直接以工作区根目录作为 `audio-tool/`，不必再套一层子目录：

```text
audio-tool/
  app.py           # Tkinter 界面：升频检查 / 规则检查 / 转换 / BPM 检测 / 音频下载工具
  analyzer.py      # ffprobe 探测、平均码率测量、频谱与升频判定
  compliance.py    # 5 条规则检查 + 来源记录读取，输出 通过/不通过/待确认
  converter.py     # 受规则约束的 MP3/Ogg Vorbis 转换、自动复测、来源记录
  netease.py       # 网易云链接解析、weapi/eapi 接口与音频下载（无 Tkinter 依赖）
  audio_preview.py # 已下载音频的内置轻量预览（FFmpeg 解码 + winsound）
  requirements.txt
  tests/           # pytest（开发依赖，非运行时依赖）
```

---

## 1. 目标与范围

### 1.1 v1 必须实现

- 添加本地音频文件或文件夹（不联网、不下载）。
- 升频检查：显示声明规格、实测有效带宽、判定和频谱预览。
- 规则检查：对每个文件逐项输出 5 条规则的 通过/不通过/待确认 及依据，并给出总结论。
- 格式转换：源文件 → MP3 或 Ogg Vorbis，自动选择规则允许范围内尽可能高的质量，转换后自动复测。
- 输出路径可修改；留空时默认输出到源文件旁的 `converted/`。
- 本工具转出的文件生成来源记录，用于低码率兜底判断。
- 批量处理时界面保持响应；单个文件失败不影响其他文件。

### 1.2 明确不做

- 网易云音乐以外的在线音乐来源（如 QQ 音乐）下载、账号登录流程、下载前在线试听；仅提供网易云音乐单曲 / 歌单下载（beta，见 9.5）。
- 播放器、播放进度、实时麦克风频谱、本地音乐库管理；仅对已下载完成的音频提供内置“播放 / 暂停 / 重播”轻量预览。
- 数据库、媒体库管理、撤销/重做、任务暂停/恢复、取消按钮、断点续转。
- 位深造假检查（如 24bit 填充）、有损转无损鉴别、响度归一化、变速变调、剪辑。
- 标签编辑、封面嵌入或复制（转换时保留文本元数据并丢弃封面）。
- 手动为外部文件指定源文件（只自动读取同名来源记录）。
- 记住上次输出路径或任何持久化设置（输出路径、质量档位、主题等设置不持久化；**音频文件列表**与**界面语言选择**例外，会持久化以便退出重进后仍在，见 9.4）。
- 第三方插件、命令行接口、安装包自动更新。

---

## 2. 技术栈与外部依赖

| 项 | 要求 |
|---|---|
| Python | 3.11 及以上 |
| 界面 | 标准库 `tkinter` + `ttk`（`ttk.Notebook`、`ttk.Treeview` 等） |
| 数值计算 | `numpy` |
| 文件拖放 | `tkinterdnd2`（内置 tkdnd 库，支持从程序外部拖入文件；打包时由 PyInstaller hook 收集对应平台的 tkdnd 文件） |
| 音频下载 | `requests`（HTTP 请求）、`pycryptodome`（weapi/eapi 的 AES/RSA 加密） |
| 媒体工具 | 外部进程 `ffmpeg`、`ffprobe`，需要 `libmp3lame` 和 `libvorbis` 编码器；内置预览复用 `ffmpeg` 解码临时 WAV，播放使用 Windows 标准库 `winsound` |
| 测试 | `pytest`，仅开发依赖 |
| 平台 | Windows 优先，代码尽量跨平台；路径一律用 `pathlib.Path` |

### 2.1 定位 FFmpeg

按以下顺序查找 `ffmpeg` / `ffprobe`（两者同目录）：

1. 环境变量 `AUDIO_TOOL_FFMPEG_DIR` 指定的目录（若设置）。
2. 随程序打包的 `bin/` 目录：普通运行时为源码/可执行文件所在目录的 `bin/`；PyInstaller onefile 时为 `sys._MEIPASS/bin/`。
3. 系统 `PATH`。

启动时执行 `ffmpeg -hide_banner -version` 和 `ffmpeg -hide_banner -encoders`，确认存在 `libmp3lame` 与 `libvorbis`。缺失时弹出明确提示，并禁用依赖它的操作；分析/检查页仍可打开，但不能处理文件。

### 2.2 子进程规则

- 所有 FFmpeg / ffprobe 调用一律使用参数列表，`shell=False`。
- 加 `-nostdin -hide_banner`；正常路径用 `-loglevel error`；读取 stdout 数据时不要混入日志，日志走 stderr。
- Windows 下用 `subprocess.CREATE_NO_WINDOW` 避免弹出黑框。
- 不假设文件名是 ASCII；参数直接传 `str(path)`，捕获的字节输出按 UTF-8 解码，`errors="replace"`。

---

## 3. 模块职责与代码结构

```text
audio-tool/
  app.py                 # 仅界面与线程调度；不写 FFmpeg 细节
  analyzer.py            # MediaInfo、平均码率测量、升频/频谱分析
  compliance.py          # RuleId/RuleStatus、check_file()、来源记录读取
  converter.py           # TargetFormat、convert_one()、编码策略、来源记录写入
  netease.py             # 网易云链接解析、weapi/eapi 请求、下载与文件命名
  audio_preview.py       # FFmpeg 解码临时 WAV、winsound 异步播放与清理
  requirements.txt       # numpy、tkinterdnd2、requests、pycryptodome
  tests/
    conftest.py          # 生成测试音频的 fixture，定位 ffmpeg 并跳过缺失环境
    test_analyzer.py
    test_compliance.py
    test_converter.py
    test_netease.py
    test_audio_preview.py
```

依赖方向：`app.py` → `converter.py` / `compliance.py` / `analyzer.py` / `netease.py` / `audio_preview.py`；`converter.py` → `compliance.py`、`analyzer.py`、`provenance`（可放在 `converter.py` 或单独小模块）；`compliance.py` → `analyzer.py`；`audio_preview.py` → `analyzer.py`；`netease.py` 与 `audio_preview.py` 不依赖 Tkinter。`analyzer.py` 不依赖其他业务模块。不要为这些文件再拆分层、抽象工厂或插件框架。

建议的数据类型与函数签名（名称可微调，语义不可变）：

```python
# analyzer.py
@dataclass(frozen=True)
class MediaInfo:
    path: Path
    size_bytes: int
    duration_sec: float
    container: str              # ffprobe format_name，如 "mp3"、"ogg"、"flac"
    codec: str                  # 音频流 codec_name，如 "mp3"、"vorbis"、"flac"
    sample_rate: int
    channels: int
    bit_depth: int | None       # bits_per_raw_sample 或 bits_per_sample；未知为 None
    lossless: bool
    avg_bitrate_kbps: float     # 实际音频平均码率，保留 1 位显示
    avg_bitrate_kbps_int: int   # 按 5.2 规则取整后的整数，用于规则比较

class UpsampleVerdict(str, Enum):
    STANDARD_RATE = "STANDARD_RATE"
    SUSPECTED_44_OR_LOWER = "SUSPECTED_44_OR_LOWER"
    SUSPECTED_48 = "SUSPECTED_48"
    NO_EVIDENCE = "NO_EVIDENCE"
    UNCERTAIN = "UNCERTAIN"

@dataclass
class SpectrumResult:
    cutoff_khz: float | None    # 无法分析时为 None
    verdict: UpsampleVerdict
    summary: str                # 界面显示的一句话结论
    freq_hz: np.ndarray         # 下采样后的频谱曲线，供 Canvas 画图
    level_db: np.ndarray        # 相对峰值 dB，范围 <= 0
    analyzed_seconds: float

def probe_media(path: Path) -> MediaInfo
def measure_avg_bitrate_kbps(path: Path, duration_sec: float) -> float
def sha256_file(path: Path) -> str
def analyze_upsampling(path: Path, info: MediaInfo | None = None) -> SpectrumResult
```

```python
# compliance.py
class RuleId(str, Enum):
    FORMAT = "FORMAT"
    BITRATE_MAX = "BITRATE_MAX"
    SAMPLE_RATE_MAX = "SAMPLE_RATE_MAX"
    BITRATE_MIN_OR_HIGHEST_SOURCE = "BITRATE_MIN_OR_HIGHEST_SOURCE"
    NO_UP_ENCODING = "NO_UP_ENCODING"

class RuleStatus(str, Enum):
    PASS = "PASS"          # 界面：通过
    FAIL = "FAIL"          # 界面：不通过
    UNKNOWN = "UNKNOWN"    # 界面：待确认

class OverallStatus(str, Enum):
    COMPLIANT = "COMPLIANT"          # 合规：全部 PASS
    NON_COMPLIANT = "NON_COMPLIANT"  # 不合规：存在任意 FAIL
    NEEDS_REVIEW = "NEEDS_REVIEW"    # 待确认：无 FAIL，但存在 UNKNOWN

@dataclass
class RuleResult:
    rule_id: RuleId
    status: RuleStatus
    summary: str     # 简短依据
    detail: str = "" # 可选补充

@dataclass
class ComplianceReport:
    path: Path
    info: MediaInfo
    rules: list[RuleResult]   # 固定为 RuleId 声明顺序，共 5 条
    overall: OverallStatus
    provenance_used: bool

def check_file(path: Path) -> ComplianceReport
def overall_from(rules: Sequence[RuleResult]) -> OverallStatus
```

```python
# converter.py
class TargetFormat(str, Enum):
    MP3 = "mp3"                 # 输出扩展名 .mp3
    OGG_VORBIS = "ogg_vorbis"   # 输出扩展名 .ogg

class ConvertAction(str, Enum):
    CREATED = "created"                         # 转码或复制成功
    SKIPPED_ALREADY_COMPLIANT = "skipped"       # 目标就是源文件且已合规
    SKIPPED_NOT_CONFIRMED = "skipped_unconfirmed" # 源 <128 kbps 且用户未确认最高源
    FAILED = "failed"

@dataclass
class ConvertResult:
    source: Path
    output: Path | None
    action: ConvertAction
    message: str
    report: ComplianceReport | None  # 成功时为对最终输出的检查结果

def convert_one(
    source: Path,
    target: TargetFormat,
    output_dir: Path | None,          # None 表示源文件旁的 converted/
    *,
    source_is_highest_confirmed: bool = False,
    source_sha256: str | None = None,
    sample_rate_hz: int | None = None,  # 手动覆盖采样率；None = 自动
    bitrate_kbps: int | None = None,    # 手动覆盖码率；None = 自动
) -> ConvertResult
```

`source_is_highest_confirmed` 只对“最高源平均码率 < 128 kbps（有损）”的源生效，由界面在开始转换前统一确认。

---

## 4. 状态与判定语义（全局约定）

- 规则比较一律使用 **整数 kbps**（`avg_bitrate_kbps_int`）；界面显示保留 1 位小数。
- 阈值含等号：`≤192`、`≤208`、`≤48000`、`≥128`。
- 5 条规则各自独立；某条规则所需信息缺失时只能给 `UNKNOWN`，不得猜测为 `PASS`。
- 总判定：有 `FAIL` → 不合规；否则有 `UNKNOWN` → 待确认；否则合规。
- 升频检查结论直接用于合规第 5 条“不得向上编码”的判定：未发现升频即通过，疑似升频即未通过，无法确定则待确认；该条不再依据来源记录比较。

## 5. 基础测量（analyzer.py）

### 5.1 探测

使用 `ffprobe -v error -print_format json -show_format -show_streams` 读取第一个音频流（`codec_type == "audio"` 的第一条）。

需要的字段：

- `format.format_name` → `container`
- `format.duration`（秒）；缺失时用音频流 `duration`；仍然缺失或 ≤0 时报错
- `codec_name` → `codec`
- `sample_rate`、`channels`
- `bits_per_raw_sample`，没有则 `bits_per_sample`，0 或缺失记为 `None`
- `duration_sec` 视为播放时长

**无损判定**：`codec` 属于集合 `{"flac", "alac", "wavpack", "ape", "tta", "tak", "mlp", "truehd", "shorten", "als", "dst"}`，或以 `"pcm_"` 开头 → `lossless = True`；其余（包括无法识别的编码）一律按有损处理（保守，避免把未知当无损）。

### 5.2 实际平均码率

```text
avg_bitrate_kbps = (音频包总字节数 × 8) / duration_sec / 1000
```

- 音频包总字节数：`ffprobe -v error -select_streams a:0 -show_entries packet=size -of csv=p=0 <file>`，将所有整数大小求和。只统计音频负载，不计 ID3、封面、Ogg 容器页等非音频开销。
- 不采用 Vorbis 头里的标称码率，不采用文件总大小 ÷ 时长。
- `avg_bitrate_kbps` 为浮点值，显示时保留 1 位小数。
- `avg_bitrate_kbps_int = floor(x + 0.5)`（四舍五入到整数 kbps）。所有规则比较与转换后验证都用这个整数。
- 若取不到任何音频包大小，则检查该文件为失败（无法判定码率），不要回退到猜测值。

### 5.3 有效带宽与升频判定

目标：给出“高频能量实际延伸到多少 kHz”的估计，并据此判断是否疑似升频。该检测是**证据提示**，不是严格证明。

**解码取样**

- 用 FFmpeg 按源采样率解码为单声道 float32 PCM（`-ac 1`，不写 `-ar`，`-f f32le -` 从 stdout 读取）。
- 时长 ≤60 秒：整首解码（上限 60 秒）。
- 时长 >60 秒：取 3 段各 20 秒，起点分别为总时长的 20%、50%、80%，用 `-ss <秒> -t 20` 放在 `-i` 之前；每段解码到末尾不足 20 秒则取实际长度。拼接所有有效样本。
- 空数据或总时长过短（有效帧不足 2 帧）→ `cutoff_khz=None`、`UNCERTAIN`，说明“音频过短或近乎静音，无法分析”。

**频谱计算**

- 帧长 `n_fft`：取不小于 `sample_rate / 6` 的最小 2 的幂，并夹在 `[8192, 65536]` 之间（44.1 kHz→8192，48 kHz→8192，96 kHz→16384，192 kHz→32768，384 kHz→65536；对应约 5–6 Hz 的频率分辨率）。帧移 `hop = n_fft // 2`，Hann 窗。
- 每帧计算单边功率谱（`rfft` 的幅度平方）。丢弃 RMS 低于 -60 dBFS 的静音帧；全部被丢弃则按无法分析处理。
- 对每个频率 bin 取所有有效帧的 **90 百分位** 功率，得到稳健的功率谱包络 `P(f)`。
- 对 `P(f)` 做约 1/6 倍频程的频域平滑；转为相对 dB：`L(f) = 10*log10(P_smooth(f) / max(P_smooth))`，最大值为 0 dB。
- 截止频率 `cutoff_hz`：在 `L(f) >= -85 dB` 的 bin 中，要求活跃 bin 连成至少 1/6 倍频程宽的频带（忽略孤立尖峰）；`cutoff_hz` 是满足该条件的最高频率。找不到则记 `None`（无法分析）。
- 这些常数集中定义在 `analyzer.py` 顶部，允许在测试样本上校准，但不得改变判定分档的语义。

**判定分档**（令 `nyquist_khz = sample_rate / 2000`）：

| 条件 | 代码 | 界面结论文案（示例） |
|---|---|---|
| `sample_rate <= 48000` | `STANDARD_RATE` | 标准采样率（≤48 kHz），不涉及采样率升频 |
| 高采样率且 `cutoff <= 23.0 kHz` | `SUSPECTED_44_OR_LOWER` | 高度疑似由 44.1 kHz 或更低规格升频（实测带宽约 X kHz） |
| 高采样率且 `23.0 < cutoff <= 25.5 kHz` | `SUSPECTED_48` | 疑似由 48 kHz 来源升频（实测带宽约 X kHz） |
| 高采样率且 `cutoff >= 0.80 * nyquist_khz` | `NO_EVIDENCE` | 未发现明显升频迹象（高频能量延伸至约 X kHz） |
| 其余高采样率情况 | `UNCERTAIN` | 无法确定（实测带宽约 X kHz，明显高于 24 kHz 但未接近声明带宽） |
| 无法分析 | `UNCERTAIN` | 无法分析：音频过短或近乎静音 |

说明：

- 标准采样率文件不做升频判定；不要把 44.1/48 kHz 标成“疑似升频”。
- 判定为“疑似”时界面或详情中必须提示：“真实高解析录音也可能受录制设备限制而没有更高频内容，本结论仅为频谱证据提示。”
- 传给 Canvas 的 `freq_hz/level_db` 最长约 2000 点（等距抽取即可），避免 UI 绘制过多点；显示范围 0 到 `nyquist_khz`，dB 范围建议 `[-100, 0]`。

---

## 6. 5 条合规规则（compliance.py）

`check_file(path)` 固定流程：

1. `probe_media(path)`，失败则抛出/返回可展示错误，界面把该行标为失败。
2. 查找并校验来源记录（见第 7 节）：`path.with_name(path.name + ".provenance.json")`。只有 JSON 可解析、`schema_version == 1`、`output.sha256` 与当前文件实际 SHA-256 一致时才使用；否则视为无来源记录。
3. 按顺序生成 5 条 `RuleResult`。
4. 计算 `overall`。

### 6.1 FORMAT — 编码为 MP3 或 Ogg Vorbis

- PASS 条件（二选一）：
  - 扩展名（小写）为 `.mp3`，`container` 以逗号分隔的 token 包含 `mp3`，且 `codec == "mp3"`。
  - 扩展名（小写）为 `.ogg`，`container` token 包含 `ogg`，且 `codec == "vorbis"`。
- 其他所有情况 FAIL，包括：`.ogg` 中实际是 Opus / FLAC、扩展名是 `.oga` 或 `.m4a`、MP3 扩展名但实际编码不符、无音频流等。
- 说明文案要指出实际容器/编码，例如“扩展名 .ogg，但音频编码为 opus，不是 Ogg Vorbis”。

### 6.2 BITRATE_MAX — 码率上限

- 先由实际编码确定上限：MP3 → 192；Ogg Vorbis → 208。若 FORMAT 不通过（不是这两者），本条仍按实际编码判断：无法归入两类则记 `UNKNOWN`，说明“非 MP3/Ogg Vorbis，不适用码率上限”。避免对 WAV/FLAC 误报。
- 对 MP3/Vorbis：`avg_bitrate_kbps_int <= cap` → PASS；否则 FAIL，显示“实测 X kbps，超过上限 Y kbps”。

### 6.3 SAMPLE_RATE_MAX — 采样率不高于 48 kHz

- `sample_rate <= 48000` → PASS；否则 FAIL，显示“实测 X Hz，超过 48000 Hz”。与格式是否合规无关，一律检查。

### 6.4 BITRATE_MIN_OR_HIGHEST_SOURCE — 最低码率 / 最高质量源兜底

只对 MP3 / Ogg Vorbis 有意义。先判断音频类型：

- 若无法识别为 MP3 或 Ogg Vorbis：记 `UNKNOWN`，说明“非 MP3/Ogg Vorbis，不适用该规则”。
- 若 `avg_bitrate_kbps_int >= 128`：`PASS`，说明“实测 ≥128 kbps，不触发兜底条款”。
- 若 `avg_bitrate_kbps_int < 128`：
  - 没有有效来源记录：`UNKNOWN`，说明“低于 128 kbps；需确认不存在 ≥128 kbps 的源且这是最高质量源”。
  - 有来源记录，且来源是无损，或来源（有损）整数码率 ≥128：`FAIL`，说明“来源质量达到 128 kbps 以上，输出却低于 128 kbps”。
  - 有来源记录，来源是有损且整数码率 <128：
    - 来源记录 `conversion.source_is_highest_confirmed == true` → `PASS`，说明“源本身低于 128 kbps；用户已确认其为最高可用源，按兜底条款通过”。
    - 否则 `UNKNOWN`，说明“源低于 128 kbps，但尚未确认它是最高可用源”。

“源码率”取来源记录里的 `source.avg_bitrate_kbps`，按同一四舍五入规则转成整数。来源记录中的实际输出字段不用于规则判断（实际输出永远重新测量）。

### 6.5 NO_UP_ENCODING — 不得向上编码

判定只看升频检查结论 `SpectrumResult.verdict`，**不使用来源记录**，也不比较来源采样率/码率：

- `STANDARD_RATE` → `PASS`，说明“升频检查：标准采样率（≤48 kHz），不涉及采样率升频”。
- `NO_EVIDENCE` → `PASS`，说明“升频检查：未发现明显升频迹象（实测带宽约 X kHz）”。
- `SUSPECTED_44_OR_LOWER` → `FAIL`，说明“升频检查：高度疑似由 44.1 kHz 或更低规格升频（实测带宽约 X kHz）”。
- `SUSPECTED_48` → `FAIL`，说明“升频检查：疑似由 48 kHz 来源升频（实测带宽约 X kHz）”。
- `UNCERTAIN` 且实测带宽存在（带宽介于中间）→ `UNKNOWN`，说明“升频检查：无法确定是否存在升频（实测带宽约 X kHz）”。
- `UNCERTAIN` 且无实测带宽（音频过短、近乎静音或无法解码），或无法取得升频结果 → `UNKNOWN`，说明“升频检查：无法完成分析（音频过短、近乎静音或无法解码），无法判断是否升频”。

`check_file(path, spec=None)` 可接收已算好的升频结果；未传入时内部调用 `analyze_upsampling`。来源记录不参与本条判定。

### 6.6 规则结果文案

每条规则至少包含：结论（通过/不通过/待确认）+ 实测值/来源依据。界面详情面板按以下格式展示：

```text
[通过] 编码格式：MP3（.mp3，实际编码 mp3）
[通过] 平均码率上限：192.0 kbps ≤ 192 kbps
[通过] 采样率上限：44100 Hz ≤ 48000 Hz
[通过] 最低码率 / 最高质量源：192.0 kbps ≥ 128 kbps，不触发兜底
[通过] 不得向上编码：升频检查：标准采样率（≤48 kHz），不涉及采样率升频
```

## 7. 来源记录（provenance）

- 文件名：`<输出文件名>.provenance.json`，与输出文件同目录。例：`song.mp3` → `song.mp3.provenance.json`。同名冲突改名后，记录名跟随最终输出名。
- 写入时机：最终输出文件已移入输出目录之后；失败或跳过时不写。
- 编码 UTF-8 JSON，缩进 2 空格。

Schema（`schema_version = 1`）：

```json
{
  "schema_version": 1,
  "tool_version": "0.1.0",
  "created_at": "2026-12-22T12:00:00+08:00",
  "output": {
    "filename": "song.mp3",
    "sha256": "<输出文件 sha256 十六进制小写>",
    "format": "mp3",
    "sample_rate": 44100,
    "avg_bitrate_kbps": 192.0
  },
  "source": {
    "filename": "song.flac",
    "sha256": "<源文件 sha256，可为 null>",
    "codec": "flac",
    "lossless": true,
    "sample_rate": 96000,
    "avg_bitrate_kbps": 1820.5
  },
  "conversion": {
    "mode": "transcode",
    "target_format": "mp3",
    "sample_rate": 48000,
    "target_bitrate_kbps": 192,
    "fallback_used": false,
    "source_is_highest_confirmed": false
  }
}
```

字段约定：

- `conversion.mode`：`"transcode"` 或 `"copy"`。
- `conversion.target_format`：`"mp3"` 或 `"ogg_vorbis"`。
- `conversion.target_bitrate_kbps`：MP3 为实际使用的 CBR 档位；Ogg 为最终通过验证那次尝试的目标码率（ABR 的 `-b:a` 值，或 VBR 模式时为 null）；仅供追踪，不参与规则判断。
- `fallback_used`：源为有损且源整数码率 <128，输出也 <128 时为 true。
- `source_is_highest_confirmed`：用户明确确认过该源是最高可用源时为 true；源码率 ≥128 或无损时为 false。
- 检查时：以 `output.sha256` 校验当前文件；不匹配、缺失、JSON 损坏、版本不符一律视为无来源记录。来源字段只作为“声明”使用，实际输出规格始终重新测量。
- 来源记录只是本工具的辅助凭证，不是防篡改审计。不要把它写进音频标签。

## 8. 受规则约束的转换（converter.py）

核心原则：**只把通过全部规则验证的最终文件放进输出目录；原始文件永远不修改、不覆盖。**

### 8.1 输出目录与文件名

- `output_dir is None`（界面输出框留空）：`dest_dir = source.parent / "converted"`，即每个源文件各自旁边的 `converted/`。
- `output_dir` 非空：所有文件输出到该目录；`Path(output_dir).expanduser()` 后使用，不存在则 `mkdir(parents=True, exist_ok=True)`。
- 输出扩展名：MP3 → `.mp3`；Ogg Vorbis → `.ogg`。基础名为源文件 `stem`。
- 重名规则：目标 `song.mp3` 已存在或已被本批次预留 → `song (1).mp3`、`song (2).mp3`……绝不覆盖已有文件（包括源文件）。
- 唯一例外：源文件本身已合规、目标目录恰好等于源目录（目标路径就是源文件本身）→ 跳过并返回 `SKIPPED_ALREADY_COMPLIANT`，不生成副本。
- 最终文件名为 `X` 时，来源记录文件名固定为 `X.provenance.json`（例如 `song (1).mp3.provenance.json`）。
- 本批次内对“预留最终文件名”加锁，避免并行转换同名文件时撞名；发布前再确认一次目标路径不存在。

### 8.2 源文件预检与确认

对每个源文件先执行：

1. `probe_media(source)`；失败则 `FAILED`。
2. `analyze_upsampling(source, info)` 得到升频提示（只用于展示和提示，不阻止转换）。
3. 记录 `source` 的探测规格与实际整数码率，计算 `source_sha256`（写入来源记录，可延迟到真正转换时再算）。
4. 界面标记质量提示：
   - 无损源：“无损源”。
   - 有损源且整数码率 ≥128：“有损源，可满足 128 kbps 下限”。
   - 有损源且整数码率 <128：“源低于 128 kbps，仅在它是最高可用源时合规”。

点击“开始转换”时，若本批存在有损且源码率 <128 的源，弹出**一次**确认框，列出这些文件：

> 以下源文件低于 128 kbps。规则只允许在不存在更高质量源、且使用最高质量源时输出低于 128 kbps 的文件。确认这些是你可获得的最高质量源并继续？[确定] [取消]

- 确定：这些文件的 `source_is_highest_confirmed=True`，继续转换。
- 取消：这些文件返回 `SKIPPED_NOT_CONFIRMED`；其他源码率 ≥128 或无损的文件照常转换。

### 8.3 “已合规同格式源”直接复制

若源文件**已经满足目标格式要求**，不要二次编码：

条件（全部成立）：

- 源按第 6 节 `FORMAT` 规则就是目标格式（MP3 目标：`.mp3` + mp3；Ogg 目标：`.ogg` + vorbis）。
- `source.sample_rate <= 48000`。
- `source.avg_bitrate_kbps_int <= cap`（MP3 192 / Ogg 208）。

此时目标码率就是源码率（无损保留原编码质量），包括源码率 <128 的情况（仍需按 8.2 确认最高源；未确认则 `SKIPPED_NOT_CONFIRMED`）。

- 若目标路径解析后就是源文件本身：返回 `SKIPPED_ALREADY_COMPLIANT`，不写任何新文件。
- 否则进入**复制模式**：把源文件字节复制到临时目录，重新测量/校验通过后移动到最终路径，写来源记录（`conversion.mode="copy"`，`target_bitrate_kbps=null`，`fallback_used` 与确认标志按 7 节规则填写）。

### 8.4 选择输出采样率

```text
STANDARD_RATES = [48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000]
output_sr = 最大的 <= min(source.sample_rate, 48000) 的 STANDARD_RATES 元素
```

- 44.1 kHz 源保持 44100；48 kHz 源保持 48000；88.2/96/176.4/192 kHz 源输出 48000；低于 8000 Hz 的源无法编码，返回 `FAILED`。
- 该规则保证输出采样率永远不高于源，也永远不高于 48 kHz。
- 声道策略：源为单声道 → 1 声道；其余（立体声及多声道）→ 2 声道（`-ac 2`，由 FFmpeg 下混）。

### 8.5 MP3 目标

- 码率上限 `upper = 192`。
- 质量天花板 `ceiling = 192`（无损源）或 `min(192, source.avg_bitrate_kbps_int)`（有损源）。
- 合法 CBR 档位：
  - 输出采样率 32 / 44.1 / 48 kHz（MPEG-1）：`[32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]`
  - 输出采样率 8 / 11.025 / 12 / 16 / 22.05 / 24 kHz（MPEG-2/2.5）：`[8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]`
- 从合法档位中选择**不超过 `ceiling` 的最大值**。若源无损或源码率整数 ≥128，所选值必然 ≥128（128 在两张表中都存在）；否则为源允许的最高档（如 100 kbps 源 → 96 kbps）。
- 编码命令模板（写入临时目录内、扩展名为 `.mp3` 的唯一文件）：

```text
ffmpeg -hide_banner -loglevel error -nostdin -y -i <SRC>
  -map 0:a:0 -vn -map_metadata 0
  -c:a libmp3lame -b:a <KBPS>k -ar <OUTPUT_SR> -ac <CHANNELS>
  <TEMP>/attempt.mp3
```

- 不传 `-q:a`，固定码率模式；不保留封面（`-vn`）；保留文本元数据（`-map_metadata 0`）。
- 输出后按第 6 节规则重新测量；通过则发布，不通过则 `FAILED`（不要尝试发布）。

示例：FLAC 96 kHz → 48 kHz / 192 kbps；MP3 320 kbps 44.1 kHz → 44.1 kHz / 192 kbps；OGG 160 kbps 44.1 kHz → 44.1 kHz / 160 kbps；MP3 100 kbps 44.1 kHz → 44.1 kHz / 96 kbps（需确认最高源）。

### 8.6 Ogg Vorbis 目标

- 码率上限 `upper = 208`；下限仅当 `source.lossless or source.avg_bitrate_kbps_int >= 128` 时存在，`floor = 128`，否则 `floor = None`。
- 质量天花板 `ceiling = 208`（无损源）或 `min(208, source.avg_bitrate_kbps_int)`（有损源）。
- 目标值 `goal = min(192, ceiling)`。Vorbis 是 VBR/受管码率，实际平均码率随内容变化，**必须编码后实测并按整数码率判断**：
  - 合格条件：`measured_int <= ceiling`，且（`floor is None` 或 `measured_int >= floor`）。
- 编码策略（每次尝试写入临时目录内不同的 `.ogg` 临时文件，采用同一套采样率/声道/元数据参数）：
  1. **主策略：受管码率（ABR）**
     `-c:a libvorbis -b:a <target>k`，初始 `target = goal`（若 `floor` 存在且 `target < floor` 则取 `floor`；否则不小于 1）。
     实测 `measured_int`：
     - 合格 → 采用。
     - `measured_int > ceiling`：`target = clamp(target - (measured_int - ceiling) - 2, floor or 1, ceiling)`，重试。
     - `measured_int < floor`：`target = clamp(target + (floor - measured_int) + 2, floor or 1, ceiling)`，重试。
     - 最多 4 次 ABR 尝试；`target` 无法再调整或次数用尽则进入第 2 步。
  2. **回退：VBR 质量档**
     依次尝试 `-c:a libvorbis -q:a <q>`，`q` 顺序为 `[6, 5, 7, 4, 8, 3, 9, 2, 10, 1, 0]`；采用**第一个**满足合格条件的结果。全部不满足 → `FAILED`。
- 常用参数：无损源/高码率有损源通常落在约 190 kbps；160 kbps 源目标 160，必须实测 ≤160 且 ≥128；128 kbps 源目标 128；100 kbps 源目标 100 且 ≤100。
- 采样率/声道/元数据/命令参数与 MP3 相同，仅编码器与码率参数不同：

```text
ffmpeg -hide_banner -loglevel error -nostdin -y -i <SRC>
  -map 0:a:0 -vn -map_metadata 0
  -c:a libvorbis -b:a <TARGET_KBPS>k -ar <OUTPUT_SR> -ac <CHANNELS>
  <TEMP>/attempt_<n>.ogg
```

- 最终输出的实际平均码率必须满足：≤208、≤源码率（有损源）、源≥128 时 ≥128；源<128 时尽可能接近且不超过源码率。回退 VBR 时 `target_bitrate_kbps` 记为 `null`。

### 8.7 临时目录、复测与发布

- 每个任务在 `dest_dir` 下创建唯一临时目录 `.audio-tool-tmp-<uuid>`（同盘，便于原子替换）；无论成功失败都在 `finally` 中删除。
- 流程：编码/复制到临时目录 → 用 `probe_media` + 实测码率确认 8.5/8.6 的目标条件 → 计算临时文件 SHA-256 → 预留唯一最终路径 → `os.replace(temp_file, final_path)` → 写来源记录 → 调用 `check_file(final_path)`。
- 只有当 `check_file(final_path).overall == COMPLIANT` 才算成功。若复测不是 `COMPLIANT`（理论上不应发生），删除最终文件与来源记录，返回 `FAILED` 并说明原因。
- 成功返回 `CREATED`，`report` 为该最终文件的检查报告。
- 任何一步异常（源损坏、编码器缺失、无写权限、磁盘满、FFmpeg 非零退出）都捕获为该文件的 `FAILED`，消息包含 FFmpeg stderr 末尾若干行（截断到约 500 字符）；不影响批次内其他文件。
- 不保留失败文件；不在输出目录留下任何半成品。

### 8.8 转换行为示例

| 源 | 目标 MP3 | 目标 OGG Vorbis |
|---|---|---|
| FLAC 96 kHz / 24bit（无损） | 48 kHz，192 kbps CBR，转码 | 48 kHz，ABR 目标 192 kbps，实测复验 |
| MP3 320 kbps / 44.1 kHz | 44.1 kHz，192 kbps CBR | 44.1 kHz，目标 192 kbps（≤320、≤208） |
| OGG 160 kbps / 44.1 kHz | 44.1 kHz，160 kbps CBR | 已合规同格式 → 直接复制（目标路径不同时）或跳过 |
| MP3 192 kbps / 44.1 kHz | 已合规同格式 → 直接复制或跳过 | 44.1 kHz，目标 192 kbps |
| MP3 100 kbps / 44.1 kHz | 需确认最高源；44.1 kHz，96 kbps CBR，`fallback_used=true` | 需确认最高源；目标 100 kbps，实测 ≤100，`fallback_used=true` |
| OGG Vorbis 96 kHz（如 128 kbps） | 48 kHz，128 kbps CBR | 48 kHz，目标 128 kbps，实测 128 ≤ x ≤ 128（即 128 才合格；不满足则 `FAILED`） |

注：最后一行是 Vorbis 受管码率较难精确命中的边界情形；实现若无法命中，返回 `FAILED` 并说明“无法同时满足不上采样/码率上下限”，不要输出不合规文件。对于有损源 150 kbps 转 OGG，合格区间为 [128, 150]；若 VBR 回退取第一个合格档即可，不要求逼近上限。

### 8.9 手动质量覆盖（可选）

`convert_one` 支持可选 `sample_rate_hz` / `bitrate_kbps` 参数，由界面的质量下拉框传入；`None` 表示自动。手动值仍然必须满足规则，否则返回 `FAILED` 并给出明确原因（不输出不合规文件）：

- 采样率：必须是 `STANDARD_RATES` 中的值、≤48 kHz，且不得高于源采样率（否则“向上编码”报错）。
- 码率：不得超过对应格式上限（MP3 192 / Ogg 208），不得高于有损源的实测整数码率（否则“向上编码”报错），且在源允许 128 kbps 时不得低于 128。
- MP3 码率还必须是该输出采样率下的合法 CBR 档位。
- 手动覆盖时跳过“已合规同格式源直接复制”优化，总是重新编码。
- Ogg Vorbis 的手动码率是 ABR 目标，实际平均码率以复测为准；超出 [下限, 上限] 时按 8.6 的策略就近调整，仍不满足则 `FAILED`。

选择「自动」时保持 8.4/8.5/8.6 的自动策略不变。

## 9. 界面规格（app.py）

单窗口。顶部标题栏 + 工具栏 + 一份共享文件列表，下方 `ttk.Notebook` 三个结果页签：**升频检查 / 规则检查 / 转换**。窗口标题“音频检查与转换”，初始大小约 1200×780，最小 1000×660。三个页签展示同一份选中文件的结果，不在各页签重复维护文件列表。

通用交互：

- 只有顶部工具栏提供“添加音频”“添加音频文件夹”“刷新”“删除”“清空”“检查”。添加音频支持多选；添加音频文件夹**递归**扫描常见音频扩展名：`.mp3 .ogg .oga .flac .wav .m4a .aac .opus .wma .aiff .aif .alac .ape .wv .tta .mka`。按规范化绝对路径去重，保持加入顺序。
- 选择文件对话框的过滤器包含上述音频扩展名及“所有文件”。
- 支持从程序外部（如资源管理器）把音频文件或文件夹拖入“文件列表”区域：拖动经过该区域时，文件列表卡片、标题栏与表格背景变为强调色淡底、边框变为强调色，并显示“松开以添加音频”提示；拖出区域或松开后恢复原样式。松开时解析 Tcl 列表路径，文件夹按上述扩展名递归扫描，仅加入存在的音频文件（按规范化绝对路径去重）；无有效音频时状态栏提示“未找到可添加的音频文件”，全部重复时提示已在列表中。拖放能力缺失（未安装 tkinterdnd2 或 tkdnd 加载失败）时程序仍可正常使用按钮添加。
- 在文件列表选中后点“检查”才运行升频检查与规则检查；检查在后台线程进行，不阻塞界面，状态栏显示“正在检查 2/5……”。文件列表“状态”列显示“未检查 / 已检查 / 检查失败”。
- “删除”移除列表中选中的音频（**不删除磁盘文件**），弹窗确认后生效并保存；“刷新”重新扫描磁盘——移除已丢失/被删的音频，并后台重新探测仍存在的文件以更新源规格与提示。
- 选中文件后会在后台预检（探测 + 频谱分析）以填充转换页的源规格与质量提示。
- 文件解析失败：该行显示“失败：<原因>”，其他文件继续。
- 不使用每文件一个弹窗；错误在行内和详情区展示。

### 9.0 视觉与主题

界面基于内置 `ttk` 的 `clam` 主题自绘配色（文件拖放使用 `tkinterdnd2`）；支持**浅色 / 深色**一键切换（状态栏右侧“深色模式 / 浅色模式”按钮），初始主题跟随系统应用模式，切换不持久化。两套配色由 `app.py` 中的 `THEMES` 字典集中定义，控件与频谱图只引用语义色名（页面底 / 卡片 / 边框 / 正文 / 次要 / 强调色 / 成功 / 待确认 / 不合规 / 图表各色）。

视觉要点：

- 顶部标题栏（应用名 + 一行副标题）；工具栏做成浅色卡片，按钮分主次——`检查`、`开始转换` 用强调色主按钮，`添加音频/添加音频文件夹/刷新/删除/浏览/打开` 为描边普通按钮，`清空` 为弱化按钮。
- 文件列表与各结果页使用卡片式留白；`Treeview` 行高 32、表头扁平、选中行强调色淡底、隔行斑马纹。
- 状态着色：文件列表“已检查”绿底 / “检查失败”红底；规则检查“结论”列按 合规/不合规/待确认 上绿/红/橙底色；转换结果按 已生成/已跳过/失败 同样着色。
- 规则详情文本按 `[通过]/[不通过]/[待确认]` 给整行上对应颜色，来源记录与总结论加粗。
- 频谱图带 dB 网格线与刻度、曲线下方浅色填充、22.05k/24k 参照线（红）与截止频率（绿）标注。
- 底部状态栏：左侧状态文字；右侧常驻“● FFmpeg 就绪”（绿）或“● 环境异常”（红）指示灯 + 主题切换按钮。
- 创建窗口前设置进程 DPI 感知，高分屏文字清晰。

### 9.1 页签一：升频检查

- 表格列（`ttk.Treeview`，`show="headings"`）：

| 列 | 内容 |
|---|---|
| 文件 | 文件名（可悬停/详情看完整路径不强制） |
| 音频信息 | 无损：`FLAC 96 kHz / 24bit`（位深未知则省略）；有损：`OGG 44.1 kHz / 160 kbps` |
| 带宽 | `21.9 kHz`；无法分析显示 `—` |
| 判定 | `SpectrumResult.summary` 的简短版，如“高度疑似 44.1 kHz 升频”“未见明显升频迹象”“标准采样率” |

- 表格下方：详情文本（完整结论 + 免责提示“真实高解析录音也可能因录制设备限制而缺少高频，本结论仅为频谱证据提示”），其下是一行**常驻标题“频谱图”**，再往下是频谱 Canvas（高约 190）。标题始终存在，未选中任何行时 Canvas 为空白，用户仍能凭标题知道该区域是频谱图。选中某行时绘制该行频谱：横轴 0 到 Nyquist（kHz），纵轴 -100 到 0 dB；竖线标出截止点（如有）、22.05 kHz、24 kHz。
- 频谱绘制用 `Canvas.create_line`，约 2 px 线宽，不需要坐标轴库。

### 9.2 页签二：规则检查

- 本页为只读结果页；点顶部“检查选中”后对选中文件调用 `check_file` 并填充结果。
- 表格列：

| 列 | 示例 |
|---|---|
| 文件 | `song.mp3` |
| 格式 | `通过 MP3` / `不通过 opus` / `待确认` |
| 平均码率 | `通过 187.4 kbps` / `不通过 231.5 kbps` / `待确认 96.3 kbps` |
| 采样率 | `通过 44.1 kHz` / `不通过 96 kHz` |
| 向上编码核验 | `通过` / `不通过` / `待确认` |
| 结论 | `合规` / `不合规` / `待确认` |

- 下方详情区：选中行时逐条显示 5 条规则的 `[通过]/[不通过]/[待确认] 规则名：依据`，并显示来源记录是否被采用。可附一行总结论。不要只显示颜色，必须同时有文字。
- 检查为只读，不修改音频或来源记录。

### 9.3 页签三：转换

- 本页展示当前选中文件；操作区（`输出设置` 卡片）见下。
- 输出区：标签“输出文件夹”、可编辑 `Entry`、`浏览...`、`打开`。Entry 初始为空，旁边固定提示“留空 = 每个源文件旁的 converted/”。`浏览...` 用 `filedialog.askdirectory`，选中后把绝对路径填入 Entry；用户也可以在 Entry 直接输入/粘贴路径。点击“打开”时：Entry 非空则打开该目录（不存在则提示，不自动创建）；Entry 为空且有文件时打开第一个源文件旁的 `converted/`（不存在则提示）；否则提示“尚无输出目录”。
- 目标格式：单选按钮 `MP3`、`OGG Vorbis`，默认 MP3。
- 质量：两个只读下拉框（默认「自动」）：
  - 采样率：`自动 / 48 / 44.1 / 32 / 24 / 22.05 / 16 / 12 / 11.025 / 8 kHz`。
  - 码率：随格式变化——MP3 为 `自动 / 192 / 160 / 128 / 112 / 96 / 80 / 64 / 56 / 48 / 40 / 32` kbps；Ogg Vorbis 为 `自动 / 208 / 192 / 160 / 144 / 128 / 112 / 96 / 80 / 64 / 56 / 48` kbps。
  - 选择「自动」时保持原有“规则允许范围内尽可能高质量”的行为；手动指定时仍受规则约束（见 8.9），不合规组合会在结果列报错并说明原因。
- 操作按钮：`开始转换`。
- 表格列：

| 列 | 内容 |
|---|---|
| 文件 | 源文件名 |
| 源规格 | 如 `FLAC 96 kHz / 24bit`、`MP3 44.1 kHz / 320 kbps` |
| 源质量提示 | `无损源` / `有损 160 kbps` / `低于 128 kbps，需确认最高源` / `疑似升频源`（多个提示用“；”连接） |
| 结果 | `待转换` / `转换中…` / `已生成` / `已跳过：源文件已合规` / `未确认最高源，已跳过` / `失败：…` |
| 输出与说明 | 成功时显示最终路径（可换行/截断显示，详情区显示完整）；其他显示简短说明 |

- 添加文件时后台预检（探测 + 频谱分析），填充前三列，结果初始为“待转换”。
- 点击“开始转换”：
  1. 若正在运行则按钮已禁用，无需处理。
  2. 快照当前列表、目标格式、输出目录（Entry 去除首尾空白；空 = None）。
  3. 若存在有损且源码率整数 <128 的文件，按 8.2 弹一次确认框；取消则这些文件标“未确认最高源，已跳过”，其余继续。
  4. 在后台提交转换任务，逐行更新“转换中…”→ 最终结果。全部完成后在状态栏显示汇总（如“完成：成功 8，跳过 1，失败 1”），不强制弹窗。
  5. 运行期间禁用添加、清空、格式单选、输出 Entry、浏览、开始转换；完成后恢复。
- 不对转换后的行自动跳转页签；用户可到“规则检查”页再次添加文件独立复核。
- 成功后不自动打开文件夹；“打开”按钮负责打开输出目录。

### 9.4 文件列表持久化

- 音频文件列表会跨会话保存：Windows 下存于 `%APPDATA%\AudioCheckTool\files.json`，其余平台存于 `~/.audio_check_tool/files.json`。内容为规范化绝对路径的 JSON 数组。
- 列表变化（添加 / 删除 / 刷新移除丢失项 / 清空）时立即写入；先写临时文件再原子替换，避免损坏。
- 启动时读取并恢复列表，仅保留仍存在且扩展名受支持的音频；已丢失的文件被跳过。恢复的列表初始为“未检查”，需重新点“检查”。
- 界面语言选择同样跨会话保存：存于同目录 `settings.json`（`{"lang": "...", "download_dir": "..."}`，`lang` 值为 `zh-CN` / `zh-TW` / `en` / `ru`）。切换语言或选择 / 开始下载到某目录时立即写入（保留文件内其他键），先写临时文件再原子替换；启动时读取，配置缺失、损坏或值非法时回退简体中文。
- 音频下载工具会记住上次使用的保存目录（`download_dir`）；Cookie 仅在内存中使用，不落盘。
- 检查结果、输出路径、质量档位、主题等**不持久化**。

### 9.5 音频下载工具(beta)

**入口与页面切换**

- 顶部工具栏在“添加音频 / 添加音频文件夹 / 刷新 / 删除 / 清空 / 检查”同一行靠近右端提供淡粉色渐变按钮“音频下载工具(beta)”（`tk.Canvas` 自绘，支持悬停变色；浅色主题 `#FADCE9 → #F4A9C7`，深色主题 `#F7C6DC → #F09CBE`）。
- 点击后隐藏主界面内容（工具栏、文件列表、Notebook），进入与“文件列表”同级的新下载页；下载页保留顶部标题栏与底部状态栏，并提供“返回”按钮。
- 返回主界面后文件列表状态保持不变；已启动的下载任务在后台继续运行。
- 下载页与主界面一样适配四语言与浅色 / 深色主题切换。

**下载页控件**

- 分享链接输入框（支持整段分享文案、裸短链与多链接文本，含 `163cn.tv` 短链）。
- 保存文件夹输入框 + “浏览” + “打开文件夹”；默认值来自 `settings.json` 的 `download_dir`，无记录时使用 `~/Music/OsuAudioCheck`（不自动创建，开始下载时按需创建并记住目录）。
- 可选 Cookie 输入框（支持 `MUSIC_U=...; __csrf=...` 或只填单个 token，自动补 `MUSIC_U`）；默认匿名访问，仅本次运行使用。
- 下载音质下拉框（`ttk.Combobox`，只读）：8 档顺序为 标准 / 较高 / 极高 / 无损 / Hi-Res / 高清环绕声 / 沉浸环绕声 / 超清母带，对应网易云接口 `level` 值 `standard` / `higher` / `exhigh` / `lossless` / `hires` / `jyeffect` / `sky` / `jymaster`；默认第 5 项 `hires`（Hi-Res）。下载运行期间禁用，语言切换时保留所选索引并刷新各档文案。
- “开始下载 / 取消下载”按钮、总体进度条与 `已完成/总数` 标签、下载列表（列：序号 / 歌曲 / 歌手 / 状态 / 进度，数据与表头均居中）与汇总计数（总曲数 / 成功 / 失败 / 跳过）。
- 分享链接 / 保存到 / Cookie 三个输入框绑定同一个 `tk.Menu` 右键菜单（`<Button-3>`，macOS 另绑 `<Button-2>`）：**剪切 / 复制 / 粘贴 / 全选**。弹出前按当前输入框的选区（剪切、复制）、剪贴板内容（粘贴）与文本非空（全选）动态启用 / 禁用，并同步当前语言；禁用的输入框（如下载运行期间）不弹菜单。复制 / 粘贴等通过 Tk 虚拟事件 `<<Cut>>` / `<<Copy>>` / `<<Paste>>` 执行，全选调用 `selection_range(0, "end")`。
- 列表右上方提供 **播放 / 暂停 / 重播** 三个 `tk.Canvas` 自绘图标按钮（带悬停态、禁用态与 tooltip），双击列表行等价于播放。选中已完成（或试听片段）且本地文件存在的歌曲时播放 / 重播可用；仅真正播放中时暂停可用；准备中三个按钮均禁用。暂停同一首后播放按钮变为“从暂停位置续播”，重播始终从头开始。列表下方显示选中项详情（保存路径、试听提示、错误原因等）。
- 预览控制行（自绘 `SliderBar`，`tk.Canvas`，支持主题、悬停、键盘 ←/→ ±5%、Home/End 与鼠标拖拽）：**播放进度条**（拖动中仅实时更新时间文字，松手提交跳转：播放中立即从目标位置重启播放，暂停中仅更新偏移、恢复播放时从新位置续播；拖到末尾等价于停止并复位；每 200 ms 定时刷新位置，拖动中不覆盖）+ `当前 / 总时长` 标签（`m:ss` 或 `h:mm:ss`，向下取整）；**音量滑条** + 百分比标签（0–100%，默认 100%，拖动中只刷新百分比，松手后播放中按当前已播时间立即以新音量续播，暂停 / 空闲时仅记录并用于下次播放）。未播放或准备中进度条禁用，暂停时仍可拖动定位。
- 下载列表右键菜单（`tk.Menu`）：**查看音频信息**（对已下载文件在后台线程调用 `analyzer.probe_media` 获取规格、时长、平均码率，连同歌曲 / 歌手 / 专辑 / 状态 / 下载音质 / 路径 / 大小以对话框显示，读取失败友好提示）与 **在资源管理器中打开**（Windows 使用 `explorer /select,<path>` 定位文件，macOS 使用 `open -R`，其他平台打开所在目录；未完成或文件缺失时禁用 / 提示）。右键会先选中该行并同步菜单文案与当前语言。

**解析与下载流程（netease.py）**

1. 从分享文本中提取 `music.163.com` / `y.music.163.com` 单曲或歌单链接，或解析 `163cn.tv` 短链跳转后识别；链接无效、为空分别映射为错误码。
2. 歌单：`POST /api/v6/playlist/detail` 获取 `trackIds`（为空时回退 `tracks`）→ 批量 `/weapi/v3/song/detail`（每批最多 500 个 id，weapi 失败时回退明文 `/api/v3/song/detail`）获取歌曲名、歌手、专辑、时长；单曲：直接查询歌曲详情。
3. 每首歌曲经 `/eapi/song/enhance/player/url/v1`（`level` 取界面所选音质，默认 `hires`；`encodeType=flac`；`level=sky` 时附加 `immerseType=c51`）获取直链；weapi/eapi 加密与请求头参考 MusicHelper 的 `node/util/crypto.js`、`node/util/request.js`。接口返回 `freeTrialInfo` 时标记为试听片段。实际返回格式与码率以接口为准（例如无权限时可能降级）。
4. 歌单固定采用 **模式 2**（多线程）下载：有界并发 `min(4, 曲目总数)` 个 worker 从队列取任务；单曲复用同一流程。
5. 下载先写入同目录 `<文件名>.part`，完整校验（HTTP 状态、非 HTML、Content-Length / 非空）后 `os.replace` 原子替换为最终文件；失败或取消时清理 `.part`。
6. 文件名 `<歌曲> - <歌手><扩展名>`（无歌手时仅歌曲名），非法字符替换，过长截断；已存在或本批次已预留时自动使用 ` (2)`、` (3)`…… 绝不覆盖；扩展名按接口返回类型 / URL 推断。
7. 网络类错误（`network` / `http` / `api`）自动退避重试最多 3 次；`no_url` 标记为“跳过”；取消通过 `threading.Event` 检查，下载中可立即中断并清理半成品。
8. 下载页显示每首状态：等待中 / 获取链接… / 下载中（百分比或已下载大小）/ 已完成 / 试听片段 / 失败 / 跳过 / 已取消；接口返回 `freeTrialInfo` 时提示填写 Cookie 可获取完整版，但仍允许预览。

**内置预览（audio_preview.py）**

- 仅对已下载完成的本地文件（状态为已完成或试听片段且文件仍存在）提供预览，不做下载前在线试听。
- 预览状态机：idle / preparing / playing / paused / stopped。后台线程调用 `ffmpeg` 将源文件解码为 44.1 kHz / 立体声 / 16-bit PCM 临时 WAV，缓存于系统临时目录下的 `OsuAudioCheck-preview-*`；解码失败 / 文件缺失 / FFmpeg 不可用分别映射为错误码。
- 主线程用 Windows `winsound.PlaySound(..., SND_FILENAME | SND_ASYNC | SND_NODEFAULT)` 异步播放。`winsound` 无原生暂停、定位或音量能力：`AudioPreview.render_clip(wav, offset=0.0, volume=1.0)` 统一生成 / 复用单个临时切片 `<stem>-clip.wav`（offset=0 且音量满值直接使用原 WAV；否则先写 `.tmp.wav` 再 `os.replace`，按 offset 截取剩余帧并用 NumPy 对 16-bit PCM 按 `gain=volume` 分块缩放、`np.clip` 防溢出；非 16-bit 仅切片不缩放），按 `(wav, ms, pct)` 缓存，避免相同参数重复渲染。`play(wav, offset, volume)` 先 `PlaySound(None, 0)` 释放旧切片占用，再播放目标切片并返回剩余秒数；失败清空当前路径并转为 `play` 错误。暂停时记录已播放位置（`time.monotonic()` 计时 + 历史偏移）、取消结束定时器与 200 ms 进度刷新定时器并停止；播放按钮从暂停 / 拖动后的偏移续播，重播从 0 秒开始（同一首仍在会话中时复用已解码 WAV，否则走准备流程 / 命中解码缓存）；音量调整按当前已播位置立即重算切片续播。根据剩余时长设置结束定时器，播完后自动复位为 stopped 并清空进度条；切换歌曲重新播放、重新开始下载或关闭窗口时停止当前播放并清理计时器。
- 非 Windows 平台提示“当前平台不支持内置预览”；退出时停止播放并清理临时目录。

## 10. 线程与错误处理

### 10.1 线程模型

- Tkinter 控件只能在主线程访问。工作线程只负责调用分析/检查/转换函数，结果通过 `queue.Queue` 投递；主线程用 `root.after(80, poll)` 定时取出并更新控件。禁止在工作线程里直接改 `StringVar` 或操作 Treeview。
- 页签一/二的批量分析、检查：各用一个后台线程顺序处理，避免同时启动大量探测。
- 页签三的预检：一个后台线程顺序处理。转换：`ThreadPoolExecutor(max_workers=min(4, max(1, os.cpu_count() or 2)))`，每个文件调用一次 `convert_one`；`convert_one` 自行捕获所有异常为 `ConvertResult(FAILED)`，future 最外层再兜底一次。
- 音频下载工具：链接解析与歌曲 / 歌单查询在单个后台准备线程执行，结果（含界面所选音质 `level`）经队列投递主线程；确认曲目后启动 `min(4, 曲目总数)` 个后台下载线程从共享队列取任务，逐首调用 `download_track(level=...)`，进度与最终状态同样经队列投递并按 tag / iid 分发。取消时置位 `threading.Event`，所有 worker 停止并向主线程上报已取消；关闭窗口时同时置位取消事件。内置预览的解码在后台线程执行，播放 / 暂停 / 续播切片 / 停止只在主线程调用 `winsound`；右键“查看音频信息”的 `probe_media` 也在后台线程执行，结果经 `dl_info_ready` 队列消息回到主线程弹窗。
- 运行中切换页面/页签不影响任务；关闭窗口时置停止标志，尽量终止已登记的活跃 FFmpeg 子进程，并在 `finally` 中清理临时目录；下载关闭窗口时停止预览并清理预览临时目录。已发布到输出目录的文件与已下载完成的音频不能被破坏。

### 10.2 错误处理清单

| 场景 | 行为 |
|---|---|
| 找不到 ffmpeg/ffprobe 或缺编码器 | 启动时明确提示缺什么；相关操作禁用或点击时提示 |
| 文件损坏、无音频流 | 该行显示“失败：无法读取音频信息”，批次继续 |
| 输出目录无权限/无法创建 | 该文件或整批失败并显示系统错误；不产生半成品 |
| 编码失败（FFmpeg 非零退出） | `FAILED`，消息含截断后的 stderr；清理临时目录 |
| 复测不合规 | 删除最终文件与来源记录，`FAILED`，说明哪条规则未过 |
| 来源记录损坏/哈希不匹配 | 不报错中断；忽略该记录，按“无来源记录”检查 |
| 输出路径与源文件相同且源已合规 | 跳过，不复制不覆盖 |
| 同名输出已存在 | 自动使用 `name (n).ext`，不覆盖 |

## 11. 测试与验收

测试依赖 `pytest` 与本机 FFmpeg（需 `libmp3lame`、`libvorbis`）。`conftest.py` 在 FFmpeg/编码器缺失时 `pytest.skip` 相关用例。测试音频用 NumPy + 标准库 `wave` 生成，再用 FFmpeg 转成目标格式；尽量控制在 5–10 秒，避免拖慢测试。

建议 fixtures：

- 44.1 kHz / 48 kHz / 96 kHz 的正弦波 + 噪声 WAV。
- 96 kHz 带限噪声 WAV：白色噪声在频域做低通（带平滑过渡），分别限制到约 20 kHz、23.5 kHz、30 kHz、40 kHz，用来测升频判定。
- 用 FFmpeg 生成：44.1 kHz 192 kbps CBR MP3、128 kbps CBR MP3、256 kbps CBR MP3、320 kbps CBR MP3、160 kbps OGG（ABR/q）、48 kHz 96 kbps OGG（或 96 kHz OGG 用于采样率失败用例）。

### 11.1 analyzer 测试

- `measure_avg_bitrate_kbps`：44.1 kHz 192 kbps CBR MP3 → 整数 192；128 CBR → 128；结果不含标签/封面大小（可给 MP3 加一张大封面验证码率不被抬高）。
- 升频判定：
  - 44.1 kHz 文件 → `STANDARD_RATE`。
  - 96 kHz、能量止于约 20 kHz → `SUSPECTED_44_OR_LOWER`，`cutoff_khz <= 23.0`。
  - 96 kHz、能量止于约 23.5–24 kHz → `SUSPECTED_48`。
  - 96 kHz、能量延伸到 40 kHz → `NO_EVIDENCE`（`>= 0.8 × 48 kHz`）。
  - 96 kHz、能量止于 30 kHz → `UNCERTAIN`。
  - 全静音或极短文件 → `UNCERTAIN` 且 `cutoff_khz is None`。
- 若实测阈值与合成样本有偏差，只允许调整 `analyzer.py` 顶部常数/平滑方式，并用上述用例重新校准；不得跳过判定分档。

### 11.2 compliance 测试

必须覆盖：

1. 44.1 kHz 192 kbps MP3（无来源记录）：5 条全 PASS、总判定 `COMPLIANT`。
2. 44.1 kHz 256 kbps MP3：`BITRATE_MAX=FAIL`、总判定 `NON_COMPLIANT`。
3. `.ogg` 中装 Opus：`FORMAT=FAIL`、`BITRATE_MAX=UNKNOWN`、总判定 `NON_COMPLIANT`。
4. 96 kHz 的 Ogg Vorbis：`SAMPLE_RATE_MAX=FAIL`。
5. 44.1 kHz 96 kbps MP3（无来源记录）：`BITRATE_MIN_OR_HIGHEST_SOURCE=UNKNOWN`、总判定 `NEEDS_REVIEW`。
6. 带有效来源记录的合规输出：5 条全 PASS、总判定 `COMPLIANT`；`NO_UP_ENCODING` 的说明符合 6.6 示例格式（升频检查文案）。
7. 来源记录哈希与文件不符：等同无来源记录，`provenance_used=False`（44.1 kHz 时规则 5 仍为 PASS）。
8. 构造 5 种 `UpsampleVerdict`：`STANDARD_RATE` / `NO_EVIDENCE` → `PASS`；`SUSPECTED_44_OR_LOWER` / `SUSPECTED_48` → `FAIL`；`UNCERTAIN` → `UNKNOWN`（有/无 `cutoff_khz` 两类均覆盖）。
9. 来源记录不参与规则 5：来源记录显示上采样或向上编码（如 44100→48000、有损 128→160），只要升频结论为 `STANDARD_RATE` 即 `PASS`；来源记录正常但升频结论疑似即 `FAIL`。
10. 来源有损 160 kbps → 输出 96 kbps：`BITRATE_MIN_OR_HIGHEST_SOURCE=FAIL`（来源达到 128 以上）。
11. 来源有损 100 kbps → 输出 96 kbps：未确认时规则 4 `UNKNOWN`，确认后 `PASS`；有效记录使总判定 `COMPLIANT`。
12. 边界：整数 128 / 192 / 208 / 48000 均按含等号通过；129/193/209 等越界失败。
13. `overall_from` 的三态优先级。

### 11.3 converter 测试

必须覆盖：

- 96 kHz WAV/FLAC → MP3：输出采样率 48000、整数码率 192、`overall == COMPLIANT`、来源记录存在且哈希匹配、临时目录已清理。
- 44.1 kHz WAV → MP3：输出采样率 44100（不得变成 48000）、整数码率 192。
- 320 kbps 44.1 kHz MP3 → MP3：输出 192 kbps；源文件哈希前后不变，未覆盖源文件。
- 已合规 192 kbps 44.1 kHz MP3 → MP3：
  - 输出目录不同于源目录：`CREATED`、`mode=copy`、输出与源字节相同（SHA-256 相同）。
  - 输出目录就是源目录：`SKIPPED_ALREADY_COMPLIANT`，不产生副本。
- 160 kbps OGG → MP3：输出整数码率 160；320 kbps MP3 → OGG：输出在 [128, 208] 且 ≤ 源整数码率；含高噪声内容时 OGG 仍 ≤208。
- 100 kbps MP3：未确认 → `SKIPPED_NOT_CONFIRMED` 且无输出；确认后 MP3 96 kbps（整批确认逻辑可在 UI 手工验证，单元测试直接传 `source_is_highest_confirmed=True`），结果 `COMPLIANT`、`fallback_used=true`。
- 自定义输出目录不存在时自动创建；同名冲突生成 `song (1).mp3` 与对应来源记录；所有 `.audio-tool-tmp-*` 被删除。
- 失败路径（损坏源、不可写目录等）：返回 `FAILED`，不留下最终文件、来源记录或临时目录；同批其他文件不受影响。
- 每次 `CREATED` 结果都用 `check_file(output)` 复核为 `COMPLIANT`。

### 11.4 界面手工验收

- 启动有/无 FFmpeg 两种环境：缺工具时提示明确，不崩溃。
- 三个页签各自添加文件/文件夹、清空、选择行看详情正常；长文件批量分析时窗口可移动、不卡死。
- 从资源管理器拖入音频文件到文件列表：悬停时列表区域变色并显示松开提示，移出恢复；松开后文件加入列表并去重，非音频/文件夹内音频的过滤符合 9 节说明；拖放后按钮添加与检查功能不受影响。
- 升频页对 96 kHz 样本显示频谱与合理结论，对 44.1 kHz 样本显示“标准采样率”。
- 规则检查页能区分“合规 / 不合规 / 待确认”，详情包含 5 条依据。
- 转换页：输出框留空时输出到各源文件旁 `converted/`；改成自定义目录后全部输出到该目录；`浏览` 和 `打开` 均可用。
- 低于 128 kbps 的源弹一次确认；取消只跳过这些文件；运行中控件禁用；完成后行内结果正确。
- 转换后到规则检查页复核，本工具生成的文件为“合规”。

### 11.5 音频下载工具测试

- 自动化测试（不联网、不依赖 Tkinter）：链接解析（单曲 / 歌单 / `#/` 页面链接 / 分享文案 / 裸短链 / 无效输入 / 短链网络错误）、Cookie 解析、weapi/eapi 加密与解密、扩展名与文件名清理、重名与预留去重、`fetch_song_url` 的试听与无链接处理、音质 `level` 透传与 `sky` 的 `immerseType=c51`、歌单解析（`trackIds` 与详情回退）、流式下载写入 `.part` 后原子替换、取消 / 出错清理半成品与预留项、不覆盖已有文件；8 档音质顺序 / 默认第 5 项 Hi-Res、`settings.json` 中下载目录持久化、四语言下载文案键 / 占位符对齐、`_dl_prepare_worker` / `_dl_worker` 音质透传、`_dl_info_text` 信息格式化、`_reveal_in_explorer` 调用参数、预览按钮启用规则与播放 / 暂停 / 续播 / 重播 / 播完复位状态机、定时刷新进度与拖动中不覆盖、进度条拖拽定位（播放中重启 / 暂停中仅定位 / 拖到末尾停止并复位）、音量调节（拖动只刷百分比 / 松手按当前位置续播 / 暂停与空闲仅记录并延续到下一首）与 `_fmt_clock`；`audio_preview` 的临时 WAV 解码与缓存、按偏移与音量渲染缓存切片（0 偏移满音量直用原 WAV、音量缩放幅值、静音、单文件覆盖复用）、`play` 先停止再异步播放、缺失 / 损坏 / FFmpeg 错误、非 Windows 提示、临时目录清理。
- 手工验收：点击工具栏淡粉色渐变按钮进入下载页，返回后文件列表状态不变；下载页副标题仅显示“目前仅支持网易云音乐单曲与歌单”；音质下拉框 8 档默认 Hi-Res，切换不同音质下载并按返回结果为准；单曲与歌单（含分享文案和 `163cn.tv` 短链）可下载到指定目录，目录被记住；填写 Cookie 可下载会员 / 无损曲目且 Cookie 不落盘；下载中取消可立即停止并清理 `.part`；下载完成的本地文件可用播放 / 暂停 / 重播图标按钮与双击预览，暂停后播放从暂停位置续播、重播从头开始，切换歌曲 / 重新下载 / 关闭窗口会正确停止；预览进度条显示 `当前 / 总时长` 并每 200 ms 刷新，播放中与暂停中均可点击 / 拖动定位、键盘 ←/→ 微调，拖到末尾停止并复位；音量滑条拖动时百分比实时变化，松手后播放中立即按新音量续播、暂停 / 空闲时记录并用于下次播放；分享链接 / 保存到 / Cookie 三个输入框右键可剪切 / 复制 / 粘贴 / 全选（按选区、剪贴板与文本状态启用，禁用时无菜单）；下载列表序号 / 歌曲 / 歌手 / 状态 / 进度及表头居中显示；右键查看音频信息（含已完成文件规格）与在资源管理器中定位文件正常，未完成 / 缺失文件有合理禁用或提示；试听片段有明确标记与提示；深色 / 浅色主题与四语言切换下下载页布局、滑条、按钮提示与右键菜单文案正常。

---

## 12. 建议实现顺序

1. 建项目骨架与 `requirements.txt`（`numpy`、`tkinterdnd2`）；实现 FFmpeg 定位与编码器检查。
2. 实现 `analyzer.py`：`probe_media`、`measure_avg_bitrate_kbps`、`sha256_file` 及对应测试。
3. 实现频谱解码、STFT、截止频率和升频判定及对应测试。
4. 实现来源记录读写、`compliance.py` 五条规则与总判定及对应测试。
5. 实现 `converter.py`：MP3 → OGG（ABR/VBR 复测循环）→ 复制模式 → 临时目录/发布/来源记录/失败清理及对应测试。
6. 实现 `app.py` 三页签、线程队列、输出路径控件、低码率确认与状态更新。
7. 跑全部测试与界面手工验收；最后再考虑 PyInstaller 打包（将 ffmpeg/ffprobe 放 `bin/`，注意 FFmpeg 与编码器许可）。

在完成第 1–4 步前不要开始写界面；核心测量与规则状态必须先被测试固定。

---

## 13. 集中常量与已确定口径

建议集中定义（值已确认）：

| 常量 | 值 |
|---|---|
| 目标格式 | `mp3`（.mp3）、`ogg_vorbis`（.ogg，Vorbis，不是 Opus） |
| 码率上限 | MP3 192 kbps；Ogg Vorbis 208 kbps |
| 码率下限 | 128 kbps（仅在存在该质量以上源时） |
| 采样率上限 | 48000 Hz |
| OGG 目标码率 | 默认目标 192 kbps（不贴 208 上限），实际以复测为准 |
| MP3 模式 | CBR，档位见 8.5 |
| 升频截止阈值 | 相对峰值 -85 dB；44.1 档 ≤23.0 kHz；48 档 ≤25.5 kHz；无迹象 ≥0.80×Nyquist |
| 分析取样 | ≤60 s 整首；否则 20%/50%/80% 处各 20 s |
| 升频 PSD 聚合 | 静音门限 -60 dBFS；有效帧 90 百分位；1/6 倍频程平滑 |
| 并发转换 | `min(4, max(1, os.cpu_count() or 2))` 个 worker |
| 并发下载 | `min(4, 曲目总数)` 个 worker（歌单固定模式 2 多线程） |
| 下载失败重试 | 网络 / HTTP / API 类错误最多 3 次（退避 0.8s、1.6s） |
| 预览格式 | FFmpeg 解码为 44.1 kHz / 2 声道 / 16-bit PCM 临时 WAV，`winsound` 异步播放；暂停续播时按偏移生成临时 WAV 切片 |
| 下载音质 | 8 档：standard / higher / exhigh / lossless / hires（默认）/ jyeffect / sky / jymaster |
| 清理策略 | 只发布合规结果；临时目录在 `dest_dir` 下并在 finally 删除 |

已确认的业务口径：

1. 平均码率 = 音频流包字节数 × 8 ÷ 时长 ÷ 1000，不计非音频开销；四舍五入到整数 kbps 后比较；显示保留 1 位小数。
2. “不得向上编码”依据升频检查结果：未发现升频即通过，疑似升频即未通过，无法确定则待确认；不再依据来源记录比较。
3. 源低于 128 kbps 时，转换前必须由用户确认它是最高可用源；确认前只可跳过，不得悄悄输出。
4. 转换质量选择自动化：没有质量下拉框，取规则允许范围内尽可能高的质量。
5. 不持久化设置（输出路径、质量档位、主题等），不联网，不下载；**音频文件列表**与**界面语言**除外，会持久化（见 9.4）。

---

## 14. 已知限制与注意事项

- 升频检查是统计证据，不是鉴定；真实高解析录音也可能因录音链带限被判“疑似”。不要把疑似写成“确定”。
- 合规模块第 5 条依据升频检查的频谱统计结论，不校验来源记录；≤48 kHz 标准采样率文件不做频谱阈值判定、直接通过，因此无法识别无来源记录时的码率向上编码（如 128→192 kbps）。
- 工具无法知道用户是否还拥有更好的源；“最高质量源”只在源码率低于 128 kbps 时由用户明确确认，并记录在来源记录中。
- 来源记录不是防篡改凭证；哈希只用于防止文件被修改后误用旧记录。
- 有损源转有损格式必然二次损失；工具给出提示但仍允许（规则并未禁止），并在 128 kbps 以上时不得越过源码率。
- OGG Vorbis 的有损 128 kbps 源转 OGG 时合格区间可能退化为单点 128（整数）；无法命中时按失败处理，不得放宽规则。
- 平均码率口径若与外部审核工具（例如按整个文件大小 ÷ 时长）不同，可能有 1% 左右差异；本工具按第 5.2 节口径执行，并在转换目标上留有余量（OGG 上限 208，目标约 192）。
- 不检查位深填充、有损转无损、BPM/调性等；这些不在 v1 范围内。

---

*文档结束。实现中若需改变任何规则口径、阈值、状态语义、输出策略或来源记录 schema，请先更新本文档，再改代码与测试。*

