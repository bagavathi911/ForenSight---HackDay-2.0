import os
import sqlite3
import uuid
import io

from pypdf import PdfReader

from tests.helpers import make_image, to_bytes, upload


def seed(client):
    """a1 + a2 exact copies, a3 resized (near), b unrelated."""
    img = make_image(1)
    data = to_bytes(img)
    ids = {}
    ids["a1"] = upload(client, [("a1.png", data)]).get_json()["data"]["uploaded"][0]["id"]
    ids["a2"] = upload(client, [("a2.png", data)]).get_json()["data"]["uploaded"][0]["id"]
    ids["a3"] = upload(client, [("a3.png", to_bytes(img.resize((128, 128))))]).get_json()["data"]["uploaded"][0]["id"]
    ids["b"] = upload(client, [("b.png", to_bytes(make_image(99)))]).get_json()["data"]["uploaded"][0]["id"]
    return ids


def test_health(client):
    body = client.get("/api/health").get_json()
    assert body["success"] and body["data"]["database"] == "ok"


def test_unknown_route_and_wrong_method_return_json(client):
    assert client.get("/api/nope").get_json()["error"]["code"] == "NOT_FOUND"
    assert client.post("/api/health").get_json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_cors_header(client):
    res = client.get("/api/health", headers={"Origin": "https://x.lovable.app"})
    assert "Access-Control-Allow-Origin" in res.headers


def test_schema_tables_created(app):
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"evidence", "comparisons", "clusters", "cluster_members"} <= tables


def test_missing_and_malformed_evidence_ids(client):
    missing = str(uuid.uuid4())
    for suffix in ("", "/image"):
        res = client.get(f"/api/evidence/{missing}{suffix}")
        assert res.status_code == 404 and res.get_json()["error"]["code"] == "EVIDENCE_NOT_FOUND"
    assert client.get("/api/evidence/not-a-uuid").status_code == 400
    assert client.get(f"/api/clusters/{missing}").status_code == 404
    assert client.get("/api/clusters/zzz").status_code == 400


def test_evidence_detail_fields(client):
    ids = seed(client)
    d = client.get(f"/api/evidence/{ids['a1']}").get_json()["data"]
    for key in ("id", "original_filename", "file_format", "file_size", "width", "height", "uploaded_at",
                "sha256", "phash", "dhash", "duplicate_status", "related_evidence_ids"):
        assert key in d
    assert d["duplicate_status"] == "unique"
    assert set(d["related_evidence_ids"]) == {ids["a2"], ids["a3"]}
    assert "stored_filename" not in d


def test_delete_evidence_removes_db_file_comparisons_and_rebuilds_clusters(app, client):
    ids = seed(client)
    stored = app.config["EVIDENCE_DIR"]
    row = sqlite3.connect(app.config["DATABASE_PATH"]).execute(
        "SELECT stored_filename FROM evidence WHERE id = ?", (ids["a1"],)).fetchone()
    stored_path = os.path.join(stored, row[0])

    res = client.delete(f"/api/evidence/{ids['a1']}", json={"password": "admin"})

    assert res.status_code == 200
    assert res.get_json()["data"]["id"] == ids["a1"]
    assert client.get(f"/api/evidence/{ids['a1']}").status_code == 404
    assert not os.path.exists(stored_path)
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    assert conn.execute(
        "SELECT COUNT(*) FROM comparisons WHERE evidence_id_1 = ? OR evidence_id_2 = ?",
        (ids["a1"], ids["a1"])).fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM cluster_members WHERE evidence_id = ?", (ids["a1"],)).fetchone()[0] == 0
    assert client.get("/api/evidence").get_json()["data"]["total"] == 3


def test_delete_evidence_validation_and_not_found(client):
    assert client.delete("/api/evidence/not-a-uuid").status_code == 400
    missing = str(uuid.uuid4())
    res = client.delete(f"/api/evidence/{missing}", json={"password": "admin"})
    assert res.status_code == 404
    assert res.get_json()["error"]["code"] == "EVIDENCE_NOT_FOUND"


