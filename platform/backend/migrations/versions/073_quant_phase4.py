"""Phase 4: isolate unverified quant datasets; keep original rows."""
from alembic import op

revision = "073_quant_phase4"
down_revision = "072_research_signals"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        DROP VIEW IF EXISTS quant_pit_predictions, quant_pit_models, quant_pit_trainings, quant_pit_datasets;
        CREATE VIEW quant_pit_datasets AS
          SELECT d.* FROM datasets d JOIN pit_datasets p
            ON p.workspace_id=d.workspace_id AND p.id::text=d.config->>'pit_dataset_id'
          WHERE d.kind='pit_real'
            AND coalesce(d.config->'verification'->>'verified','false')='true'
            AND coalesce(d.config->>'quality_status','') IN ('ready','limited');
        CREATE VIEW quant_pit_trainings AS
          SELECT tr.*, d.workspace_id FROM trainings tr
          JOIN quant_pit_datasets d ON d.id=tr.dataset_id
          JOIN tasks t ON t.id=tr.task_id AND t.workspace_id=d.workspace_id
          LEFT JOIN task_results r ON r.task_id=tr.task_id
          WHERE r.task_id IS NULL OR (r.payload->>'synthetic'='false' AND r.payload->>'mode'='point_in_time');
        CREATE VIEW quant_pit_models AS
          SELECT m.* FROM models m JOIN quant_pit_trainings tr
          ON tr.task_id=m.training_task_id AND tr.workspace_id=m.workspace_id
          JOIN task_results r ON r.task_id=tr.task_id
          WHERE m.lineage->>'dataset_version_id'=tr.dataset_id::text
            AND coalesce(m.lineage->>'synthetic','false')='false';
        CREATE VIEW quant_pit_predictions AS
          SELECT p.* FROM predictions p JOIN quant_pit_models m
          ON m.id=p.model_id AND m.workspace_id=p.workspace_id;
    """)


def downgrade():
    op.execute("""
        DROP VIEW IF EXISTS quant_pit_predictions, quant_pit_models, quant_pit_trainings, quant_pit_datasets;
        CREATE VIEW quant_pit_datasets AS
          SELECT d.* FROM datasets d JOIN pit_datasets p
            ON p.workspace_id=d.workspace_id AND p.id::text=d.config->>'pit_dataset_id'
          WHERE d.kind='pit_real' AND (p.requests_used>0 OR d.config->>'price_source'
            IN ('tencent_public_scraped','recorded_tencent','tencent_cache'));
        CREATE VIEW quant_pit_trainings AS
          SELECT tr.*, d.workspace_id FROM trainings tr
          JOIN quant_pit_datasets d ON d.id=tr.dataset_id
          JOIN tasks t ON t.id=tr.task_id AND t.workspace_id=d.workspace_id
          LEFT JOIN task_results r ON r.task_id=tr.task_id
          WHERE r.task_id IS NULL OR (r.payload->>'synthetic'='false' AND r.payload->>'mode'='point_in_time');
        CREATE VIEW quant_pit_models AS
          SELECT m.* FROM models m JOIN quant_pit_trainings tr
          ON tr.task_id=m.training_task_id AND tr.workspace_id=m.workspace_id
          JOIN task_results r ON r.task_id=tr.task_id
          WHERE m.lineage->>'dataset_version_id'=tr.dataset_id::text
            AND coalesce(m.lineage->>'synthetic','false')='false';
        CREATE VIEW quant_pit_predictions AS
          SELECT p.* FROM predictions p JOIN quant_pit_models m
          ON m.id=p.model_id AND m.workspace_id=p.workspace_id;
    """)
