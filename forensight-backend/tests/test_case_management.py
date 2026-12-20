import io
import os
import sqlite3
import uuid

from app import create_app
from tests.helpers import make_image, to_bytes


ADMIN = {"password": "admin"}


def create_case(client, name="Case 1"):
    return client.post("/api/cases", json={"name": name}).get_json()["data"]


def create_folder(client, case_id, name, parent_id=None):
    body = {"name": name}
    if parent_id:
        body["parent_id"] = parent_id
    return client.post(f"/api/cases/{case_id}/folders", json=body).get_json()["data"]


def upload_to_case(client, case_id, files, folder_id=None):
    data = {"files": [(io.BytesIO(content), name) for name, content in files]}
    if folder_id:
        data["folder_id"] = folder_id
    return client.post(
        f"/api/cases/{case_id}/upload", data=data, content_type="multipart/form-data")


def test_case_folder_upload_and_duplicate_workflow(app, client):
    case = create_case(client)
    parent = create_folder(client, case["id"], "Parent")
    child = create_folder(client, case["id"], "Child", parent["id"])
    image = make_image(1)
    base = to_bytes(image)

    first = upload_to_case(client, case["id"], [("a.png", base)], child["id"])
    exact = upload_to_case(client, case["id"], [("copy.png", base)], child["id"])
    near = upload_to_case(client, case["id"], [
        ("near.png", to_bytes(image.resize((128, 128))))
    ], child["id"])

    assert first.status_code == 201
    assert exact.status_code == 201
    assert near.status_code == 201
    first_item = first.get_json()["data"]["uploaded"][0]
    exact_item = exact.get_json()["data"]["uploaded"][0]
    near_item = near.get_json()["data"]["uploaded"][0]
    assert first_item["case_id"] == case["id"]
    assert first_item["folder_id"] == child["id"]
    assert exact_item["duplicate_status"] == "exact_duplicate"
    assert exact_item["duplicate_of"] == first_item["id"]
    assert near_item["duplicate_status"] == "near_duplicate"
    assert near_item["cluster_id"] is not None

    contents = client.get(
        f"/api/cases/{case['id']}/contents?folder_id={child['id']}").get_json()["data"]
    assert contents["file_count"] == 3
    assert {item["id"] for item in contents["files"]} == {
        first_item["id"], exact_item["id"], near_item["id"]}

    tree = client.get(f"/api/cases/{case['id']}/tree").get_json()["data"]
    assert tree["folders"][0]["id"] == parent["id"]
    assert tree["folders"][0]["subfolders"][0]["id"] == child["id"]

    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    rows = conn.execute(
        "SELECT id, case_id, folder_id, sha256, phash, dhash FROM evidence "
        "WHERE id IN (?, ?, ?)",
        (first_item["id"], exact_item["id"], near_item["id"])).fetchall()
    assert len(rows) == 3
    assert all(row[1] == case["id"] and row[2] == child["id"] for row in rows)


def test_protected_operations_require_password_each_time(app, client):
    case = create_case(client)
    folder = create_folder(client, case["id"], "Folder")
    item = upload_to_case(
        client, case["id"], [("a.png", to_bytes(make_image(1)))], folder["id"]
    ).get_json()["data"]["uploaded"][0]

    assert client.patch(
        f"/api/cases/{case['id']}/files/{item['id']}",
        json={"name": "renamed.png"}).status_code == 401
    assert client.patch(
        f"/api/cases/{case['id']}/files/{item['id']}",
        json={"password": "wrong", "name": "renamed.png"}).status_code == 403
    assert client.patch(
        f"/api/cases/{case['id']}/files/{item['id']}",
        json={**ADMIN, "name": "renamed.png"}).status_code == 200
    assert client.patch(
        f"/api/cases/{case['id']}/files/{item['id']}",
        json={"name": "again.png"}).status_code == 401

    detail = client.get(f"/api/evidence/{item['id']}").get_json()["data"]
    assert detail["original_filename"] == "renamed.png"
    assert detail["sha256"] == item["sha256"]


def test_move_file_and_folder_preserve_evidence(app, client):
    case = create_case(client)
    source = create_folder(client, case["id"], "Source")
    destination = create_folder(client, case["id"], "Destination")
    item = upload_to_case(
        client, case["id"], [("a.png", to_bytes(make_image(1)))], source["id"]
    ).get_json()["data"]["uploaded"][0]

    before = sqlite3.connect(app.config["DATABASE_PATH"]).execute(
        "SELECT id, sha256, phash, dhash, original_filename FROM evidence WHERE id = ?",
        (item["id"],)).fetchone()
    moved = client.post(
        f"/api/cases/{case['id']}/files/{item['id']}/move",
        json={**ADMIN, "destination_folder_id": destination["id"]})
    assert moved.status_code == 200
    after = sqlite3.connect(app.config["DATABASE_PATH"]).execute(
        "SELECT id, sha256, phash, dhash, original_filename FROM evidence WHERE id = ?",
        (item["id"],)).fetchone()
    assert after == before

    nested = create_folder(client, case["id"], "Nested", source["id"])
    moved_folder = client.post(
        f"/api/cases/{case['id']}/folders/{nested['id']}/move",
        json={**ADMIN, "destination_folder_id": destination["id"]})
    assert moved_folder.status_code == 200
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    assert conn.execute(
        "SELECT parent_id FROM folders WHERE id = ?", (nested["id"],)).fetchone()[0] == destination["id"]
    assert conn.execute(
        "SELECT COUNT(*) FROM evidence WHERE id = ?", (item["id"],)).fetchone()[0] == 1


