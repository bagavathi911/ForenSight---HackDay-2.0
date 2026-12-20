import pytest

from app import create_app


@pytest.fixture()
def app(tmp_path):
    return create_app({
        "TESTING": True,
        "DATABASE_PATH": str(tmp_path / "test.db"),
        "EVIDENCE_DIR": str(tmp_path / "evidence"),
    })


@pytest.fixture()
def client(app):
    return app.test_client()
