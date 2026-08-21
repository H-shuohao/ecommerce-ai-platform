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
        self._migrate_auth_role_constraint()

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
                    role TEXT NOT NULL CHECK (role IN (
                        'viewer', 'service', 'admin', 'manager', 'operator',
                        'customer_service', 'system_admin'
                    )),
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

                CREATE TABLE IF NOT EXISTS business_products (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    brand TEXT NOT NULL,
                    price REAL NOT NULL CHECK (price >= 0),
                    description TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('draft', 'active', 'inactive')),
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_business_products_status_category
                ON business_products(status, category, updated_at DESC);

                CREATE TABLE IF NOT EXISTS inventory_balances (
                    product_id TEXT PRIMARY KEY,
                    available_quantity INTEGER NOT NULL DEFAULT 0 CHECK (available_quantity >= 0),
                    reserved_quantity INTEGER NOT NULL DEFAULT 0 CHECK (reserved_quantity >= 0),
                    safety_stock INTEGER NOT NULL DEFAULT 5 CHECK (safety_stock >= 0),
                    version INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (product_id) REFERENCES business_products(id) ON DELETE RESTRICT
                );

                CREATE TABLE IF NOT EXISTS inventory_movements (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id TEXT NOT NULL,
                    delta INTEGER NOT NULL,
                    balance_after INTEGER NOT NULL CHECK (balance_after >= 0),
                    reason TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (product_id) REFERENCES business_products(id) ON DELETE RESTRICT
                );

                CREATE INDEX IF NOT EXISTS idx_inventory_movements_product_created
                ON inventory_movements(product_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS business_orders (
                    id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('paid', 'shipped', 'completed', 'cancelled')),
                    total_amount REAL NOT NULL CHECK (total_amount >= 0),
                    tracking_number TEXT,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_business_orders_status_created
                ON business_orders(status, created_at DESC);

                CREATE TABLE IF NOT EXISTS business_order_items (
                    order_id TEXT NOT NULL,
                    line_no INTEGER NOT NULL,
                    product_id TEXT NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
                    unit_price REAL NOT NULL CHECK (unit_price >= 0),
                    PRIMARY KEY (order_id, line_no),
                    FOREIGN KEY (order_id) REFERENCES business_orders(id) ON DELETE CASCADE,
                    FOREIGN KEY (product_id) REFERENCES business_products(id) ON DELETE RESTRICT
                );

                CREATE TABLE IF NOT EXISTS business_order_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    from_status TEXT,
                    to_status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (order_id) REFERENCES business_orders(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_business_order_events_order_created
                ON business_order_events(order_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS business_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    before_json TEXT NOT NULL,
                    after_json TEXT NOT NULL,
                    request_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_business_audit_entity_created
                ON business_audit_logs(entity_type, entity_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS self_check_reports (
                    id TEXT PRIMARY KEY,
                    mode TEXT NOT NULL CHECK (mode IN ('runtime', 'engineering')),
                    status TEXT NOT NULL CHECK (status IN ('passed', 'warning', 'failed', 'skipped')),
                    report_json TEXT NOT NULL,
                    generated_at TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_self_check_reports_mode_generated
                ON self_check_reports(mode, generated_at DESC);

                CREATE TABLE IF NOT EXISTS hotspot_runs (
                    id TEXT PRIMARY KEY,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    slot TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    window_start TEXT NOT NULL,
                    window_end TEXT NOT NULL,
                    scheduled_for TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('queued', 'running', 'succeeded',
                                   'no_candidate', 'failed')
                    ),
                    source_summary_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_hotspot_runs_status_scheduled
                ON hotspot_runs(status, scheduled_for DESC);

                CREATE TABLE IF NOT EXISTS hotspot_candidates (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    scores_json TEXT NOT NULL,
                    total_score REAL NOT NULL,
                    fact_confidence REAL NOT NULL,
                    fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('candidate', 'selected', 'blocked', 'rejected')
                    ),
                    blocked_reason TEXT,
                    created_at TEXT NOT NULL,
                    selected_at TEXT,
                    FOREIGN KEY (run_id) REFERENCES hotspot_runs(id) ON DELETE CASCADE,
                    UNIQUE (run_id, fingerprint)
                );

                CREATE INDEX IF NOT EXISTS idx_hotspot_candidates_score
                ON hotspot_candidates(total_score DESC, created_at DESC);

                CREATE INDEX IF NOT EXISTS idx_hotspot_candidates_fingerprint
                ON hotspot_candidates(fingerprint, created_at DESC);

                CREATE TABLE IF NOT EXISTS editorial_articles (
                    id TEXT PRIMARY KEY,
                    candidate_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    title_candidates_json TEXT NOT NULL,
                    selected_title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    body TEXT NOT NULL,
                    citations_json TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    verification_mode TEXT NOT NULL DEFAULT 'verified' CHECK (
                        verification_mode IN ('verified', 'observation')
                    ),
                    compliance_json TEXT,
                    status TEXT NOT NULL CHECK (
                        status IN ('generating', 'pending_review',
                                   'changes_requested', 'approved',
                                   'ready_to_fill', 'filled', 'published')
                    ),
                    version INTEGER NOT NULL DEFAULT 1,
                    review_comment TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (candidate_id) REFERENCES hotspot_candidates(id)
                        ON DELETE RESTRICT,
                    UNIQUE (candidate_id, platform)
                );

                CREATE INDEX IF NOT EXISTS idx_editorial_articles_status
                ON editorial_articles(status, updated_at DESC);

                CREATE TABLE IF NOT EXISTS article_images (
                    id TEXT PRIMARY KEY,
                    article_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('cover', 'body')),
                    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 3),
                    asset_id TEXT,
                    generation_method TEXT NOT NULL CHECK (
                        generation_method IN ('volc_generated', 'official',
                                              'screenshot', 'codex_generated',
                                              'manual')
                    ),
                    source_url TEXT,
                    attribution TEXT,
                    prompt TEXT,
                    sha256 TEXT,
                    review_status TEXT NOT NULL CHECK (
                        review_status IN ('pending', 'approved', 'rejected')
                    ),
                    rejection_reason TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (article_id) REFERENCES editorial_articles(id)
                        ON DELETE CASCADE,
                    FOREIGN KEY (asset_id) REFERENCES media_assets(id)
                        ON DELETE SET NULL,
                    UNIQUE (article_id, role, position)
                );

                CREATE INDEX IF NOT EXISTS idx_article_images_article
                ON article_images(article_id, role, position);

                CREATE TABLE IF NOT EXISTS article_image_plans (
                    article_id TEXT PRIMARY KEY,
                    article_version INTEGER NOT NULL,
                    content_summary TEXT NOT NULL,
                    items_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('pending_review', 'approved')
                    ),
                    needs_review INTEGER NOT NULL DEFAULT 1,
                    review_reason TEXT,
                    model_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (article_id) REFERENCES editorial_articles(id)
                        ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS publication_packages (
                    id TEXT PRIMARY KEY,
                    article_id TEXT NOT NULL UNIQUE,
                    platform TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body_html TEXT NOT NULL,
                    body_text TEXT NOT NULL,
                    image_ids_json TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    browser_fill_manifest_json TEXT NOT NULL,
                    preview_asset_id TEXT,
                    status TEXT NOT NULL CHECK (
                        status IN ('ready', 'filled', 'published')
                    ),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (article_id) REFERENCES editorial_articles(id)
                        ON DELETE CASCADE,
                    FOREIGN KEY (preview_asset_id) REFERENCES media_assets(id)
                        ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS publication_records (
                    id TEXT PRIMARY KEY,
                    package_id TEXT NOT NULL UNIQUE,
                    article_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    article_url TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    notes TEXT,
                    published_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (package_id) REFERENCES publication_packages(id)
                        ON DELETE RESTRICT,
                    FOREIGN KEY (article_id) REFERENCES editorial_articles(id)
                        ON DELETE RESTRICT
                );

                CREATE INDEX IF NOT EXISTS idx_publication_records_published
                ON publication_records(published_at DESC);

                CREATE TABLE IF NOT EXISTS performance_snapshots (
                    id TEXT PRIMARY KEY,
                    publication_id TEXT NOT NULL,
                    checkpoint_hours INTEGER NOT NULL CHECK (
                        checkpoint_hours IN (24, 48, 72)
                    ),
                    impressions INTEGER NOT NULL CHECK (impressions >= 0),
                    reads INTEGER NOT NULL CHECK (reads >= 0),
                    likes INTEGER NOT NULL CHECK (likes >= 0),
                    comments INTEGER NOT NULL CHECK (comments >= 0),
                    favorites INTEGER NOT NULL CHECK (favorites >= 0),
                    shares INTEGER NOT NULL CHECK (shares >= 0),
                    completion_rate REAL,
                    recorded_at TEXT NOT NULL,
                    FOREIGN KEY (publication_id) REFERENCES publication_records(id)
                        ON DELETE CASCADE,
                    UNIQUE (publication_id, checkpoint_hours)
                );

                CREATE INDEX IF NOT EXISTS idx_performance_snapshots_publication
                ON performance_snapshots(publication_id, checkpoint_hours);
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
            publication_package_columns = {
                row["name"]
                for row in self.connection.execute(
                    "PRAGMA table_info(publication_packages)"
                ).fetchall()
            }
            if "preview_asset_id" not in publication_package_columns:
                self.connection.execute(
                    "ALTER TABLE publication_packages ADD COLUMN preview_asset_id TEXT"
                )
            editorial_article_columns = {
                row["name"]
                for row in self.connection.execute(
                    "PRAGMA table_info(editorial_articles)"
                ).fetchall()
            }
            if "verification_mode" not in editorial_article_columns:
                self.connection.execute(
                    "ALTER TABLE editorial_articles ADD COLUMN "
                    "verification_mode TEXT NOT NULL DEFAULT 'verified'"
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

    def _migrate_auth_role_constraint(self) -> None:
        """Expand the legacy three-role CHECK without losing local accounts."""
        with self.lock:
            row = self.connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='auth_users'"
            ).fetchone()
            if row is None or "system_admin" in (row["sql"] or ""):
                return
            self.connection.execute("PRAGMA foreign_keys = OFF")
            try:
                with self.connection:
                    self.connection.executescript(
                        """
                        ALTER TABLE auth_users RENAME TO auth_users_legacy;
                        CREATE TABLE auth_users (
                            username TEXT PRIMARY KEY,
                            password_hash TEXT NOT NULL,
                            role TEXT NOT NULL CHECK (role IN (
                                'viewer', 'service', 'admin', 'manager', 'operator',
                                'customer_service', 'system_admin'
                            )),
                            is_active INTEGER NOT NULL DEFAULT 1,
                            token_version INTEGER NOT NULL DEFAULT 0,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        );
                        INSERT INTO auth_users
                        SELECT username,password_hash,role,is_active,token_version,created_at,updated_at
                        FROM auth_users_legacy;
                        DROP TABLE auth_users_legacy;
                        """
                    )
            finally:
                self.connection.execute("PRAGMA foreign_keys = ON")


database = Database()
