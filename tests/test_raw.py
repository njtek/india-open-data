import gzip
from datetime import UTC, datetime

import pytest

from indiaopendata.raw import keep, keep_json, keeping, params_key, safe_key

T1 = datetime(2027, 1, 1, 6, 0, tzinfo=UTC)
T2 = datetime(2027, 1, 2, 6, 0, tzinfo=UTC)


def test_same_answer_is_kept_once_and_a_change_adds_a_version(tmp_path):
    first = keep(tmp_path, "a/b", b"one", now=T1)
    assert first is not None and gzip.decompress(first.read_bytes()) == b"one"
    assert keep(tmp_path, "a/b", b"one", now=T2) is None
    second = keep(tmp_path, "a/b", b"two", now=T2)
    assert second is not None and second.name.startswith("20270102T060000Z-")
    assert len(list((tmp_path / "a" / "b").glob("*.gz"))) == 2
    # Back to the first answer: still a change from the newest, so it is kept again.
    assert keep(tmp_path, "a/b", b"one", now=datetime(2027, 1, 3, tzinfo=UTC)) is not None


def test_keys_stay_inside_the_folder():
    assert safe_key("../../etc/x y") == "etc/x_y"
    assert params_key("p/q", {"b": 2, "a": "x"}) == "p/q/a=x_b=2"
    with pytest.raises(ValueError):
        safe_key("../..")


def test_keeping_saves_each_answer(tmp_path):
    get = keeping(lambda path, params: {"rows": [params["m"]]}, tmp_path)
    assert get("r", {"m": 1}) == {"rows": [1]}
    get("r", {"m": 1})
    get("r", {"m": 2})
    assert len(list(tmp_path.rglob("*.json.gz"))) == 2
    assert keep_json(tmp_path, "r/m=1", {"rows": [1]}) is None
