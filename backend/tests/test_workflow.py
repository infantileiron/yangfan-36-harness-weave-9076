import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

DB = Path(__file__).resolve().parents[1] / ".pytest.db"

PASSWORD = "Yangfan-demo-2026"


@pytest.fixture(scope="module")
def client():
    DB.unlink(missing_ok=True)
    from src.main import app
    from src.services import executor

    with TestClient(app) as test_client:
        test_client.executor = executor
        yield test_client


def auth(client, email):
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def drain(client):
    from src.services.executor import claim, execute

    for _ in range(20):
        job = claim()
        if job is None:
            return
        execute(job)


def dataset(client, headers):
    items = client.get("/api/datasets", headers=headers).json()
    return items[0]


def fresh_dataset(client, headers, tag):
    """Import an independent copy so returned labels never leak across tests."""
    from src.business.demo import demo_rows
    from src.business.profile import PROFILE
    from src.utils.csv_data import render_csv

    rows = [dict(row, sample_id=f"{tag}-{row['sample_id']}") for row in demo_rows()]
    csv = render_csv(rows, [field["key"] for field in PROFILE["columns"]])
    response = client.post("/api/datasets", headers=headers, json={"name": f"批次-{tag}", "csv": csv})
    assert response.status_code == 200, response.text
    return response.json()


def test_recalibration_preserves_signed_handoff(client):
    analyst = auth(client, "analyst@demo.local")
    reviewer = auth(client, "reviewer@demo.local")
    viewer = auth(client, "viewer@demo.local")
    data = fresh_dataset(client, analyst, "preserve")

    run = client.post("/api/runs", headers=analyst, json={
        "dataset_id": data["id"], "label": "当班首算", "parameter": 0.7,
    }).json()
    drain(client)
    detail = client.get(f"/api/runs/{run['id']}", headers=analyst).json()
    assert detail["status"] == "succeeded", detail
    board = client.get(f"/api/domain/rethread-board/{run['id']}", headers=analyst).json()
    original = {row["sample_id"]: row for row in board["rows"]}

    signed = [row["sample_id"] for row in board["rows"] if row["decision"] == "当班复穿"][:2]
    response = client.post(f"/api/runs/{run['id']}/review", headers=reviewer, json={
        "decision": "approve", "samples": signed, "note": "按当班两席签发",
    })
    assert response.status_code == 201, response.text

    # Late teardown labels come back for a few samples; the untorn ones stay out.
    labeled = [row["sample_id"] for row in board["rows"] if row["sample_id"] not in signed][:3]
    response = client.post(f"/api/datasets/{data['id']}/labels", headers=analyst, json={
        "labels": [{"sample_id": sample, "fault": 1} for sample in labeled],
    })
    assert response.status_code == 201, response.text
    assert response.json()["created"] == len(labeled)
    listed = client.get(f"/api/datasets/{data['id']}/labels", headers=analyst).json()
    assert {item["sample_id"] for item in listed} == set(labeled)

    recal = client.post(f"/api/runs/{run['id']}/recalibrate", headers=analyst, json={})
    assert recal.status_code == 202, recal.text
    new_id = recal.json()["id"]
    assert recal.json()["kind"] == "recalibration"
    # A second submission while one is in flight must not double-book seats.
    duplicate = client.post(f"/api/runs/{run['id']}/recalibrate", headers=analyst, json={})
    assert duplicate.status_code == 409

    drain(client)
    new_detail = client.get(f"/api/runs/{new_id}", headers=analyst).json()
    assert new_detail["status"] == "succeeded", new_detail
    result = new_detail["result"]
    board2 = client.get(f"/api/domain/rethread-board/{new_id}", headers=analyst).json()
    rows2 = {row["sample_id"]: row for row in board2["rows"]}

    # Signed samples keep original risk and seat, and remain approved.
    for sample in signed:
        assert rows2[sample]["risk"] == original[sample]["risk"]
        assert rows2[sample]["decision"] == original[sample]["decision"]
    for sample in signed:
        approved = board2["looms"].get(original[sample]["loom"], {}).get("approved", [])
        assert sample in approved

    # Torn-down samples drop off the new board.
    assert set(labeled).isdisjoint(rows2)
    assert result["calibration"]
    # Per-loom seats never exceed two including frozen seats.
    for loom in {row["loom"] for row in rows2.values()}:
        active = [row for row in rows2.values() if row["loom"] == loom and row["decision"] == "当班复穿"]
        assert len(active) <= 2

    # Old board stays readable while/after recalculation.
    assert client.get(f"/api/domain/rethread-board/{run['id']}", headers=viewer).status_code == 200


def test_failed_recalibration_keeps_old_board(client):
    analyst = auth(client, "analyst@demo.local")
    data = fresh_dataset(client, analyst, "failed")
    run = client.post("/api/runs", headers=analyst, json={
        "dataset_id": data["id"], "label": "再次首算", "parameter": 0.7,
    }).json()
    drain(client)
    before = client.get(f"/api/domain/rethread-board/{run['id']}", headers=analyst).json()

    # Bad label for an unknown sample is rejected and writes nothing.
    bad = client.post(f"/api/datasets/{data['id']}/labels", headers=analyst, json={
        "labels": [{"sample_id": "NO-SUCH", "fault": 1}],
    })
    assert bad.status_code == 422
    empty = client.post(f"/api/runs/{run['id']}/recalibrate", headers=analyst, json={})
    assert empty.status_code == 422

    after = client.get(f"/api/domain/rethread-board/{run['id']}", headers=analyst).json()
    assert before == after
    # No phantom recalculation run was queued.
    runs = client.get("/api/runs", headers=analyst).json()
    assert not [item for item in runs if item["kind"] == "recalibration" and item["status"] == "queued"]


