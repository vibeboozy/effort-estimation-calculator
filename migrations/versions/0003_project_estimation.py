# MODULE: storage
# PURPOSE: Хранит профили задач и настройки авторасчёта проекта.
# DEPENDENCIES: 0002_schedule.py, Alembic.

"""Store selected profiles and project automatic work settings."""

from alembic import op

revision = "0003_project_estimation"
down_revision = "0002_schedule"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE tasks ADD COLUMN explicit_positions BOOLEAN NOT NULL DEFAULT TRUE")
    op.execute("ALTER TABLE project_settings ADD COLUMN disabled_auto_work_types TEXT[] NOT NULL DEFAULT '{}'")
    op.execute("""
        ALTER TABLE task_slots
            DROP CONSTRAINT task_slots_project_id_slot_id_fkey,
            ADD COLUMN profile_id TEXT,
            ADD COLUMN work_type_id TEXT,
            ADD COLUMN auto_calculate BOOLEAN NOT NULL DEFAULT FALSE,
            ADD COLUMN template_slot_id TEXT GENERATED ALWAYS AS
                (CASE WHEN work_type_id IS NULL THEN slot_id END) STORED,
            ADD CONSTRAINT task_slots_template_fkey FOREIGN KEY (project_id, template_slot_id)
                REFERENCES project_slots (project_id, slot_id),
            ADD CONSTRAINT task_slots_profile_fkey FOREIGN KEY (project_id, profile_id)
                REFERENCES project_rates (project_id, profile_id),
            ADD CONSTRAINT task_slots_custom_check CHECK (
                work_type_id IS NULL OR (profile_id IS NOT NULL AND slot_id = 'custom:' || work_type_id || ':' || profile_id)
            )
    """)
    op.execute("""
        WITH duplicates AS (
            SELECT third.project_id FROM project_slots third
            JOIN project_slots fourth ON fourth.project_id = third.project_id
            WHERE third.slot_id = 'review_slot_3' AND fourth.slot_id = 'review_slot_4'
              AND third.profile_id = 'Java (Kotlin, Jmix, Scala) - Lead'
              AND fourth.profile_id = third.profile_id
        ), corrected AS (
            UPDATE project_slots slot SET profile_id = CASE slot.slot_id
                WHEN 'review_slot_3' THEN 'Java (Kotlin, Jmix, Scala) - Senior'
                ELSE 'Java (Kotlin, Jmix, Scala) - Middle' END
            FROM duplicates WHERE slot.project_id = duplicates.project_id
                AND slot.slot_id IN ('review_slot_3', 'review_slot_4')
            RETURNING slot.project_id
        )
        UPDATE projects SET revision = revision + 1
        WHERE id IN (SELECT project_id FROM corrected)
           OR EXISTS (SELECT 1 FROM tasks WHERE tasks.project_id = projects.id)
    """)
    op.execute("DELETE FROM task_slots WHERE entered_days = 0 AND manual_override IS NULL")
    op.execute("""
        UPDATE task_slots s SET profile_id = p.profile_id
        FROM project_slots p WHERE s.project_id = p.project_id AND s.slot_id = p.slot_id
    """)
    op.execute("""
        WITH positions AS (
            SELECT s.task_id, s.slot_id, p.work_type_id, s.profile_id, s.entered_days, s.manual_override
            FROM task_slots s
            JOIN project_slots p ON p.project_id = s.project_id AND p.slot_id = s.slot_id
        ), duplicates AS (
            SELECT task_id, work_type_id, profile_id, min(slot_id) AS keep_id,
                   sum(coalesce(manual_override, entered_days)) AS days
            FROM positions GROUP BY task_id, work_type_id, profile_id HAVING count(*) > 1
        ), removed AS (
            DELETE FROM task_slots s USING positions p, duplicates d
            WHERE s.task_id = p.task_id AND s.slot_id = p.slot_id AND p.task_id = d.task_id
              AND p.work_type_id = d.work_type_id AND p.profile_id = d.profile_id AND s.slot_id <> d.keep_id
        )
        UPDATE task_slots s SET entered_days = d.days, manual_override = NULL
        FROM duplicates d WHERE s.task_id = d.task_id AND s.slot_id = d.keep_id
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1 FROM task_slots WHERE profile_id IS NOT NULL OR work_type_id IS NOT NULL OR auto_calculate
            ) OR EXISTS (
                SELECT 1 FROM project_settings WHERE cardinality(disabled_auto_work_types) > 0
            ) THEN
                RAISE EXCEPTION 'Cannot downgrade while selected profiles or automatic work settings are stored';
            END IF;
        END $$
    """)
    op.execute("""
        ALTER TABLE task_slots
            DROP CONSTRAINT task_slots_template_fkey,
            DROP CONSTRAINT task_slots_profile_fkey,
            DROP CONSTRAINT task_slots_custom_check,
            DROP COLUMN template_slot_id,
            DROP COLUMN auto_calculate,
            DROP COLUMN work_type_id,
            DROP COLUMN profile_id,
            ADD CONSTRAINT task_slots_project_id_slot_id_fkey FOREIGN KEY (project_id, slot_id)
                REFERENCES project_slots (project_id, slot_id)
    """)
    op.drop_column("tasks", "explicit_positions")
    op.drop_column("project_settings", "disabled_auto_work_types")
