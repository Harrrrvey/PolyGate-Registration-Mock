import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client():
    with TestClient(create_app(dev_mode=True, operator_token="test-operator")) as test_client:
        yield test_client