def test_bulk_move_and_delete_ask_password_once(app, client):
    case = create_case(client)
    source = create_folder(client, case["id"], "Source")
    destination = create_folder(client, case["id"], "Destination")
    item_a = upload_to_case(
        client, case["id"], [("a.png", to_bytes(make_image(1)))], source["id"]
    ).get_json()["data"]["uploaded"][0]
    item_b = upload_to_case(
        client, case["id"], [("b.png", to_bytes(make_image(2)))], source["id"]
    ).get_json()["data"]["uploaded"][0]

    bulk_move = client.post(
        f"/api/cases/{case['id']}/bulk",
        json={**ADMIN, "action": "move", "evidence_ids": [item_a["id"], item_b["id"]],
              "folder_ids": [], "destination_folder_id": destination["id"]})
    assert bulk_move.status_code == 200
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    assert conn.execute(
        "SELECT COUNT(*) FROM evidence WHERE folder_id = ?", (destination["id"],)).fetchone()[0] == 2

    bulk_delete = client.post(
        f"/api/cases/{case['id']}/bulk",
        json={**ADMIN, "action": "delete", "evidence_ids": [item_a["id"], item_b["id"]],
              "folder_ids": []})
    assert bulk_delete.status_code == 200
    assert conn.execute(
        "SELECT COUNT(*) FROM evidence WHERE id IN (?, ?)",
        (item_a["id"], item_b["id"])).fetchone()[0] == 0


def test_folder_and_case_delete_impact_and_cascades(app, client):
    case = create_case(client)
    parent = create_folder(client, case["id"], "Parent")
    child = create_folder(client, case["id"], "Child", parent["id"])
    item = upload_to_case(
        client, case["id"], [("a.png", to_bytes(make_image(1)))], child["id"]
    ).get_json()["data"]["uploaded"][0]

    impact = client.get(
        f"/api/cases/{case['id']}/folders/{parent['id']}/impact").get_json()["data"]
    assert impact == {"folder_count": 2, "subfolder_count": 1, "file_count": 1}
    assert client.delete(
        f"/api/cases/{case['id']}/folders/{parent['id']}",
        json={**ADMIN}).status_code == 200
    conn = sqlite3.connect(app.config["DATABASE_PATH"])
    assert conn.execute(
        "SELECT COUNT(*) FROM evidence WHERE id = ?", (item["id"],)).fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM folders WHERE case_id = ?", (case["id"],)).fetchone()[0] == 0

    case_impact = client.get(f"/api/cases/{case['id']}/impact").get_json()["data"]
    assert case_impact["file_count"] == 0
    assert client.delete(f"/api/cases/{case['id']}", json={**ADMIN}).status_code == 200
    assert client.get(f"/api/cases/{case['id']}/tree").status_code == 404


def test_direct_protected_api_cannot_bypass_password(client):
    case = create_case(client)
    folder = create_folder(client, case["id"], "Folder")
    item = upload_to_case(
        client, case["id"], [("a.png", to_bytes(make_image(1)))], folder["id"]
    ).get_json()["data"]["uploaded"][0]

    assert client.delete(
        f"/api/cases/{case['id']}/files/{item['id']}").status_code == 401
    assert client.delete(
        f"/api/cases/{case['id']}/files/{item['id']}",
        json={"password": "wrong"}).status_code == 403
    assert client.delete(
        f"/api/evidence/{item['id']}").status_code == 401


def test_invalid_case_and_folder_ids(client):
    assert client.get("/api/cases/not-a-uuid/tree").status_code == 400
    case = create_case(client)
    assert client.get(
        f"/api/cases/{case['id']}/contents?folder_id={uuid.uuid4()}").status_code == 404


def test_empty_folder_id_returns_case_root(client):
    case = create_case(client)
    root_item = upload_to_case(
        client, case["id"], [("root.png", to_bytes(make_image(1)))]
    ).get_json()["data"]["uploaded"][0]
    folder = create_folder(client, case["id"], "Folder")
    upload_to_case(
        client, case["id"], [("nested.png", to_bytes(make_image(2)))], folder["id"])

    root = client.get(
        f"/api/cases/{case['id']}/contents?folder_id=&q=").get_json()["data"]
    assert root["folder_id"] is None
    assert root["file_count"] == 1
    assert root["files"][0]["id"] == root_item["id"]
    assert root["folder_count"] == 1


def test_existing_database_migrates_case_folder_columns(tmp_path):
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """CREATE TABLE evidence (
           id TEXT PRIMARY KEY, original_filename TEXT NOT NULL,
           stored_filename TEXT NOT NULL UNIQUE, file_format TEXT NOT NULL,
           file_size INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
           sha256 TEXT NOT NULL, phash TEXT NOT NULL, dhash TEXT NOT NULL,
           uploaded_at TEXT NOT NULL)""")
    conn.commit()
    conn.close()

    app = create_app({
        "TESTING": True,
        "DATABASE_PATH": str(db_path),
        "EVIDENCE_DIR": str(tmp_path / "evidence"),
    })
    with app.app_context():
        conn = sqlite3.connect(db_path)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(evidence)")}
        assert {"case_id", "folder_id"} <= columns


def test_frontend_file_manager_and_password_popup(client):
    html = client.get("/").get_data(as_text=True)
    assert 'data-v="cases"' in html
    assert "case-layout" in html
    assert "admin-password" in html
    assert "openMoveModal" in html
    assert "deleteSelected" in html
    assert "uploadCaseFiles" in html
    assert 'id="drop"' not in html
    assert 'id="rep-json"' in html
    assert 'id="rep-pdf"' in html
    assert 'id="rep-csv"' in html
    assert html.index("async function uploadCaseFiles") < html.index("/* Case and folder file manager */")
