import os

import pytest


@pytest.fixture(scope="session")
def con(tmp_path_factory):
    root = tmp_path_factory.mktemp("mea")
    os.environ["MEA_RAW_DIR"] = str(root / "raw")
    import importlib
    from mea import config
    importlib.reload(config)
    from mea import db, ingest, operations, planning, synth, tools
    for m in (synth, ingest, operations):
        importlib.reload(m)
    synth.generate(root / "raw")
    c = db.connect(root / "test.db")
    ingest.load_all(root / "raw", con=c)
    planning.build(c)
    operations.seed(c)
    tools.use_connection(c)
    yield c
    c.close()