def test_list_evidence_filters_and_pagination(client):
    seed(client)
    data = client.get("/api/evidence").get_json()["data"]
    assert data["total"] == 4
    assert client.get("/api/evidence?status=exact_duplicate").get_json()["data"]["total"] == 1
    assert client.get("/api/evidence?q=a3").get_json()["data"]["total"] == 1
    assert len(client.get("/api/evidence?limit=2").get_json()["data"]["items"]) == 2
    assert client.get("/api/evidence?limit=abc").status_code == 400
    assert client.get("/api/evidence?status=bogus").status_code == 400


def test_dashboard_counts_are_consistent(client):
    seed(client)
    s = client.get("/api/dashboard/stats").get_json()["data"]
    assert s["total_evidence"] == 4
    assert s["exact_duplicate_count"] == 1 and s["near_duplicate_count"] == 1
    assert s["unique_evidence_count"] == 2
    assert s["total_evidence"] == s["unique_evidence_count"] + s["exact_duplicate_count"] + s["near_duplicate_count"]
    assert s["similarity_group_count"] == 1 and s["exact_duplicate_group_count"] == 1
    assert len(s["recent_uploads"]) == 4 and "definitions" in s


def test_empty_dashboard(client):
    s = client.get("/api/dashboard/stats").get_json()["data"]
    assert s["total_evidence"] == 0 and s["similarity_group_count"] == 0 and s["recent_uploads"] == []


def test_clusters_list_and_detail(client):
    ids = seed(client)
    items = client.get("/api/clusters").get_json()["data"]["items"]
    assert len(items) == 1 and items[0]["size"] == 3
    assert set(items[0]["member_ids"]) == {ids["a1"], ids["a2"], ids["a3"]}
    assert ids["b"] not in items[0]["member_ids"]
    detail = client.get(f"/api/clusters/{items[0]['id']}").get_json()["data"]
    assert detail["cluster_type"] == "near_duplicates" and len(detail["relationships"]) == 3


def test_cluster_id_is_stable_when_cluster_grows(client):
    img = make_image(1)
    upload(client, [("a.png", to_bytes(img))])
    upload(client, [("b.png", to_bytes(img))])
    first = client.get("/api/clusters").get_json()["data"]["items"][0]["id"]
    upload(client, [("c.jpg", to_bytes(img, "JPEG", quality=30))])
    items = client.get("/api/clusters").get_json()["data"]["items"]
    assert len(items) == 1 and items[0]["id"] == first and items[0]["size"] == 3


def test_exact_only_cluster_type(client):
    data = to_bytes(make_image(1))
    upload(client, [("a.png", data), ("b.png", data)])
    c = client.get("/api/clusters").get_json()["data"]["items"][0]
    assert c["cluster_type"] == "exact_duplicates"


def test_duplicates_endpoint(client):
    seed(client)
    d = client.get("/api/duplicates").get_json()["data"]
    assert len(d["exact_duplicate_groups"]) == 1 and d["exact_duplicate_groups"][0]["count"] == 2
    assert d["near_duplicate_pairs"]["total"] >= 1


def test_similarities_filters(client):
    ids = seed(client)
    data = client.get("/api/similarities").get_json()["data"]
    assert data["total"] == 3                              # No Match hidden by default
    assert all(i["classification"] != "No Match" for i in data["items"])
    item = data["items"][0]
    for key in ("evidence_id_1", "evidence_id_2", "filename_1", "filename_2", "sha256_match",
                "phash_distance", "dhash_distance", "similarity_score", "classification"):
        assert key in item
    assert item["evidence_id_1"] != item["evidence_id_2"]
    assert client.get("/api/similarities?classification=Exact Duplicate").get_json()["data"]["total"] == 1
    assert client.get("/api/similarities?include_no_match=true").get_json()["data"]["total"] == 6
    assert client.get(f"/api/similarities?evidence_id={ids['b']}&include_no_match=true").get_json()["data"]["total"] == 3
    assert client.get("/api/similarities?classification=Bogus").status_code == 400
    assert client.get("/api/similarities?min_score=abc").status_code == 400


