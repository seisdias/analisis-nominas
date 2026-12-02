"""Only a registered, authorized and byte-verified PDF may be offered."""

from contextlib import contextmanager
from hashlib import sha256
from types import SimpleNamespace

import pytest

from src.payroll_detail import verified_pdf
from tests.unit.test_net_breakdown import net_fixture


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "restricted",
        "no_root",
        "wrong_version",
        "missing",
        "outside",
        "symlink",
        "hash",
        "size",
        "mime",
        "corpus",
        "ambiguous_location",
    ],
)
def test_original_pdf_requires_registered_verified_location(tmp_path, monkeypatch, case):
    document = net_fixture()[0]
    version = document.provenance[0].version_id
    root = tmp_path / "authorized"
    root.mkdir()
    data = b"%PDF-1.4\nSynthetic fixture only\n%%EOF"
    pdf = root / "original.pdf"
    pdf.write_bytes(data)
    source = SimpleNamespace(
        sha256=sha256(data).hexdigest(), byte_size=len(data), media_type="application/pdf"
    )
    locations = [{"corpus_id": document.corpus_id, "relative_path": "original.pdf"}]
    if case == "hash":
        source.sha256 = "0" * 64
    if case == "size":
        source.byte_size += 1
    if case == "mime":
        source.media_type = "text/plain"
    if case == "corpus":
        locations[0]["corpus_id"] = "other"
    if case == "ambiguous_location":
        locations *= 2
    if case == "missing":
        pdf.unlink()
    if case in ("outside", "symlink"):
        outside = tmp_path / "outside.pdf"
        outside.write_bytes(data)
        if case == "outside":
            locations[0]["relative_path"] = "../outside.pdf"
        else:
            pdf.unlink()
            pdf.symlink_to(outside)
    original = {
        "version": SimpleNamespace(version_id=version),
        "locations": locations,
        "source_file": source,
    }

    @contextmanager
    def inspector(_):
        yield SimpleNamespace(document=lambda identity: {"versions": [original]})

    monkeypatch.setattr("src.payroll_detail.open_inspector", inspector)
    result = verified_pdf(
        tmp_path / "synthetic.sqlite",
        None if case == "no_root" else root,
        document,
        "other" if case == "wrong_version" else version,
        restricted=case == "restricted",
    )
    assert result == (data if case == "valid" else None)
