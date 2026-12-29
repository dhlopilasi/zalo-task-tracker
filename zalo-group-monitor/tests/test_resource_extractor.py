from src.processing.resource_extractor import extract_resources, resource_key


def test_finds_urls_and_strips_trailing_punctuation():
    res = extract_resources("Folder đây nhé: https://drive.google.com/drive/folders/1AbC_xyz?usp=sharing.")
    assert len(res) == 1
    r = res[0]
    assert r["kind"] == "Thư mục"
    assert r["key"] == "gdrive:1AbC_xyz"
    assert r["url"].endswith("1AbC_xyz?usp=sharing")


def test_google_doc_variants_share_one_key():
    a = resource_key("https://docs.google.com/spreadsheets/d/1XyZ/edit#gid=0")
    b = resource_key("https://docs.google.com/spreadsheets/d/1XyZ/edit?usp=sharing")
    assert a == b == "gdrive:1XyZ"


def test_drive_file_open_id():
    assert resource_key("https://drive.google.com/open?id=1Q9") == "gdrive:1Q9"
    assert resource_key("https://drive.google.com/file/d/1Q9/view") == "gdrive:1Q9"


def test_kinds():
    kinds = {r["kind"] for r in extract_resources(
        "https://docs.google.com/document/d/1/edit https://docs.google.com/spreadsheets/d/2/edit "
        "https://docs.google.com/presentation/d/3 https://www.figma.com/design/ABC/Brand "
        "https://forms.gle/xyz https://example.com/page")}
    assert kinds == {"Tài liệu", "Bảng tính", "Trình chiếu", "Thiết kế", "Biểu mẫu", "Khác"}


def test_tracking_params_removed_from_key():
    assert resource_key("https://example.com/a?utm_source=zalo&id=3") == "https://example.com/a?id=3"


def test_title_from_context():
    r = extract_resources("Bộ nhận diện thương hiệu mới: https://www.figma.com/design/ABC/Brand")[0]
    assert r["title"] == "Bộ nhận diện thương hiệu mới"


def test_title_falls_back_to_domain_and_path():
    r = extract_resources("https://example.com/bao-gia-2027")[0]
    assert r["title"] == "example.com/bao-gia-2027"


def test_attachments():
    res = extract_resources("", attachments=[{"name": "Hop dong Q1.pdf", "size": "1.2 MB"}])
    assert res[0]["kind"] == "Tài liệu" and res[0]["key"] == "file:hop dong q1.pdf|1.2 MB"
    assert res[0]["title"] == "Hop dong Q1.pdf"


def test_explicit_links_are_merged_without_duplicates():
    res = extract_resources("xem https://example.com/x", links=["https://example.com/x", "https://example.com/y"])
    assert sorted(r["key"] for r in res) == ["https://example.com/x", "https://example.com/y"]
