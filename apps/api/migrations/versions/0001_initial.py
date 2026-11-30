"""Initial normalized schema. Frozen schema module is generated from this iteration."""

from alembic import op
import runpy
from pathlib import Path

revision = "0001"
down_revision = None


def upgrade():
    namespace = runpy.run_path(str(Path(__file__).parent.parent / "schema_v1.py"))
    namespace["Base"].metadata.create_all(op.get_bind())
    op.execute("""CREATE FUNCTION immutable_record() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION 'Confirmed financial records are immutable; use an auditable correction'; END; $$""")
    for table in (
        "ledger",
        "fills",
        "baselines",
        "opening_positions",
        "corrections",
        "decisions",
        "legacy_records",
        "research_reports",
        "position_plans",
    ):
        op.execute(
            f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION immutable_record()"
        )


def downgrade():
    raise RuntimeError(
        "Destructive financial-history downgrade is disabled. Restore a reviewed backup into a separate volume."
    )
