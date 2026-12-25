"""Encryption, auditing and removing active content."""

from __future__ import annotations

import io

import pytest

from bpypdf import PasswordType, PdfReader, PdfWriter, UserAccessPermissions, errors
from samples import hostile, line, pages

pypdf = pytest.importorskip("pypdf")


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("algorithm", ["AES-256", "AES-128"])
def test_encrypt_round_trip(writer, algorithm, compact):
    writer.add_metadata({"/Title": "Top secret"})
    writer.add_attachment("a.txt", b"plans")
    writer.encrypt("user", "owner", algorithm=algorithm)
    data = writer.to_bytes(compact=compact)
    for hidden in (b"Top secret", b"plans", b"First page"):
        assert hidden not in data
    for password, kind in (("user", PasswordType.USER_PASSWORD), ("owner", PasswordType.OWNER_PASSWORD)):
        r = PdfReader(data)
        assert r.is_encrypted and r.encryption_method == algorithm
        with pytest.raises(errors.FileNotDecryptedError):
            r.pages[0].extract_text()
        assert not r.decrypt("wrong") and r.decrypt(password) == kind
        assert r.pages[0].extract_text() == "First page"
        other = pypdf.PdfReader(io.BytesIO(data), strict=True)
        assert other.decrypt(password) == int(kind)
        assert other.metadata.title == "Top secret" and other.attachments["a.txt"] == [b"plans"]
        assert [p.extract_text() for p in other.pages] == ["First page", "Second page", "Third page"]


@pytest.mark.parametrize("algorithm", ["RC4-40", "RC4-128", "AES-128", "AES-256-R5", "AES-256"])
def test_reading_what_pypdf_encrypts(three, algorithm):
    w = pypdf.PdfWriter(clone_from=io.BytesIO(three))
    w.encrypt("us", "ow", algorithm=algorithm)
    f = io.BytesIO()
    w.write(f)
    for password in ("us", "ow"):
        assert PdfReader(f.getvalue(), password=password).extract_text()[2] == "Third page"
    with pytest.raises(errors.WrongPasswordError):
        PdfReader(f.getvalue(), password="no")


def test_passwords_beyond_ascii(writer):
    writer.encrypt("pässwörd🔑")
    data = writer.to_bytes()
    assert PdfReader(data, password="pässwörd🔑").pages[0].extract_text() == "First page"
    writer.encrypt("pässwörd", algorithm="AES-128")
    assert PdfReader(writer.to_bytes(), password="pässwörd").pages[0].extract_text() == "First page"
    with pytest.raises(ValueError, match="AES-256"):
        writer.encrypt("🔑", algorithm="AES-128")


def test_weak_algorithms_are_refused(writer):
    for name in ("RC4-40", "RC4-128", "none", ""):
        with pytest.raises(ValueError):
            writer.encrypt("x", algorithm=name)


def test_permissions_and_empty_password(writer):
    writer.encrypt("", "owner", permissions_flag=UserAccessPermissions.PRINT | UserAccessPermissions.EXTRACT)
    r = PdfReader(writer.to_bytes())
    assert r.pages[0].extract_text() == "First page"
    p = r.user_access_permissions
    assert UserAccessPermissions.PRINT in p and UserAccessPermissions.MODIFY not in p
    assert PdfReader(PdfWriter().to_bytes()).user_access_permissions is None


def test_two_encryptions_never_look_alike(three):
    a, b = (PdfWriter(clone_from=three) for _ in range(2))
    for w in (a, b):
        w.encrypt("same", "same")
    assert a.to_bytes() != b.to_bytes() != b.to_bytes()


def test_saving_a_decrypted_document_removes_encryption(writer):
    writer.encrypt("x")
    plain = PdfWriter(clone_from=PdfReader(writer.to_bytes(), password="x")).to_bytes()
    assert not PdfReader(plain).is_encrypted and b"/Encrypt" not in plain


