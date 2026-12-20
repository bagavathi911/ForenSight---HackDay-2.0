import io
import sqlite3

from pypdf import PdfReader

from services import custody_service
from tests.helpers import make_image, to_bytes


ADMIN = {"password": "admin"}


def create_case(client, name="Custody Case"):
    return client.post("/api/cases", json={"name": name}).get_json()["data"]


def create_folder(client, case_id, name):
    return client.post(
        f"/api/cases/{case_id}/folders", json={"name": name}).get_json()["data"]


def upload(client, case_id, filename, content, folder_id=None):
    data = {"files": [(io.BytesIO(content), filename)]}
    if folder_id:
        data["folder_id"] = folder_id
    response = client.post(
        f"/api/cases/{case_id}/upload", data=data,
        content_type="multipart/form-data")
    assert response.status_code == 201
    return response.get_json()["data"]["uploaded"][0]


def custody_rows(app):
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    return conn, conn.execute(
        "SELECT * FROM custody_activities ORDER BY rowid").fetchall()


def test_custody_tracks_full_evidence_lifecycle_and_integrity(app, client):
    case = create_case(client)
    source = create_folder(client, case["id"], "Source")
    destination = create_folder(client, case["id"], "Destination")
    base = to_bytes(make_image(1))
    first = upload(client, case["id"], "first.png", base, source["id"])
    second = upload(client, case["id"], "second.png", base, source["id"])

    assert client.get(f"/api/evidence/{first['id']}").status_code == 200
    assert client.get(f"/api/evidence/{first['id']}/image").status_code == 200
    assert client.patch(
        f"/api/cases/{case['id']}/files/{first['id']}",
        json={**ADMIN, "name": "renamed.png"}).status_code == 200
    assert client.post(
        f"/api/cases/{case['id']}/files/{first['id']}/move",
        json={**ADMIN, "destination_folder_id": destination["id"]}).status_code == 200
    assert client.get(
        f"/api/compare?evidence_id_1={first['id']}&evidence_id_2={second['id']}").status_code == 200
    assert client.delete(
        f"/api/cases/{case['id']}/files/{first['id']}",
        json=ADMIN).status_code == 200

    conn, rows = custody_rows(app)
    actions = [row["action_type"] for row in rows]
    assert {
        custody_service.FILE_UPLOAD,
        custody_service.FILE_VIEW,
        custody_service.FILE_DOWNLOAD,
        custody_service.FILE_RENAME,
        custody_service.FILE_MOVE,
        custody_service.FILE_DELETE,
        custody_service.DUPLICATE_DETECTION,
        custody_service.DUPLICATE_COMPARISON,
    } <= set(actions)
    assert all(row["case_id"] == case["id"] for row in rows)
    assert all(row["occurred_at"].endswith("+00:00") for row in rows)
    assert all(row["id"] and row["entry_hash"] and row["details"] for row in rows)
    assert rows[0]["user_identity"] == "anonymous"
    rename = next(row for row in rows if row["action_type"] == custody_service.FILE_RENAME)
    assert rename["original_value"] == "first.png"
    assert rename["new_value"] == "renamed.png"
    assert rename["user_identity"] == "administrator"
    move = next(row for row in rows if row["action_type"] == custody_service.FILE_MOVE)
    assert move["original_value"] == source["id"]
    assert move["new_value"] == destination["id"]

    chain = client.get(
        f"/api/cases/{case['id']}/custody",
        headers={"X-Admin-Password": "admin"}).get_json()["data"]
    assert chain["integrity"]["valid"]
    assert chain["total"] == len(rows)
    assert [item["occurred_at"] for item in chain["items"]] == sorted(
        item["occurred_at"] for item in chain["items"])
    assert chain["items"][0]["activity_id"]
    conn.close()