def test_compare_endpoint(client):
    ids = seed(client)
    r = client.get(f"/api/compare?evidence_id_1={ids['a1']}&evidence_id_2={ids['a2']}").get_json()["data"]
    assert r["classification"] == "Exact Duplicate"
    assert client.get(f"/api/compare?evidence_id_1={ids['a1']}&evidence_id_2={ids['a1']}").status_code == 400
    assert client.get(f"/api/compare?evidence_id_1={ids['a1']}").status_code == 400
    assert client.get(f"/api/compare?evidence_id_1={ids['a1']}&evidence_id_2={uuid.uuid4()}").status_code == 404


def test_report_export(client):
    seed(client)
    res = client.get("/api/reports/export?download=true")
    assert "attachment" in res.headers["Content-Disposition"]
    r = res.get_json()["data"]
    assert r["report_id"] and r["generated_at"] and "PRELIMINARY" in r["disclaimer"]
    assert r["summary"]["total_evidence"] == 4
    assert len(r["exact_duplicate_groups"]) == 1 and len(r["near_duplicate_groups"]) == 1
    assert len(r["evidence_metadata"]) == 4 and r["similarity_comparisons"]["total"] == 3
    assert "stored_filename" not in str(r)


def test_pdf_and_csv_report_exports(client):
    seed(client)
    pdf = client.get("/api/reports/export?format=pdf&download=true")
    assert pdf.status_code == 200
    assert pdf.mimetype == "application/pdf"
    assert "attachment" in pdf.headers["Content-Disposition"]
    assert pdf.data.startswith(b"%PDF-")
    pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf.data)).pages)
    assert "FORENSIGHT AI" in pdf_text
    assert "Investigation Summary" in pdf_text
    assert "Evidence Metadata" in pdf_text
    assert "Exact Duplicate Groups" in pdf_text
    assert "Near-Duplicate and Potential-Match Results" in pdf_text
    assert "Technical Limitations and Forensic Disclaimer" in pdf_text
    assert "a1.png" in pdf_text and "a2.png" in pdf_text

    csv_res = client.get("/api/reports/export?format=csv&download=true")
    assert csv_res.status_code == 200
    assert csv_res.mimetype == "text/csv"
    assert "attachment" in csv_res.headers["Content-Disposition"]
    text = csv_res.data.decode("utf-8-sig")
    assert "Evidence ID" in text and "SHA-256" in text
    assert "Exact Duplicate" in text
    assert "Near Duplicate" in text
    assert "a1.png" in text and "a2.png" in text
    assert "Exact Duplicate" in text

    assert client.get("/api/reports/export?format=bogus").status_code == 400


def test_rebuild_applies_new_thresholds(app, client):
    seed(client)
    assert client.get("/api/clusters").get_json()["data"]["items"][0]["size"] == 3
    app.config["HIGH_SIMILARITY_MAX_DISTANCE"] = 64      # everything becomes a near duplicate
    app.config["POTENTIAL_MATCH_MAX_DISTANCE"] = 64
    res = client.post("/api/clusters/rebuild").get_json()["data"]
    assert res["comparisons_reclassified"] >= 1 and res["cluster_count"] == 1
    assert client.get("/api/clusters").get_json()["data"]["items"][0]["size"] == 4


def test_oversized_request_returns_json_413(app, client):
    app.config["MAX_CONTENT_LENGTH"] = 1000
    res = upload(client, [("a.png", to_bytes(make_image(1)))])
    assert res.status_code == 413 and res.get_json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_frontend_is_served(client):
    res = client.get("/")
    assert res.status_code == 200 and b"ForenSight" in res.data
    assert "no-store" in res.headers["Cache-Control"]
