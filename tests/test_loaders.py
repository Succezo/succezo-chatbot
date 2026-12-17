from app.rag.loaders import load_document


def test_txt_and_md_loader():
    docs = load_document("notes.md", b"# Title\n\nHello world.")
    assert docs and "Hello world" in docs[0][0]
    assert docs[0][1]["source"] == "notes.md"


def test_html_loader_strips_tags():
    docs = load_document("page.html", b"<html><body><p>Hello <b>there</b></p></body></html>")
    assert docs and "Hello" in docs[0][0] and "<b>" not in docs[0][0]


def test_unsupported_type_raises():
    try:
        load_document("file.exe", b"junk")
    except ValueError as e:
        assert "Unsupported" in str(e)
    else:
        raise AssertionError("expected ValueError")
