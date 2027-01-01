import json

from indiaopendata.prune import keep_latest


def cached(root, name, key, files):
    folder = root / name
    folder.mkdir(parents=True)
    for f in files:
        (folder / f).write_text(f)
    entries = [{"fetched_at": f"2026-12-{i + 1:02d}", "sha256": f, "file": f, "url": key} for i, f in enumerate(files)]
    (folder / "index.json").write_text(json.dumps(entries))
    return folder


def test_old_list_copies_move_to_the_archive(tmp_path):
    cache, archive = tmp_path / "cache", tmp_path / "archive"
    listing = cached(cache, "a", "notifications:2026:0", ["1.html", "2.html"])
    document = cached(cache, "b", "https://rbi.org.in/Scripts/NotificationUser.aspx?Id=1", ["1.html", "2.html"])
    assert keep_latest(cache, lambda key: key.startswith("notifications:"), archive) == 1
    assert sorted(p.name for p in listing.iterdir()) == ["2.html", "index.json"]
    assert [e["file"] for e in json.loads((listing / "index.json").read_text())] == ["2.html"]
    assert len(json.loads((document / "index.json").read_text())) == 2
    # The old copy is kept, with a record of what it was.
    assert (archive / "a" / "1.html").read_text() == "1.html"
    [entries] = list(archive.glob("entries-*.jsonl"))
    record = json.loads(entries.read_text())
    assert record["folder"] == "a" and record["url"] == "notifications:2026:0" and record["file"] == "1.html"


def test_without_an_archive_nothing_is_removed(tmp_path):
    listing = cached(tmp_path, "a", "notifications:2026:0", ["1.html", "2.html"])
    assert keep_latest(tmp_path, lambda key: True, None) == 0
    assert sorted(p.name for p in listing.iterdir()) == ["1.html", "2.html", "index.json"]
