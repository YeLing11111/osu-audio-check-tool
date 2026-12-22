import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from analyzer import AudioError, check_encoders, find_tool  # noqa: E402


def _ffmpeg_available() -> bool:
    try:
        find_tool("ffmpeg")
        find_tool("ffprobe")
        ok, _missing = check_encoders()
        return ok
    except AudioError:
        return False


_FFMPEG_OK = _ffmpeg_available()


@pytest.fixture(scope="session")
def ffmpeg_ok():
    if not _FFMPEG_OK:
        pytest.skip("FFmpeg 或所需编码器（libmp3lame/libvorbis）不可用")
    return True