def test_custody_filters_report_export_and_pdf(app, client):
    case = create_case(client)
    item = upload(client, case["id"], "report.png", to_bytes(make_image(1)))

    report = client.get("/api/reports/export?format=json").get_json()["data"]
    assert report["chain_of_custody"]
    assert report["chain_integrity"]["valid"]
    assert any(
        activity["action_type"] == custody_service.REPORT_GENERATED
        for activity in report["chain_of_custody"])

    filtered = client.get(
        f"/api/cases/{case['id']}/custody"
        f"?evidence_id={item['id']}&action_type=FILE_UPLOAD"
        "&date_from=2000-01-01&date_to=2099-12-31",
        headers={"X-Admin-Password": "admin"}).get_json()["data"]
    assert filtered["total"] == 1
    assert filtered["items"][0]["action_type"] == custody_service.FILE_UPLOAD
    filename_filtered = client.get(
        f"/api/cases/{case['id']}/custody?evidence_id=report.png",
        headers={"X-Admin-Password": "admin"}).get_json()["data"]
    assert filename_filtered["total"] == 2
    assert all(
        activity["evidence_id"] == item["id"]
        for activity in filename_filtered["items"])
    assert client.get(
        f"/api/cases/{case['id']}/custody?date_from=not-a-date",
        headers={"X-Admin-Password": "admin"}).status_code == 400

    pdf = client.get("/api/reports/export?format=pdf&download=true")
    assert pdf.status_code == 200
    text = "\n".join(
        page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf.data)).pages)
    assert "Chain of Custody" in text
    assert "Hash chaining" in text


def test_custody_api_requires_password_and_records_are_append_only(app, client):
    case = create_case(client)
    item = upload(client, case["id"], "secure.png", to_bytes(make_image(1)))
    path = f"/api/cases/{case['id']}/custody"
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"X-Admin-Password": "wrong"}).status_code == 403
    assert client.get(
        path, headers={"X-Admin-Password": "admin"}).status_code == 200

    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    activity_id = conn.execute(
        "SELECT id FROM custody_activities WHERE evidence_id = ?", (item["id"],)).fetchone()[0]
    try:
        conn.execute(
            "UPDATE custody_activities SET details = '{}' WHERE id = ?", (activity_id,))
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("custody update trigger did not reject UPDATE")
    conn.rollback()
    try:
        conn.execute(
            "DELETE FROM custody_activities WHERE id = ?", (activity_id,))
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("custody delete trigger did not reject DELETE")
    conn.close()


def test_custody_integrity_detects_tampering(app, client):
    case = create_case(client)
    item = upload(client, case["id"], "tamper.png", to_bytes(make_image(1)))
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    conn.row_factory = sqlite3.Row
    conn.execute("DROP TRIGGER custody_activities_no_update")
    conn.execute(
        "UPDATE custody_activities SET details = '{\"tampered\":true}' "
        "WHERE evidence_id = ?", (item["id"],))
    conn.commit()
    integrity = custody_service.verify_integrity(conn, case_id=case["id"])
    assert not integrity["valid"]
    assert integrity["first_broken_id"]
    conn.close()


def test_failed_operations_do_not_create_custody_entries(app, client, monkeypatch):
    case = create_case(client)
    bad = client.post(
        f"/api/cases/{case['id']}/upload",
        data={"files": [(io.BytesIO(b"not-an-image"), "bad.png")]},
        content_type="multipart/form-data")
    assert bad.status_code == 422
    conn, rows = custody_rows(app)
    assert rows == []
    conn.close()

    item = upload(client, case["id"], "good.png", to_bytes(make_image(1)))
    before = len(custody_rows(app)[1])
    assert client.patch(
        f"/api/cases/{case['id']}/files/{item['id']}",
        json={"name": "bad-rename.png"}).status_code == 401
    assert len(custody_rows(app)[1]) == before

    def fail_audit(*args, **kwargs):
        raise RuntimeError("audit write failed")

    monkeypatch.setattr(custody_service, "record_activity", fail_audit)
    failed = client.post(
        f"/api/cases/{case['id']}/upload",
        data={"files": [(io.BytesIO(to_bytes(make_image(2))), "rollback.png")]},
        content_type="multipart/form-data")
    assert failed.status_code == 422
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    assert conn.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM custody_activities").fetchone()[0] == before
    conn.close()
