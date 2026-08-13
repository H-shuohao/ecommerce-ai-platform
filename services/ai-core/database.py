import sqlite3
from pathlib import Path
from threading import Lock


DATABASE_PATH = Path(__file__).resolve().parent / "data" / "ai_core.db"


class Database:
    def __init__(self, path: str | Path = DATABASE_PATH) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.lock = Lock()
        self._create_tables()

    def _create_tables(self) -> None:
        with self.lock, self.connection:
            self.connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_runs (
                    id TEXT PRIMARY KEY,
                    agent_name TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT,
                    status TEXT NOT NULL,
                    rag_used INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tool_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES agent_runs(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_runs_created_at
                ON agent_runs(created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_tool_calls_run_id
                ON tool_calls(run_id);

                CREATE TABLE IF NOT EXISTS conversation_sessions (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    current_product_id TEXT
                );

                CREATE TABLE IF NOT EXISTS conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES conversation_sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_conversation_messages_session
                ON conversation_messages(session_id, id DESC);

                CREATE TABLE IF NOT EXISTS content_drafts (
                    id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    tone TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    hashtags_json TEXT NOT NULL,
                    source_facts_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
                    review_comment TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_content_drafts_status_created
                ON content_drafts(status, created_at DESC);

                CREATE TABLE IF NOT EXISTS content_generation_jobs (
                    id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE,
                    product_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    tone TEXT NOT NULL,
                    status TEXT NOT NULL
                        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
                    draft_id TEXT,
                    error TEXT,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    FOREIGN KEY (draft_id) REFERENCES content_drafts(id) ON DELETE SET NULL
                );

                CREATE INDEX IF NOT EXISTS idx_content_generation_jobs_status_created
                ON content_generation_jobs(status, created_at DESC);

                CREATE TABLE IF NOT EXISTS evaluation_runs (
                    id TEXT PRIMARY KEY,
                    suite_name TEXT NOT NULL,
                    suite_version TEXT NOT NULL,
                    total_cases INTEGER NOT NULL,
                    passed_cases INTEGER NOT NULL,
                    failed_cases INTEGER NOT NULL,
                    pass_rate REAL NOT NULL,
                    tool_selection_accuracy REAL NOT NULL,
                    average_duration_ms REAL NOT NULL,
                    p50_duration_ms REAL NOT NULL DEFAULT 0,
                    p95_duration_ms REAL NOT NULL DEFAULT 0,
                    failure_summary_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS evaluation_case_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    case_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    passed INTEGER NOT NULL,
                    expected_tools_json TEXT NOT NULL,
                    actual_tools_json TEXT NOT NULL,
                    answer TEXT,
                    duration_ms INTEGER NOT NULL,
                    failures_json TEXT NOT NULL,
                    failure_types_json TEXT NOT NULL DEFAULT '[]',
                    FOREIGN KEY (run_id) REFERENCES evaluation_runs(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_evaluation_runs_created
                ON evaluation_runs(created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_evaluation_results_run
                ON evaluation_case_results(run_id, id);

                CREATE TABLE IF NOT EXISTS data_releases (
                    id TEXT PRIMARY KEY,
                    dataset TEXT NOT NULL,
                    version_hash TEXT NOT NULL,
                    quality_score REAL NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('published', 'blocked')),
                    is_active INTEGER NOT NULL DEFAULT 0,
                    snapshot_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_data_releases_dataset_created
                ON data_releases(dataset, created_at DESC);

                CREATE TABLE IF NOT EXISTS media_assets (
                    id TEXT PRIMARY KEY,
                    asset_type TEXT NOT NULL CHECK (asset_type IN ('image', 'video', 'text')),
                    title TEXT NOT NULL,
                    uri TEXT NOT NULL,
                    product_id TEXT,
                    source TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    storage_provider TEXT NOT NULL DEFAULT 'external'
                        CHECK (storage_provider IN ('external', 'local')),
                    original_filename TEXT,
                    content_type TEXT,
                    size_bytes INTEGER,
                    sha256 TEXT,
                    status TEXT NOT NULL CHECK (status IN ('active', 'archived')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_media_assets_product_type
                ON media_assets(product_id, asset_type, created_at DESC);

                CREATE TABLE IF NOT EXISTS live_clip_pipeline_jobs (
                    id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE,
                    request_fingerprint TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    source_asset_id TEXT NOT NULL,
                    transcript_json TEXT NOT NULL,
                    transcript_segment_count INTEGER NOT NULL,
                    transcript_source TEXT NOT NULL DEFAULT 'provided'
                        CHECK (transcript_source IN ('provided', 'asr')),
                    max_clips INTEGER NOT NULL,
                    status TEXT NOT NULL
                        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
                    stage TEXT NOT NULL DEFAULT 'queued'
                        CHECK (stage IN (
                            'queued', 'transcribing', 'planning',
                            'cutting', 'completed', 'failed'
                        )),
                    planned_asset_ids_json TEXT NOT NULL DEFAULT '[]',
                    output_asset_ids_json TEXT NOT NULL DEFAULT '[]',
                    error TEXT,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    FOREIGN KEY (source_asset_id) REFERENCES media_assets(id)
                        ON DELETE RESTRICT
                );

                CREATE INDEX IF NOT EXISTS idx_live_clip_jobs_status_created
                ON live_clip_pipeline_jobs(status, created_at DESC);

                CREATE TABLE IF NOT EXISTS auth_users (
                    username TEXT PRIMARY KEY,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('viewer', 'service', 'admin')),
                    is_active INTEGER NOT NULL DEFAULT 1,
                    token_version INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS login_audits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    reason TEXT,
                    client_ip TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_login_audits_created
                ON login_audits(created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_login_audits_username
                ON login_audits(username, created_at DESC);

                CREATE TABLE IF NOT EXISTS operations_staging (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    records_json TEXT NOT NULL,
                    quality_report_json TEXT NOT NULL,
                    ready_to_publish INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_operations_staging_created
                ON operations_staging(created_at DESC);

                CREATE TABLE IF NOT EXISTS operations_releases (
                    id TEXT PRIMARY KEY,
                    staging_id TEXT NOT NULL,
                    version_hash TEXT NOT NULL,
                    quality_score REAL NOT NULL,
                    row_count INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('published', 'blocked')),
                    is_active INTEGER NOT NULL DEFAULT 0,
                    records_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (staging_id) REFERENCES operations_staging(id)
                        ON DELETE RESTRICT
                );

                CREATE INDEX IF NOT EXISTS idx_operations_releases_created
                ON operations_releases(created_at DESC);

                CREATE TABLE IF NOT EXISTS operations_analyses (
                    id TEXT PRIMARY KEY,
                    release_id TEXT NOT NULL,
                    date_from TEXT NOT NULL,
                    date_to TEXT NOT NULL,
                    group_by_key TEXT NOT NULL,
                    status TEXT NOT NULL
                        CHECK (status IN ('pending', 'approved', 'rejected')),
                    metrics_json TEXT NOT NULL,
                    groups_json TEXT NOT NULL,
                    anomalies_json TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    suggestions_json TEXT NOT NULL,
                    model_used INTEGER NOT NULL DEFAULT 0,
                    model_error TEXT,
                    review_comment TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (release_id) REFERENCES operations_releases(id)
                        ON DELETE RESTRICT
                );

                CREATE INDEX IF NOT EXISTS idx_operations_analyses_created
                ON operations_analyses(created_at DESC);

                CREATE TABLE IF NOT EXISTS operations_tasks (
                    id TEXT PRIMARY KEY,
                    analysis_id TEXT NOT NULL,
                    suggestion_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    scope_key TEXT NOT NULL,
                    status TEXT NOT NULL
                        CHECK (status IN ('todo', 'in_progress', 'completed', 'cancelled')),
                    baseline_metrics_json TEXT NOT NULL,
                    measurement_release_id TEXT,
                    result_metrics_json TEXT,
                    result_delta_json TEXT,
                    result_note TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    FOREIGN KEY (analysis_id) REFERENCES operations_analyses(id)
                        ON DELETE CASCADE,
                    UNIQUE (analysis_id, suggestion_id)
                );

                CREATE INDEX IF NOT EXISTS idx_operations_tasks_status_created
                ON operations_tasks(status, created_at DESC);

                CREATE TABLE IF NOT EXISTS public_demo_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    usage_day TEXT NOT NULL,
                    client_ip TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_public_demo_usage_day_ip
                ON public_demo_usage(usage_day, client_ip);
                """
            )
            session_columns = {
                row["name"]
                for row in self.connection.execute(
                    "PRAGMA table_info(conversation_sessions)"
                ).fetchall()
            }
            if "current_product_id" not in session_columns:
                self.connection.execute(
                    "ALTER TABLE conversation_sessions "
                    "ADD COLUMN current_product_id TEXT"
                )
            evaluation_columns = {
                row["name"]
                for row in self.connection.execute(
                    "PRAGMA table_info(evaluation_runs)"
                ).fetchall()
            }
            evaluation_migrations = {
                "p50_duration_ms": (
                    "ALTER TABLE evaluation_runs "
                    "ADD COLUMN p50_duration_ms REAL NOT NULL DEFAULT 0"
                ),
                "p95_duration_ms": (
                    "ALTER TABLE evaluation_runs "
                    "ADD COLUMN p95_duration_ms REAL NOT NULL DEFAULT 0"
                ),
                "failure_summary_json": (
                    "ALTER TABLE evaluation_runs "
                    "ADD COLUMN failure_summary_json TEXT NOT NULL DEFAULT '{}'"
                ),
            }
            for column, statement in evaluation_migrations.items():
                if column not in evaluation_columns:
                    self.connection.execute(statement)
            result_columns = {
                row["name"]
                for row in self.connection.execute(
                    "PRAGMA table_info(evaluation_case_results)"
                ).fetchall()
            }
            if "failure_types_json" not in result_columns:
                self.connection.execute(
                    "ALTER TABLE evaluation_case_results "
                    "ADD COLUMN failure_types_json TEXT NOT NULL DEFAULT '[]'"
                )
            media_asset_columns = {
                row["name"]
                for row in self.connection.execute(
                    "PRAGMA table_info(media_assets)"
                ).fetchall()
            }
            media_asset_migrations = {
                "storage_provider": (
                    "ALTER TABLE media_assets ADD COLUMN "
                    "storage_provider TEXT NOT NULL DEFAULT 'external'"
                ),
                "original_filename": (
                    "ALTER TABLE media_assets ADD COLUMN original_filename TEXT"
                ),
                "content_type": (
                    "ALTER TABLE media_assets ADD COLUMN content_type TEXT"
                ),
                "size_bytes": (
                    "ALTER TABLE media_assets ADD COLUMN size_bytes INTEGER"
                ),
                "sha256": "ALTER TABLE media_assets ADD COLUMN sha256 TEXT",
            }
            for column, statement in media_asset_migrations.items():
                if column not in media_asset_columns:
                    self.connection.execute(statement)
            self.connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_assets_sha256 "
                "ON media_assets(sha256)"
            )
            live_clip_columns = {
                row["name"]
                for row in self.connection.execute(
                    "PRAGMA table_info(live_clip_pipeline_jobs)"
                ).fetchall()
            }
            if "transcript_source" not in live_clip_columns:
                self.connection.execute(
                    "ALTER TABLE live_clip_pipeline_jobs "
                    "ADD COLUMN transcript_source TEXT NOT NULL "
                    "DEFAULT 'provided'"
                )
            if "stage" not in live_clip_columns:
                self.connection.execute(
                    "ALTER TABLE live_clip_pipeline_jobs "
                    "ADD COLUMN stage TEXT NOT NULL DEFAULT 'queued'"
                )
            auth_user_columns = {
                row["name"]
                for row in self.connection.execute(
                    "PRAGMA table_info(auth_users)"
                ).fetchall()
            }
            if "token_version" not in auth_user_columns:
                self.connection.execute(
                    "ALTER TABLE auth_users "
                    "ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0"
                )


database = Database()
