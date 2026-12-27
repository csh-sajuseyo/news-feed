"""append 도중 끊긴 줄·객체 아닌 줄이 있어도 나머지는 읽는다."""
import pytest

from news_feed import store


def row(i):
    return ('{"id":"%s"}\n' % i).encode()


HALF = b'{"id":"b","title":"\xed\x95'    # 한글 한 글자 중간에서 끊김


@pytest.mark.parametrize("body,ids", [
    (row("a") + HALF, ["a"]),
    (row("a") + HALF + row("c") + row("d"), ["a", "d"]),   # 끊긴 줄에 다음 기록이 붙으면 그 한 줄만 버린다
    (row("a") + b'0\nnull\n[1]\n"x"\n', ["a"]),
])
def test_bad_lines_are_skipped(tmp_path, body, ids):
    (tmp_path / "news_events.jsonl").write_bytes(body)
    assert [r["id"] for r in store.load_events(tmp_path)] == ids


def test_non_object_label(tmp_path):
    (tmp_path / "news_events.jsonl").write_bytes(row("a"))
    (tmp_path / "labels.jsonl").write_bytes(b"0\n")
    assert [r["id"] for r in store.load_events(tmp_path)] == ["a"]
