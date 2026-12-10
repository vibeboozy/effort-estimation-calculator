# MODULE: storage
# PURPOSE: Позволяет хранить отдельные планы общих работ для двух версионных областей.
# DEPENDENCIES: 0001_foundation.py, Alembic.

"""Allow independent plans for general works in each delivery scope."""

from alembic import op

revision = "0002_schedule"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("team_plans_check", "team_plans", type_="check")
    op.create_check_constraint(
        "team_plans_scope_check", "team_plans",
        "(scope = 'project' AND version_id IS NULL) OR scope IN ('version_with_shared', 'version_only')",
    )
    op.execute("""
        CREATE UNIQUE INDEX team_plans_shared_scope_idx ON team_plans (project_id, scope)
        WHERE version_id IS NULL AND scope <> 'project'
    """)


def downgrade() -> None:
    op.execute("DELETE FROM team_plans WHERE version_id IS NULL AND scope <> 'project'")
    op.drop_index("team_plans_shared_scope_idx", table_name="team_plans")
    op.drop_constraint("team_plans_scope_check", "team_plans", type_="check")
    op.create_check_constraint(
        "team_plans_check", "team_plans",
        "(scope = 'project' AND version_id IS NULL) OR "
        "(scope IN ('version_with_shared', 'version_only') AND version_id IS NOT NULL)",
    )