def test_a_locked_document_gives_nothing_away(writer):
    writer.encrypt("x")
    r = PdfReader(writer.to_bytes())
    for act in (
        lambda: r.metadata,
        r.audit,
        lambda: len(r.pages),
        lambda: PdfWriter().append(r),
        lambda: PdfWriter(clone_from=r).to_bytes(),
    ):
        with pytest.raises(errors.FileNotDecryptedError):
            act()


def test_audit_finds_everything():
    r = PdfReader(hostile())
    found = r.audit()
    kinds = {f.kind for f in found}
    assert kinds >= {"open-action", "javascript", "trigger", "launch", "submit-form", "link", "multimedia", "embedded-file", "xfa"}
    details = {f.detail for f in found if f.kind == "javascript"}
    assert details >= {"app.alert(1)", "closing()", "boot()", "next()", "page()"}
    assert {f.detail for f in found if f.kind == "launch"} == {"cmd.exe"}
    assert all(f.severity == "high" for f in found if f.kind in ("javascript", "launch", "open-action"))
    assert all(f.severity in ("high", "medium", "info") for f in found)


def test_audit_of_a_plain_document_is_empty(reader):
    assert reader.audit() == []


def test_audit_counts_revisions(three):
    start = three.rindex(b"xref\n0")
    update = b"xref\n0 0\ntrailer\n<</Size 16/Root 1 0 R/Prev %d>>\nstartxref\n%d\n%%%%EOF\n" % (start, len(three))
    assert [f.kind for f in PdfReader(three + update).audit()] == ["revisions"]


def test_sanitize():
    w = PdfWriter(clone_from=hostile())
    removed = w.sanitize()
    assert {"javascript", "open-action", "trigger", "launch", "embedded-file", "multimedia", "xfa"} <= set(removed)
    data = w.to_bytes()
    for gone in (b"JavaScript", b"app.alert", b"closing()", b"cmd.exe", b"MZ payload", b"RichMedia", b"/XFA", b"next\\(", b"/AA"):
        assert gone not in data
    r = PdfReader(data, strict=True)
    assert {f.kind for f in r.audit()} == {"link"}
    assert r.extract_text() == ["Looks harmless"] and r.metadata.title == "Invoice" and r.attachments == {}
    assert w.sanitize() == {}


def test_sanitize_links_and_metadata():
    w = PdfWriter(clone_from=hostile())
    w.sanitize(links=True, metadata=True)
    data = w.to_bytes()
    assert b"example.com" not in data and b"Invoice" not in data and b"xmpmeta" not in data
    assert PdfReader(data).audit() == []


def test_sanitize_can_be_narrow():
    w = PdfWriter(clone_from=hostile())
    w.sanitize(actions=False, attachments=False, multimedia=False)
    kinds = {f.kind for f in PdfReader(w.to_bytes()).audit()}
    assert "javascript" not in kinds and {"launch", "embedded-file", "multimedia"} <= kinds


def test_scripts_cannot_hide_behind_name_escapes():
    sly = pages(line("x"), catalog="/Open#41ction 50 0 R", more={50: "<</#53/Java#53cript/#4aS(evil\\(\\))>>"})
    assert {"javascript", "open-action"} <= {f.kind for f in PdfReader(sly).audit()}
    w = PdfWriter(clone_from=sly)
    w.sanitize()
    assert b"evil" not in w.to_bytes()


def test_scripts_hidden_in_object_streams_are_found():
    w = PdfWriter(clone_from=hostile())
    packed = w.to_bytes(compact=True)
    assert b"app.alert" not in packed
    assert "app.alert(1)" in {f.detail for f in PdfReader(packed).audit()}


def test_sanitize_never_drops_a_page_that_poses_as_a_script():
    w = PdfWriter(clone_from=pages(line("Still here"), page="/S/JavaScript/JS(evil\\(\\))", catalog="/JS(evil\\(\\))"))
    assert w.sanitize() == {"javascript": 2}
    w.remove_images()
    data = w.to_bytes()
    assert b"evil" not in data
    assert PdfReader(data, strict=True).extract_text() == ["Still here"]
