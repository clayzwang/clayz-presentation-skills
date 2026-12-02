import json

import pytest

from packages.workflow3 import io, readers, run


def prepared_first(tmp_path, monkeypatch):
    root = tmp_path / "native"
    root.mkdir()
    inputs = tmp_path / "source"
    inputs.mkdir()

    def snapshot(name, value):
        path = inputs / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return io.snapshot(root, path)

    graph = snapshot("graph.json", {
        "pages": [{"id": "p1"}],
        "nodes": [{"id": "n1", "page_id": "p1", "text": "Public copy",
                   "content": {"selection": {"private_reason": "Author selection note"}}}],
        "semantic_review": {"private_verdict": "Author assessment"},
    })
    state = {
        "run": {"mode": "normal", "run_id": "test-run", "rules": snapshot("rules.json", {}),
                "task_request": snapshot("task.json", {"request": "Read the presentation"})},
        "stages": {"copy": {"event_sha256": "test-source", "interface": {"files": {"graph": graph}}}},
        "reviews": {},
        "packets": {},
    }
    monkeypatch.setattr(run, "state", lambda _: state)
    packet = tmp_path / "packet"
    path = readers.prepare(root, "content", "first", packet)["packet"]
    state["packets"][("content", "first")] = io.events(root)[-1]["payload"]
    response = tmp_path / "response.json"
    response.write_text(json.dumps({"understanding": ["Public copy"], "assessment": "Read",
                                    "findings": []}), encoding="utf-8")
    host_receipt = tmp_path / "synthetic-host"
    host_receipt.write_text("Synthetic test receipt", encoding="utf-8")
    context = tmp_path / "context.json"
    context.write_text(json.dumps({"context_id": "synthetic-reader", "execution_mode": "isolated-context",
                                   "model_identity_disclosure": "Synthetic test fixture", "limitations": [],
                                   "host_receipt": str(host_receipt)}), encoding="utf-8")
    return root, path, packet, response, context


def test_first_reader_records_exact_visible_projection(tmp_path, monkeypatch):
    root, path, packet, response, context = prepared_first(tmp_path, monkeypatch)
    visible = (packet / "visible-content.json").read_text()
    assert "Public copy" in visible
    assert "Author selection note" not in visible
    assert "Author assessment" not in visible
    assert readers.record(root, path, response, context)["kind"] == "reader-first"


def test_first_reader_rejects_changed_projection_under_the_same_packet(tmp_path, monkeypatch):
    root, path, packet, response, context = prepared_first(tmp_path, monkeypatch)
    visible = packet / "visible-content.json"
    original = visible.read_bytes()
    changed = original.replace(b"Public copy", b"Hidden note")
    assert len(changed) == len(original) and changed != original
    visible.write_bytes(changed)
    with pytest.raises(ValueError, match="differs from its recorded bytes"):
        readers.record(root, path, response, context)


def test_first_packet_rejects_an_extra_author_artifact(tmp_path, monkeypatch):
    _, path, _, _, _ = prepared_first(tmp_path, monkeypatch)
    packet = io.read(path)
    packet["files"]["author_note"] = packet["files"]["visible_content"]
    with pytest.raises(ValueError, match="out-of-scope material"):
        readers.verify_prepared_files(path, packet)


def test_first_packet_rejects_outside_paths_even_when_bytes_match(tmp_path, monkeypatch):
    _, path, packet_dir, _, _ = prepared_first(tmp_path, monkeypatch)
    packet = io.read(path)
    external = tmp_path / "same-visible-content.json"
    external.write_bytes((packet_dir / "visible-content.json").read_bytes())
    packet["files"]["visible_content"]["path"] = str(external)
    with pytest.raises(ValueError, match="outside its packet"):
        readers.verify_prepared_files(path, packet)


def test_layout_packet_rejects_bytes_from_a_different_image(tmp_path):
    def reference(name, content):
        path = tmp_path / name
        path.write_bytes(content)
        return {"path": str(path), "sha256": io.digest(content), "bytes": len(content)}

    page = reference("current.png", b"current rendered page")
    packet = {
        "file_identity_version": 1,
        "phase": "first",
        "role": "layout",
        "canonical_rules": reference("rules.json", b"{}"),
        "files": {"user_request": reference("request.txt", b"read the page"),
                  "pages": [{"slide_id": "p1", **page}]},
    }
    path = tmp_path / "reader-input.json"
    readers.verify_prepared_files(path, packet)
    (tmp_path / "current.png").write_bytes(b"external image sample")
    with pytest.raises(ValueError, match="differs from its recorded bytes"):
        readers.verify_prepared_files(path, packet)
