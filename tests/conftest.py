import pytest

from swatchlogic.data import build
from swatchlogic.engine import Engine


@pytest.fixture(scope="session")
def engine(tmp_path_factory):
    db = tmp_path_factory.mktemp("db") / "test.db"
    build(db, n_quotes=1600, seed=11, verbose=False)
    return Engine(db)
