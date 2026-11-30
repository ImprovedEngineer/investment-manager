import pytest
from sqlalchemy import text
from app.db import Session, Base, engine
from app.core import config
from app.services.common import initialize


@pytest.fixture
def db():
    assert (
        config().allow_test_fixtures and "/stock_advisor_test" in config().database_url
    )
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE "
                + ",".join('"' + t.name + '"' for t in Base.metadata.sorted_tables)
                + " CASCADE"
            )
        )
    with Session() as session:
        initialize(session)
        session.commit()
        yield session
        session.rollback()
