import argparse
import json
import sys
from datetime import datetime, timedelta
from uuid import uuid4
from .core import now, config
from .db import Session
from .models import Setting
from .schemas import JobIn
from .services.jobs import enqueue


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["job", "worker-health", "test-fixtures"])
    parser.add_argument("kind", nargs="?", default="ADVISOR_RUN")
    parser.add_argument("--account-id")
    args = parser.parse_args()
    with Session.begin() as db:
        if args.command == "worker-health":
            value = db.get(Setting, "worker").value
            sys.exit(
                0
                if value.get("heartbeat")
                and datetime.fromisoformat(value["heartbeat"])
                > now() - timedelta(minutes=4)
                else 1
            )
        elif args.command == "job":
            row = enqueue(
                db,
                JobIn(
                    kind=args.kind,
                    account_id=args.account_id,
                    idempotency_key=str(uuid4()),
                ),
            )
            print(json.dumps({"job_id": row.id, "status": row.status}))
        elif args.command == "test-fixtures":
            if (
                not config().allow_test_fixtures
                or "/stock_advisor_test" not in config().database_url
            ):
                raise RuntimeError("Fixtures require isolated test database")
            from .test_fixtures import seed

            seed(db)


if __name__ == "__main__":
    main()