def test_unlabeled_samples_are_not_normal(client):
    analyst = auth(client, "analyst@demo.local")
    data = fresh_dataset(client, analyst, "untorn")
    run = client.post("/api/runs", headers=analyst, json={
        "dataset_id": data["id"], "label": "标签口径", "parameter": 0.7,
    }).json()
    drain(client)
    board = client.get(f"/api/domain/rethread-board/{run['id']}", headers=analyst).json()
    labels = client.get(f"/api/datasets/{data['id']}/labels", headers=analyst).json()
    labeled = {item["sample_id"] for item in labels}
    # Nothing was torn down in this fresh batch; every sample is still scored,
    # not treated as a clean normal.
    remaining = [row for row in board["rows"] if row["sample_id"] not in labeled]
    assert remaining
    assert all(row["risk"] >= 0 for row in remaining)
    assert all(row["decision"] != "已拆解" for row in board["rows"])


def test_late_labels_reach_queued_recalculation(client):
    analyst = auth(client, "analyst@demo.local")
    reviewer = auth(client, "reviewer@demo.local")
    data = fresh_dataset(client, analyst, "late")
    run = client.post("/api/runs", headers=analyst, json={
        "dataset_id": data["id"], "label": "晚到标签", "parameter": 0.7,
    }).json()
    drain(client)
    first = client.get(f"/api/domain/rethread-board/{run['id']}", headers=analyst).json()["rows"][0]["sample_id"]
    client.post(f"/api/datasets/{data['id']}/labels", headers=analyst, json={
        "labels": [{"sample_id": first, "fault": 1}],
    })
    recal = client.post(f"/api/runs/{run['id']}/recalibrate", headers=analyst, json={})
    assert recal.status_code == 202, recal.text
    new_id = recal.json()["id"]
    # A second teardown comes back while the recalculation is still queued.
    board = client.get(f"/api/domain/rethread-board/{run['id']}", headers=analyst).json()["rows"]
    second = [row["sample_id"] for row in board if row["sample_id"] != first][0]
    late = client.post(f"/api/datasets/{data['id']}/labels", headers=analyst, json={
        "labels": [{"sample_id": second, "fault": 0}],
    })
    assert late.status_code == 201
    drain(client)
    rows = {row["sample_id"]: row for row in client.get(
        f"/api/domain/rethread-board/{new_id}", headers=analyst).json()["rows"]}
    assert first not in rows and second not in rows


def test_conflicting_label_rejected(client):
    analyst = auth(client, "analyst@demo.local")
    data = fresh_dataset(client, analyst, "conflict")
    run = client.post("/api/runs", headers=analyst, json={
        "dataset_id": data["id"], "label": "冲突", "parameter": 0.7,
    }).json()
    drain(client)
    sample = client.get(f"/api/domain/rethread-board/{run['id']}", headers=analyst).json()["rows"][0]["sample_id"]
    assert client.post(f"/api/datasets/{data['id']}/labels", headers=analyst, json={
        "labels": [{"sample_id": sample, "fault": 1}]}).status_code == 201
    conflict = client.post(f"/api/datasets/{data['id']}/labels", headers=analyst, json={
        "labels": [{"sample_id": sample, "fault": 0}]})
    assert conflict.status_code == 409
    again = client.post(f"/api/datasets/{data['id']}/labels", headers=analyst, json={
        "labels": [{"sample_id": sample, "fault": 1}]})
    assert again.status_code == 201 and again.json()["created"] == 0


def test_recalibration_handoff_export_carries_signed(client):
    analyst = auth(client, "analyst@demo.local")
    reviewer = auth(client, "reviewer@demo.local")
    viewer = auth(client, "viewer@demo.local")
    data = fresh_dataset(client, analyst, "export")
    run = client.post("/api/runs", headers=analyst, json={
        "dataset_id": data["id"], "label": "导出", "parameter": 0.7,
    }).json()
    drain(client)
    board = client.get(f"/api/domain/rethread-board/{run['id']}", headers=analyst).json()
    signed = [row["sample_id"] for row in board["rows"] if row["decision"] == "当班复穿"][:1]
    client.post(f"/api/runs/{run['id']}/review", headers=reviewer, json={
        "decision": "approve", "samples": signed, "note": "保留原席位"})
    torn = [row["sample_id"] for row in board["rows"] if row["sample_id"] not in signed][:2]
    client.post(f"/api/datasets/{data['id']}/labels", headers=analyst, json={
        "labels": [{"sample_id": s, "fault": 1} for s in torn]})
    recal = client.post(f"/api/runs/{run['id']}/recalibrate", headers=analyst, json={}).json()
    drain(client)
    new_board = client.get(f"/api/domain/rethread-board/{recal['id']}", headers=viewer).json()
    carried = [row for row in new_board["rows"] if row["sample_id"] in signed]
    assert carried and carried[0]["decision"] == "当班复穿"
    # The new run still needs a reviewer signature before exporting.
    assert client.get(f"/api/runs/{recal['id']}/handoff.csv", headers=viewer).status_code == 409
    client.post(f"/api/runs/{recal['id']}/review", headers=reviewer, json={
        "decision": "approve", "samples": signed + [r["sample_id"] for r in new_board["rows"] if r["decision"] == "当班复穿" and r["sample_id"] not in signed][:1],
        "note": "按新风险签发"})
    export = client.get(f"/api/runs/{recal['id']}/handoff.csv", headers=viewer)
    assert export.status_code == 200
    header = export.text.lstrip("﻿").splitlines()[0]
    assert "sample_id" in header and "risk" in header
