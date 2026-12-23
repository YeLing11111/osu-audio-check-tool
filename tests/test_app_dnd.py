from pathlib import Path

import app as appmod


def test_collect_drop_paths_filters_audio_and_scans_folders(tmp_path: Path):
    mp3 = tmp_path / "song.mp3"
    mp3.write_bytes(b"x")
    upper_ogg = tmp_path / "Voice.OGG"
    upper_ogg.write_bytes(b"x")
    txt = tmp_path / "notes.txt"
    txt.write_text("x", encoding="utf-8")
    missing = tmp_path / "missing.mp3"

    folder = tmp_path / "album"
    nested = folder / "cd1"
    nested.mkdir(parents=True)
    flac = nested / "track.flac"
    flac.write_bytes(b"x")
    (folder / "cover.jpg").write_bytes(b"x")

    result = appmod.collect_drop_paths([
        str(mp3), str(txt), str(upper_ogg), str(folder), str(missing), "",
    ])
    assert result == [mp3, upper_ogg, flac]


def test_collect_drop_paths_ignores_non_audio_only(tmp_path: Path):
    txt = tmp_path / "a.txt"
    txt.write_text("x", encoding="utf-8")
    empty = tmp_path / "empty"
    empty.mkdir()
    assert appmod.collect_drop_paths([str(txt), str(empty)]) == []
