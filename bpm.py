"""bpm.py — BPM 检测（调用 TimingAnalyz C# 工具）。

用法：TimingAnalyz.exe <audio file path>；stdout 形如：
    Most probable BPM is 133 (161 samples)
    Other options are:
    100 BPM (121 samples)
    134 BPM (91 samples)
我们只需要 (tempo, count) 对。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

# C# 原版 TimingAnalyz 的可执行文件路径（本机专用）
BPM_EXE = r"E:\Web Download\TimingAnalyz-master\TimingAnalyz\bin\Debug\net6.0\TimingAnalyz.exe"

# 第一行：Most probable BPM is 133 (161 samples)
# （tempo < 110 时可能带 ", or double as N" 后缀，这里只取第一行的 tempo/count）
_TOP_RE = re.compile(r"Most probable BPM is\s+(\d+)(?:\s*,\s*or double as\s+(\d+))?\s+\((\d+)\s+samples\)")
# 其余行：100 BPM (121 samples)
_OTHER_RE = re.compile(r"(\d+)\s+BPM\s+\((\d+)\s+samples\)")


def analyze_bpm(path: Path) -> list[tuple[int, int]] | None:
    """运行 C# 工具，返回 (tempo, count) 列表（最多 5 组）。

    工具或文件不存在时返回 None；stdout 里没有 BPM 行时返回 []。
    """
    path = Path(path)
    if not path.is_file():
        return None
    try:
        cp = subprocess.run([BPM_EXE, str(path)], capture_output=True,
                             text=True, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        # 工具不存在（FileNotFoundError）或启动失败
        return None
    pairs: list[tuple[int, int]] = []
    for line in (cp.stdout or "").splitlines():
        s = line.strip()
        if not s:
            continue
        m = _TOP_RE.search(s)
        if m is not None:
            pairs.append((int(m.group(1)), int(m.group(3))))
            continue
        m = _OTHER_RE.search(s)
        if m is not None:
            pairs.append((int(m.group(1)), int(m.group(2))))
    return pairs[:5]
