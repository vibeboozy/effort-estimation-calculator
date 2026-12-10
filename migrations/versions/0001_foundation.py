# MODULE: storage
# PURPOSE: Создаёт исходную схему PostgreSQL для проектных снимков, задач и ответов чек-листа.
# DEPENDENCIES: Alembic, PostgreSQL.
# CRITICAL [DB-01, DB-02]: Разделять идентификаторы и ревизии и хранить ручной ноль отдельно от отсутствия замены.

"""Create the initial project snapshot schema."""

from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    for statement in (
        "CREATE DOMAIN nonnegative_decimal AS NUMERIC CHECK (VALUE >= 0 AND VALUE < 'Infinity'::numeric)",
        "CREATE DOMAIN fraction_decimal AS NUMERIC CHECK (VALUE BETWEEN 0 AND 1)",
        "CREATE DOMAIN margin_decimal AS NUMERIC CHECK (VALUE >= 0 AND VALUE < 1)",
        """
        CREATE TABLE projects (
            id UUID PRIMARY KEY,
            name TEXT NOT NULL CHECK (name <> ''),
            archived BOOLEAN NOT NULL DEFAULT FALSE,
            revision BIGINT NOT NULL DEFAULT 0 CHECK (revision >= 0),
            model_version TEXT NOT NULL CHECK (model_version <> ''),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE delivery_versions (
            id UUID PRIMARY KEY,
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            name TEXT NOT NULL CHECK (name <> ''),
            archived BOOLEAN NOT NULL DEFAULT FALSE,
            UNIQUE (project_id, id)
        )
        """,
        """
        CREATE TABLE project_settings (
            project_id UUID PRIMARY KEY REFERENCES projects ON DELETE CASCADE,
            reserve_version_id UUID,
            margin_1 margin_decimal NOT NULL,
            margin_2 margin_decimal NOT NULL,
            vat_project_labor fraction_decimal NOT NULL,
            vat_expenses fraction_decimal NOT NULL,
            vat_version fraction_decimal NOT NULL,
            working_weekdays SMALLINT[] NOT NULL DEFAULT '{1,2,3,4,5}',
            CHECK (working_weekdays <@ ARRAY[1,2,3,4,5,6,7]::smallint[]),
            FOREIGN KEY (project_id, reserve_version_id) REFERENCES delivery_versions (project_id, id)
        )
        """,
        """
        CREATE TABLE project_rates (
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            profile_id TEXT NOT NULL CHECK (profile_id <> ''),
            grade TEXT NOT NULL CHECK (grade <> ''),
            amount nonnegative_decimal,
            currency TEXT NOT NULL CHECK (currency = 'RUB'),
            unit TEXT NOT NULL CHECK (unit = 'hour'),
            PRIMARY KEY (project_id, profile_id)
        )
        """,
        """
        CREATE TABLE project_slots (
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            slot_id TEXT NOT NULL CHECK (slot_id <> ''),
            work_type_id TEXT NOT NULL CHECK (work_type_id <> ''),
            profile_id TEXT NOT NULL,
            position INTEGER NOT NULL CHECK (position >= 0),
            enabled BOOLEAN NOT NULL,
            PRIMARY KEY (project_id, slot_id),
            UNIQUE (project_id, work_type_id, position) DEFERRABLE INITIALLY IMMEDIATE,
            FOREIGN KEY (project_id, profile_id) REFERENCES project_rates (project_id, profile_id)
        )
        """,
        """
        CREATE TABLE project_coefficients (
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            coefficient_id TEXT NOT NULL CHECK (coefficient_id <> ''),
            value nonnegative_decimal NOT NULL,
            PRIMARY KEY (project_id, coefficient_id)
        )
        """,
        """
        CREATE TABLE calendar_exceptions (
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            day DATE NOT NULL,
            is_working BOOLEAN NOT NULL,
            PRIMARY KEY (project_id, day)
        )
        """,
        """
        CREATE TABLE tasks (
            id UUID PRIMARY KEY,
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            version_id UUID,
            task_group TEXT NOT NULL CHECK (task_group IN ('preliminary', 'functional', 'extra')),
            position INTEGER NOT NULL CHECK (position >= 0),
            description TEXT NOT NULL,
            jira TEXT,
            UNIQUE (project_id, id),
            FOREIGN KEY (project_id, version_id) REFERENCES delivery_versions (project_id, id)
        )
        """,
        "CREATE INDEX tasks_version_idx ON tasks (project_id, version_id)",
        """
        CREATE TABLE task_slots (
            project_id UUID NOT NULL,
            task_id UUID NOT NULL,
            slot_id TEXT NOT NULL,
            entered_days nonnegative_decimal NOT NULL DEFAULT 0,
            manual_override nonnegative_decimal,
            PRIMARY KEY (task_id, slot_id),
            FOREIGN KEY (project_id, task_id) REFERENCES tasks (project_id, id) ON DELETE CASCADE,
            FOREIGN KEY (project_id, slot_id) REFERENCES project_slots (project_id, slot_id)
        )
        """,
        """
        CREATE TABLE team_plans (
            id UUID PRIMARY KEY,
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            version_id UUID,
            scope TEXT NOT NULL,
            start_date DATE NOT NULL,
            include_extras_in_schedule BOOLEAN NOT NULL,
            releases INTEGER NOT NULL CHECK (releases >= 0),
            warranty_years INTEGER NOT NULL CHECK (warranty_years >= 0),
            sla_years INTEGER NOT NULL CHECK (sla_years >= 0),
            CHECK ((scope = 'project' AND version_id IS NULL)
                OR (scope IN ('version_with_shared', 'version_only') AND version_id IS NOT NULL)),
            UNIQUE (project_id, id),
            UNIQUE (project_id, version_id, scope),
            FOREIGN KEY (project_id, version_id) REFERENCES delivery_versions (project_id, id)
        )
        """,
        "CREATE UNIQUE INDEX team_plans_project_scope_idx ON team_plans (project_id) WHERE scope = 'project'",
        """
        CREATE TABLE team_members (
            project_id UUID NOT NULL,
            plan_id UUID NOT NULL,
            work_type_id TEXT NOT NULL CHECK (work_type_id <> ''),
            fte nonnegative_decimal NOT NULL,
            utilization fraction_decimal NOT NULL,
            PRIMARY KEY (plan_id, work_type_id),
            FOREIGN KEY (project_id, plan_id) REFERENCES team_plans (project_id, id) ON DELETE CASCADE
        )
        """,
        """
        CREATE TABLE forecast_settings (
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            work_type_id TEXT NOT NULL CHECK (work_type_id <> '' AND work_type_id <> 'management'),
            utilization fraction_decimal NOT NULL,
            parallel_share fraction_decimal NOT NULL,
            PRIMARY KEY (project_id, work_type_id)
        )
        """,
        """
        CREATE TABLE expenses (
            id UUID PRIMARY KEY,
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            subject TEXT NOT NULL,
            owner TEXT NOT NULL,
            quantity nonnegative_decimal NOT NULL,
            unit_cost nonnegative_decimal NOT NULL,
            comment TEXT NOT NULL DEFAULT ''
        )
        """,
        "CREATE INDEX expenses_project_idx ON expenses (project_id)",
        """
        CREATE TABLE checklist_answers (
            project_id UUID NOT NULL REFERENCES projects ON DELETE CASCADE,
            group_id TEXT NOT NULL CHECK (group_id <> ''),
            item_index INTEGER NOT NULL CHECK (item_index >= 0),
            status TEXT CHECK (status <> ''),
            comment TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (project_id, group_id, item_index)
        )
        """,
    ):
        op.execute(statement)


def downgrade() -> None:
    op.execute("""
        DROP TABLE checklist_answers, expenses, forecast_settings, team_members, team_plans,
            task_slots, tasks, calendar_exceptions, project_coefficients, project_slots,
            project_rates, project_settings, delivery_versions, projects
    """)
    op.execute("DROP DOMAIN margin_decimal, fraction_decimal, nonnegative_decimal")
