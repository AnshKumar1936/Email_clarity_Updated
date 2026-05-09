import sqlite3
import json
import time
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime
from contextlib import contextmanager


class GmailDatabase:
    
    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            project_dir = Path(__file__).parent
            db_path = project_dir / "gmail.db"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.current_schema_version = 3
    
    @contextmanager
    def get_connection(self):
        """Context manager for database connections"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    
    def initialize_database(self) -> None:
        """Initialize database with schema migration support"""
        with self.get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY,
                    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    description TEXT
                )
            """)
            
            current_version = self._get_current_schema_version(conn)
            
            if current_version == 0:
                self._create_schema_v1(conn)
                self._set_schema_version(conn, 1, "Initial Gmail schema")
                # Continue with migrations to reach current version
                self._migrate_schema(conn, 1, self.current_schema_version)
            elif current_version < self.current_schema_version:
                self._migrate_schema(conn, current_version, self.current_schema_version)
    
    def _get_current_schema_version(self, conn: sqlite3.Connection) -> int:
        """Get the current schema version from database"""
        cursor = conn.execute("SELECT MAX(version) FROM schema_version")
        result = cursor.fetchone()
        return result[0] if result[0] is not None else 0
    
    def _set_schema_version(self, conn: sqlite3.Connection, version: int, description: str) -> None:
        """Set the schema version"""
        conn.execute(
            "INSERT INTO schema_version (version, description) VALUES (?, ?)",
            (version, description)
        )
    
    def _create_schema_v1(self, conn: sqlite3.Connection) -> None:
        """Create initial schema version 1"""
        
        conn.execute("""
            CREATE TABLE threads (
                thread_id TEXT PRIMARY KEY,
                history_id TEXT,
                last_message_id TEXT,
                latest_message_timestamp TIMESTAMP,
                subject TEXT,
                participants TEXT,  -- JSON array
                latest_sender TEXT,
                recipient_summary TEXT,
                label_ids TEXT,     -- JSON array
                unread_flag BOOLEAN DEFAULT 1,
                starred_flag BOOLEAN DEFAULT 0,
                attachment_flag BOOLEAN DEFAULT 0,
                attachment_metadata_summary TEXT,  -- JSON
                raw_thread_data TEXT,  -- Full Gmail API response
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE TABLE triage_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                classification TEXT,
                recommendation TEXT,
                confidence REAL,
                rationale TEXT,
                summary TEXT,
                protected_status TEXT DEFAULT 'none',
                protected_reason TEXT,
                policy_version INTEGER DEFAULT 1,
                classifier_version TEXT,
                fetch_scope_id TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE review_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                approval_status TEXT DEFAULT 'pending',  -- pending, approved, rejected, manual_review
                reviewed_by_user TEXT,
                review_reason TEXT,
                operation_id TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE action_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                operation_id TEXT UNIQUE NOT NULL,
                thread_id TEXT NOT NULL,
                action_type TEXT,  -- archive, trash, apply_label, remove_label, mark_read
                action_parameters TEXT,  -- JSON
                status TEXT DEFAULT 'pending',  -- pending, executing, completed, failed, conflict, rolled_back
                preview_data TEXT,  -- JSON - exact changes preview
                execution_result TEXT,  -- JSON
                error_message TEXT,
                retry_count INTEGER DEFAULT 0,
                max_retries INTEGER DEFAULT 3,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                executed_at TIMESTAMP,
                completed_at TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE action_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                operation_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                action_type TEXT,
                action_parameters TEXT,  -- JSON
                status TEXT,
                execution_result TEXT,  -- JSON
                policy_version INTEGER,
                classifier_version TEXT,
                material_change_detected BOOLEAN DEFAULT 0,
                rollback_available BOOLEAN DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE protected_classes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                class_type TEXT NOT NULL,  -- sender, domain, label, keyword
                class_value TEXT NOT NULL,
                protection_level TEXT DEFAULT 'strict',  -- strict, moderate
                description TEXT,
                enabled BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(class_type, class_value)
            )
        """)
        
        conn.execute("""
            CREATE TABLE feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                latest_message_id TEXT,
                original_classification TEXT,
                original_recommendation TEXT,
                original_confidence REAL,
                protected_status TEXT,
                policy_version INTEGER,
                classifier_version TEXT,
                user_decision TEXT,  -- classification_wrong, recommendation_wrong, etc.
                correction_type TEXT,
                note TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE fetch_state (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fetch_scope_id TEXT UNIQUE NOT NULL,
                last_fetch_time TIMESTAMP,
                threads_fetched INTEGER DEFAULT 0,
                max_threads INTEGER,
                label_filter TEXT,
                date_filter_days INTEGER,
                last_history_id TEXT,
                fetch_status TEXT DEFAULT 'completed',
                error_message TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE TABLE oauth_tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_email TEXT UNIQUE NOT NULL,
                access_token TEXT,
                refresh_token TEXT,
                token_expires_at TIMESTAMP,
                scope TEXT,
                storage_method TEXT DEFAULT 'encrypted_file',  -- keychain, encrypted_file, plaintext
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE TABLE automation_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_name TEXT UNIQUE NOT NULL,
                rule_version INTEGER DEFAULT 1,
                enabled BOOLEAN DEFAULT 1,
                rule_type TEXT NOT NULL,  -- category, sender, domain, keyword, confidence
                rule_filter TEXT NOT NULL,  -- JSON filter criteria
                action_type TEXT NOT NULL,  -- archive, trash, apply_label, remove_label, mark_read
                action_parameters TEXT,  -- JSON parameters
                confidence_threshold REAL DEFAULT 0.8,
                risk_level TEXT DEFAULT 'low',  -- low, medium, high
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_used TIMESTAMP,
                usage_count INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0
            )
        """)
        
        conn.execute("""
            CREATE TABLE automation_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                execution_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                rule_id INTEGER NOT NULL,
                rule_name TEXT NOT NULL,
                rule_version INTEGER,
                action_type TEXT NOT NULL,
                action_parameters TEXT,  -- JSON
                execution_status TEXT NOT NULL,  -- success, skipped, error, collision
                execution_result TEXT,  -- JSON result or error message
                confidence REAL,
                risk_score REAL,
                material_change_detected BOOLEAN DEFAULT 0,
                protected_override BOOLEAN DEFAULT 0,
                exception_reason TEXT,
                execution_time_ms INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id),
                FOREIGN KEY (rule_id) REFERENCES automation_rules (id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE daily_digests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                digest_date TEXT UNIQUE NOT NULL,  -- YYYY-MM-DD
                execution_id TEXT NOT NULL,
                execution_start TIMESTAMP,
                execution_end TIMESTAMP,
                total_threads_processed INTEGER DEFAULT 0,
                actions_automated INTEGER DEFAULT 0,
                threads_skipped INTEGER DEFAULT 0,
                exceptions_raised INTEGER DEFAULT 0,
                rules_applied INTEGER DEFAULT 0,
                execution_summary TEXT,  -- JSON summary
                digest_html_path TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE TABLE automation_exceptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                execution_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                exception_type TEXT NOT NULL,  -- low_confidence, rule_collision, protected_class, new_sender, error
                exception_details TEXT,  -- JSON details
                severity TEXT DEFAULT 'medium',  -- low, medium, high, critical
                resolution_status TEXT DEFAULT 'pending',  -- pending, reviewed, resolved
                resolution_note TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE automation_schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                schedule_name TEXT UNIQUE NOT NULL,
                enabled BOOLEAN DEFAULT 1,
                schedule_type TEXT NOT NULL,  -- daily, hourly, manual
                schedule_config TEXT,  -- JSON config (time, days, etc.)
                last_execution TIMESTAMP,
                next_execution TIMESTAMP,
                execution_count INTEGER DEFAULT 0,
                last_success BOOLEAN,
                last_error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE TABLE rule_version_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id INTEGER NOT NULL,
                rule_name TEXT NOT NULL,
                version_from INTEGER,
                version_to INTEGER NOT NULL,
                change_type TEXT NOT NULL,  -- created, updated, disabled, enabled, deleted
                change_summary TEXT,
                old_config TEXT,  -- JSON
                new_config TEXT,  -- JSON
                changed_by TEXT,  -- system, user
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (rule_id) REFERENCES automation_rules (id)
            )
        """)
        
        indexes = [
            "CREATE INDEX idx_threads_latest_timestamp ON threads (latest_message_timestamp)",
            "CREATE INDEX idx_threads_unread ON threads (unread_flag)",
            "CREATE INDEX idx_triage_thread_id ON triage_results (thread_id)",
            "CREATE INDEX idx_triage_classification ON triage_results (classification)",
            "CREATE INDEX idx_review_status ON review_queue (approval_status)",
            "CREATE INDEX idx_action_status ON action_queue (status)",
            "CREATE INDEX idx_action_operation_id ON action_queue (operation_id)",
            "CREATE INDEX idx_history_thread_id ON action_history (thread_id)",
            "CREATE INDEX idx_feedback_thread_id ON feedback (thread_id)",
            "CREATE INDEX idx_automation_rules_enabled ON automation_rules (enabled)",
            "CREATE INDEX idx_automation_rules_type ON automation_rules (rule_type)",
            "CREATE INDEX idx_automation_log_execution_id ON automation_log (execution_id)",
            "CREATE INDEX idx_automation_log_thread_id ON automation_log (thread_id)",
            "CREATE INDEX idx_automation_log_status ON automation_log (execution_status)",
            "CREATE INDEX idx_automation_log_created_at ON automation_log (created_at)",
            "CREATE INDEX idx_daily_digests_date ON daily_digests (digest_date)",
            "CREATE INDEX idx_automation_exceptions_type ON automation_exceptions (exception_type)",
            "CREATE INDEX idx_automation_exceptions_status ON automation_exceptions (resolution_status)",
            "CREATE INDEX idx_automation_schedule_enabled ON automation_schedule (enabled)",
            "CREATE INDEX idx_rule_version_history_rule_id ON rule_version_history (rule_id)",
            "CREATE INDEX idx_protected_enabled ON protected_classes (enabled)",
            "CREATE INDEX idx_fetch_scope ON fetch_state (fetch_scope_id)"
        ]
        
        for index_sql in indexes:
            conn.execute(index_sql)
    
    def _migrate_schema(self, conn: sqlite3.Connection, from_version: int, to_version: int) -> None:
        """Handle schema migrations"""
        if from_version < 2 and to_version >= 2:
            self._migrate_to_v2(conn)
        
        if from_version < 3 and to_version >= 3:
            self._migrate_to_v3(conn)
        
        conn.execute(f"PRAGMA user_version = {to_version}")
    
    def _migrate_to_v2(self, conn: sqlite3.Connection) -> None:
        """Migrate to schema version 2 (add P3 automation tables)"""
        print("📊 Migrating database to P3 schema...")
        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS automation_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_name TEXT UNIQUE NOT NULL,
                rule_version INTEGER DEFAULT 1,
                enabled BOOLEAN DEFAULT 1,
                rule_type TEXT NOT NULL,  -- category, sender, domain, keyword, confidence
                rule_filter TEXT NOT NULL,  -- JSON filter criteria
                action_type TEXT NOT NULL,  -- archive, trash, apply_label, remove_label, mark_read
                action_parameters TEXT,  -- JSON parameters
                confidence_threshold REAL DEFAULT 0.8,
                risk_level TEXT DEFAULT 'low',  -- low, medium, high
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_used TIMESTAMP,
                usage_count INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0
            )
        """)
        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS automation_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                execution_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                rule_id INTEGER NOT NULL,
                rule_name TEXT NOT NULL,
                rule_version INTEGER,
                action_type TEXT NOT NULL,
                action_parameters TEXT,  -- JSON
                execution_status TEXT NOT NULL,  -- success, skipped, error, collision
                execution_result TEXT,  -- JSON result or error message
                confidence REAL,
                risk_score REAL,
                material_change_detected BOOLEAN DEFAULT 0,
                protected_override BOOLEAN DEFAULT 0,
                exception_reason TEXT,
                execution_time_ms INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id),
                FOREIGN KEY (rule_id) REFERENCES automation_rules (id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_digests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                digest_date TEXT UNIQUE NOT NULL,  -- YYYY-MM-DD
                execution_id TEXT NOT NULL,
                execution_start TIMESTAMP,
                execution_end TIMESTAMP,
                total_threads_processed INTEGER DEFAULT 0,
                actions_automated INTEGER DEFAULT 0,
                threads_skipped INTEGER DEFAULT 0,
                exceptions_raised INTEGER DEFAULT 0,
                rules_applied INTEGER DEFAULT 0,
                execution_summary TEXT,  -- JSON summary
                digest_html_path TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS automation_exceptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                execution_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                exception_type TEXT NOT NULL,  -- low_confidence, rule_collision, protected_class, new_sender, error
                exception_details TEXT,  -- JSON details
                severity TEXT DEFAULT 'medium',  -- low, medium, high, critical
                resolution_status TEXT DEFAULT 'pending',  -- pending, reviewed, resolved
                resolution_note TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id)
            )
        """)
        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS automation_schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                schedule_name TEXT UNIQUE NOT NULL,
                enabled BOOLEAN DEFAULT 1,
                schedule_type TEXT NOT NULL,  -- daily, hourly, manual
                schedule_config TEXT,  -- JSON config (time, days, etc.)
                last_execution TIMESTAMP,
                next_execution TIMESTAMP,
                execution_count INTEGER DEFAULT 0,
                last_success BOOLEAN,
                last_error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS rule_version_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id INTEGER NOT NULL,
                rule_name TEXT NOT NULL,
                version_from INTEGER,
                version_to INTEGER NOT NULL,
                change_type TEXT NOT NULL,  -- created, updated, disabled, enabled, deleted
                change_summary TEXT,
                old_config TEXT,  -- JSON
                new_config TEXT,  -- JSON
                changed_by TEXT,  -- system, user
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (rule_id) REFERENCES automation_rules (id)
            )
        """)
        
        p3_indexes = [
            "CREATE INDEX IF NOT EXISTS idx_automation_rules_enabled ON automation_rules (enabled)",
            "CREATE INDEX IF NOT EXISTS idx_automation_rules_type ON automation_rules (rule_type)",
            "CREATE INDEX IF NOT EXISTS idx_automation_log_execution_id ON automation_log (execution_id)",
            "CREATE INDEX IF NOT EXISTS idx_automation_log_thread_id ON automation_log (thread_id)",
            "CREATE INDEX IF NOT EXISTS idx_automation_log_status ON automation_log (execution_status)",
            "CREATE INDEX IF NOT EXISTS idx_automation_log_created_at ON automation_log (created_at)",
            "CREATE INDEX IF NOT EXISTS idx_daily_digests_date ON daily_digests (digest_date)",
            "CREATE INDEX IF NOT EXISTS idx_automation_exceptions_type ON automation_exceptions (exception_type)",
            "CREATE INDEX IF NOT EXISTS idx_automation_exceptions_status ON automation_exceptions (resolution_status)",
            "CREATE INDEX IF NOT EXISTS idx_automation_schedule_enabled ON automation_schedule (enabled)",
            "CREATE INDEX IF NOT EXISTS idx_rule_version_history_rule_id ON rule_version_history (rule_id)"
        ]
        
        for index_sql in p3_indexes:
            conn.execute(index_sql)
        
        print("✅ P3 schema migration completed")
    
    def _migrate_to_v3(self, conn: sqlite3.Connection) -> None:
        """Migrate to schema version 3 (add protected override audit table)"""
        print("🛡️  Migrating database to enhanced audit schema...")
        
        conn.execute("""
            CREATE TABLE IF NOT EXISTS protected_override_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id TEXT NOT NULL,
                protection_type TEXT NOT NULL,
                protection_reason TEXT NOT NULL,
                override_action TEXT NOT NULL,
                override_reason TEXT NOT NULL,
                confirmation_method TEXT NOT NULL,  -- TYPED_CONFIRMATION, FLAG_CONFIRMATION
                operation_id TEXT NOT NULL,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thread_id) REFERENCES threads (thread_id)
            )
        """)
        
        # Add indexes for audit queries
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_protected_override_timestamp 
            ON protected_override_audit (timestamp)
        """)
        
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_protected_override_thread_id 
            ON protected_override_audit (thread_id)
        """)
        
        self._set_schema_version(conn, 3, "Protected override audit table")
        print("✅ Enhanced audit schema migration completed")
    
    def upsert_thread(self, thread_data: Dict[str, Any]) -> None:
        """Insert or update a thread"""
        with self.get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO threads (
                    thread_id, history_id, last_message_id, latest_message_timestamp,
                    subject, participants, latest_sender, recipient_summary,
                    label_ids, unread_flag, starred_flag, attachment_flag,
                    attachment_metadata_summary, raw_thread_data, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (
                thread_data['thread_id'],
                thread_data.get('history_id'),
                thread_data.get('last_message_id'),
                thread_data.get('latest_message_timestamp'),
                thread_data.get('subject'),
                json.dumps(thread_data.get('participants', [])),
                thread_data.get('latest_sender'),
                thread_data.get('recipient_summary'),
                json.dumps(thread_data.get('label_ids', [])),
                thread_data.get('unread_flag', True),
                thread_data.get('starred_flag', False),
                thread_data.get('attachment_flag', False),
                json.dumps(thread_data.get('attachment_metadata_summary', {})),
                json.dumps(thread_data.get('raw_thread_data', {}))
            ))
    
    def get_thread(self, thread_id: str) -> Optional[Dict[str, Any]]:
        """Get a thread by ID"""
        with self.get_connection() as conn:
            cursor = conn.execute("SELECT * FROM threads WHERE thread_id = ?", (thread_id,))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None
    
    def get_threads_for_fetch(self, limit: int = 100, label_filter: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get threads for fetching with optional label filter"""
        with self.get_connection() as conn:
            if label_filter:
                cursor = conn.execute("""
                    SELECT * FROM threads 
                    WHERE label_ids LIKE ? 
                    ORDER BY latest_message_timestamp DESC 
                    LIMIT ?
                """, (f'%"{label_filter}"%', limit))
            else:
                cursor = conn.execute("""
                    SELECT * FROM threads 
                    ORDER BY latest_message_timestamp DESC 
                    LIMIT ?
                """, (limit,))
            return [dict(row) for row in cursor.fetchall()]
    
    def save_triage_result(self, triage_data: Dict[str, Any]) -> None:
        """Save triage result for a thread"""
        with self.get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO triage_results (
                    thread_id, classification, recommendation, confidence,
                    rationale, summary, protected_status, protected_reason,
                    policy_version, classifier_version, fetch_scope_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                triage_data['thread_id'],
                triage_data.get('classification'),
                triage_data.get('recommendation'),
                triage_data.get('confidence'),
                triage_data.get('rationale'),
                triage_data.get('summary'),
                triage_data.get('protected_status', 'none'),
                triage_data.get('protected_reason'),
                triage_data.get('policy_version', 1),
                triage_data.get('classifier_version'),
                triage_data.get('fetch_scope_id')
            ))
    
    def get_threads_needing_review(self) -> List[Dict[str, Any]]:
        """Get threads that need manual review"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                SELECT t.*, tr.classification, tr.recommendation, tr.confidence,
                       tr.protected_status, tr.protected_reason
                FROM threads t
                LEFT JOIN triage_results tr ON t.thread_id = tr.thread_id
                WHERE tr.protected_status != 'none' OR tr.confidence < 0.7
                ORDER BY t.latest_message_timestamp DESC
            """)
            return [dict(row) for row in cursor.fetchall()]
    
    def add_protected_class(self, class_type: str, class_value: str, 
                           protection_level: str = 'strict', 
                           description: str = '') -> None:
        """Add a protected class rule"""
        with self.get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO protected_classes 
                (class_type, class_value, protection_level, description, updated_at)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (class_type, class_value, protection_level, description))
    
    def get_protected_classes(self) -> List[Dict[str, Any]]:
        """Get all enabled protected classes"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM protected_classes 
                WHERE enabled = 1 
                ORDER BY class_type, class_value
            """)
            return [dict(row) for row in cursor.fetchall()]
    
    def is_protected(self, thread_data: Dict[str, Any]) -> Tuple[bool, str, str]:
        """Check if a thread matches any protected class rules"""
        protected_classes = self.get_protected_classes()
        
        for rule in protected_classes:
            class_type = rule['class_type']
            class_value = rule['class_value']
            
            if class_type == 'sender':
                if class_value.lower() in thread_data.get('latest_sender', '').lower():
                    return True, 'sender', rule['description'] or f"Protected sender: {class_value}"
            
            elif class_type == 'domain':
                sender_domain = thread_data.get('latest_sender', '').split('@')[-1].lower()
                if class_value.lower() in sender_domain:
                    return True, 'domain', rule['description'] or f"Protected domain: {class_value}"
            
            elif class_type == 'label':
                labels = thread_data.get('label_ids', [])
                if class_value in labels:
                    return True, 'label', rule['description'] or f"Protected label: {class_value}"
            
            elif class_type == 'keyword':
                subject = thread_data.get('subject', '').lower()
                if class_value.lower() in subject:
                    return True, 'keyword', rule['description'] or f"Protected keyword: {class_value}"
        
        return False, '', ''
    
    def save_oauth_token(self, account_email: str, token_data: Dict[str, Any], 
                        storage_method: str = 'encrypted_file') -> None:
        """Save OAuth token for an account"""
        with self.get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO oauth_tokens 
                (account_email, access_token, refresh_token, token_expires_at, 
                 scope, storage_method, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (
                account_email,
                token_data.get('access_token'),
                token_data.get('refresh_token'),
                token_data.get('expires_at'),
                token_data.get('scope'),
                storage_method
            ))
    
    def get_oauth_token(self, account_email: str) -> Optional[Dict[str, Any]]:
        """Get OAuth token for an account"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM oauth_tokens WHERE account_email = ?
            """, (account_email,))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None
    
    def update_fetch_state(self, fetch_scope_id: str, **kwargs) -> None:
        """Update fetch state"""
        with self.get_connection() as conn:
            set_clauses = []
            values = []
            
            for key, value in kwargs.items():
                set_clauses.append(f"{key} = ?")
                values.append(value)
            
            values.append(fetch_scope_id)
            
            conn.execute(f"""
                INSERT OR REPLACE INTO fetch_state 
                (fetch_scope_id, {', '.join(kwargs.keys())}, updated_at)
                VALUES (?, {', '.join(['?'] * len(kwargs))}, CURRENT_TIMESTAMP)
            """, [fetch_scope_id] + list(kwargs.values()))
    
    def add_action_to_queue(self, operation_id: str, thread_id: str, action_type: str, 
                           action_parameters: Dict[str, Any], preview_data: Dict[str, Any]) -> None:
        """Add an action to the execution queue"""
        with self.get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO action_queue 
                (operation_id, thread_id, action_type, action_parameters, preview_data, status)
                VALUES (?, ?, ?, ?, ?, 'pending')
            """, (
                operation_id,
                thread_id,
                action_type,
                json.dumps(action_parameters),
                json.dumps(preview_data)
            ))
    
    def get_pending_actions(self, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Get pending actions from the queue"""
        with self.get_connection() as conn:
            if limit:
                cursor = conn.execute("""
                    SELECT * FROM action_queue 
                    WHERE status = 'pending' 
                    ORDER BY created_at ASC 
                    LIMIT ?
                """, (limit,))
            else:
                cursor = conn.execute("""
                    SELECT * FROM action_queue 
                    WHERE status = 'pending' 
                    ORDER BY created_at ASC
                """)
            return [dict(row) for row in cursor.fetchall()]
    
    def get_action_by_operation_id(self, operation_id: str) -> Optional[Dict[str, Any]]:
        """Get an action by its operation ID"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM action_queue WHERE operation_id = ?
            """, (operation_id,))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None
    
    def update_action_status(self, operation_id: str, status: str, 
                            execution_result: Optional[Dict[str, Any]] = None,
                            error_message: Optional[str] = None) -> None:
        """Update the status of an action"""
        with self.get_connection() as conn:
            updates = ["status = ?"]
            values = [status]
            
            if execution_result:
                updates.append("execution_result = ?")
                values.append(json.dumps(execution_result))
                updates.append("completed_at = CURRENT_TIMESTAMP")
            
            if error_message:
                updates.append("error_message = ?")
                values.append(error_message)
            
            if status == 'executing':
                updates.append("executed_at = CURRENT_TIMESTAMP")
            
            values.append(operation_id)
            
            conn.execute(f"""
                UPDATE action_queue 
                SET {', '.join(updates)}
                WHERE operation_id = ?
            """, values)
    
    def record_action_history(self, action_data: Dict[str, Any]) -> None:
        """Record an action in the history table"""
        with self.get_connection() as conn:
            conn.execute("""
                INSERT INTO action_history 
                (operation_id, thread_id, action_type, action_parameters, status,
                 execution_result, policy_version, classifier_version, 
                 material_change_detected, rollback_available)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                action_data['operation_id'],
                action_data['thread_id'],
                action_data['action_type'],
                json.dumps(action_data.get('action_parameters', {})),
                action_data['status'],
                json.dumps(action_data.get('execution_result', {})),
                action_data.get('policy_version', 1),
                action_data.get('classifier_version', '1.0'),
                action_data.get('material_change_detected', False),
                action_data.get('rollback_available', False)
            ))
    
    def get_action_history(self, thread_id: Optional[str] = None, 
                          limit: int = 50) -> List[Dict[str, Any]]:
        """Get action history, optionally filtered by thread"""
        with self.get_connection() as conn:
            if thread_id:
                cursor = conn.execute("""
                    SELECT * FROM action_history 
                    WHERE thread_id = ?
                    ORDER BY created_at DESC 
                    LIMIT ?
                """, (thread_id, limit))
            else:
                cursor = conn.execute("""
                    SELECT * FROM action_history 
                    ORDER BY created_at DESC 
                    LIMIT ?
                """, (limit,))
            return [dict(row) for row in cursor.fetchall()]
    
    def get_rollbackable_actions(self, thread_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get actions that can be rolled back"""
        with self.get_connection() as conn:
            if thread_id:
                cursor = conn.execute("""
                    SELECT * FROM action_history 
                    WHERE thread_id = ? AND rollback_available = 1 AND status = 'completed'
                    ORDER BY created_at DESC
                """, (thread_id,))
            else:
                cursor = conn.execute("""
                    SELECT * FROM action_history 
                    WHERE rollback_available = 1 AND status = 'completed'
                    ORDER BY created_at DESC
                """)
            return [dict(row) for row in cursor.fetchall()]
    
    def record_feedback(self, feedback_data: Dict[str, Any]) -> None:
        """Record false-positive feedback"""
        with self.get_connection() as conn:
            conn.execute("""
                INSERT INTO feedback 
                (thread_id, latest_message_id, original_classification, original_recommendation,
                 original_confidence, protected_status, policy_version, classifier_version,
                 user_decision, correction_type, note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                feedback_data['thread_id'],
                feedback_data.get('latest_message_id'),
                feedback_data.get('original_classification'),
                feedback_data.get('original_recommendation'),
                feedback_data.get('original_confidence'),
                feedback_data.get('protected_status'),
                feedback_data.get('policy_version', 1),
                feedback_data.get('classifier_version', '1.0'),
                feedback_data['user_decision'],
                feedback_data.get('correction_type'),
                feedback_data.get('note')
            ))
    
    def get_feedback_stats(self) -> Dict[str, Any]:
        """Get feedback statistics"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                SELECT user_decision, COUNT(*) as count
                FROM feedback
                GROUP BY user_decision
            """)
            rows = cursor.fetchall()
            decision_breakdown = {row['user_decision']: row['count'] for row in rows}
            return {
                'total_feedback': sum(decision_breakdown.values()),
                'decision_breakdown': decision_breakdown
            }
    
    def create_automation_rule(self, rule_name: str, rule_type: str, rule_filter: Dict[str, Any], 
                              action_type: str, action_parameters: Dict[str, Any] = None,
                              confidence_threshold: float = 0.8, risk_level: str = 'low',
                              description: str = '') -> int:
        """Create a new automation rule"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO automation_rules 
                (rule_name, rule_type, rule_filter, action_type, action_parameters, 
                 confidence_threshold, risk_level, description)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (rule_name, rule_type, json.dumps(rule_filter), action_type,
                  json.dumps(action_parameters) if action_parameters else None,
                  confidence_threshold, risk_level, description))
            
            rule_id = cursor.lastrowid
            
            # Record version change in same connection
            self._record_rule_version_change(rule_id, rule_name, conn, rule_type, rule_filter, action_type, action_parameters, confidence_threshold, risk_level, description)
            return rule_id
    
    def _record_rule_version_change(self, rule_id: int, rule_name: str, conn, rule_type: str, rule_filter: Dict[str, Any], action_type: str, action_parameters: Dict[str, Any], confidence_threshold: float, risk_level: str, description: str) -> None:
        """Record rule version change in same connection"""
        conn.execute("""
            INSERT INTO rule_version_history 
            (rule_id, rule_name, version_from, version_to, change_type, 
             change_summary, old_config, new_config, changed_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (rule_id, rule_name, 0, 1, 'created',
                  'Rule created', None, json.dumps({
                      'rule_type': rule_type,
                      'rule_filter': rule_filter,
                      'action_type': action_type,
                      'action_parameters': action_parameters,
                      'confidence_threshold': confidence_threshold,
                      'risk_level': risk_level,
                      'description': description
                  }), 'system'))
    
    def get_automation_rules(self, enabled_only: bool = True) -> List[Dict[str, Any]]:
        """Get automation rules"""
        with self.get_connection() as conn:
            query = "SELECT * FROM automation_rules"
            if enabled_only:
                query += " WHERE enabled = 1"
            query += " ORDER BY created_at DESC"
            
            cursor = conn.execute(query)
            rules = []
            for row in cursor.fetchall():
                rule = dict(row)
                # Parse JSON fields
                if rule['rule_filter']:
                    rule['rule_filter'] = json.loads(rule['rule_filter'])
                if rule['action_parameters']:
                    rule['action_parameters'] = json.loads(rule['action_parameters'])
                rules.append(rule)
            
            return rules
    
    def update_automation_rule(self, rule_id: int, updates: Dict[str, Any]) -> None:
        """Update an automation rule"""
        current_rule = self.get_automation_rule_by_id(rule_id)
        if not current_rule:
            raise ValueError(f"Rule {rule_id} not found")
        
        old_version = current_rule['rule_version']
        new_version = old_version + 1
        
        # Build update query
        set_clauses = []
        params = []
        
        for key, value in updates.items():
            if key in ['rule_filter', 'action_parameters']:
                set_clauses.append(f"{key} = ?")
                params.append(json.dumps(value))
            else:
                set_clauses.append(f"{key} = ?")
                params.append(value)
        
        params.append(rule_id)
        
        with self.get_connection() as conn:
            # Increment version and update rule
            conn.execute(f"""
                UPDATE automation_rules 
                SET {', '.join(set_clauses)}, rule_version = rule_version + 1, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, params)
            
            # Get updated rule
            updated_rule = self.get_automation_rule_by_id(rule_id)
            
            # Record version change in same connection
            conn.execute("""
                INSERT INTO rule_version_history 
                (rule_id, rule_name, version_from, version_to, change_type, 
                 change_summary, old_config, new_config, changed_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (rule_id, current_rule['rule_name'], old_version, new_version,
                  'updated', 'Rule updated', json.dumps(current_rule),
                  json.dumps(updated_rule), 'system'))
    
    def disable_automation_rule(self, rule_id: int) -> None:
        """Disable an automation rule"""
        current_rule = self.get_automation_rule_by_id(rule_id)
        if not current_rule:
            raise ValueError(f"Rule {rule_id} not found")
        
        with self.get_connection() as conn:
            # Disable the rule
            conn.execute("""
                UPDATE automation_rules 
                SET enabled = 0, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (rule_id,))
            
            # Record version change in same connection
            conn.execute("""
                INSERT INTO rule_version_history 
                (rule_id, rule_name, version_from, version_to, change_type, 
                 change_summary, old_config, new_config, changed_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (rule_id, current_rule['rule_name'], current_rule['rule_version'], 
                  current_rule['rule_version'], 'disabled', 'Rule disabled',
                  json.dumps(current_rule), json.dumps(current_rule), 'system'))
    
    def get_automation_rule_by_id(self, rule_id: int) -> Dict[str, Any]:
        """Get automation rule by ID"""
        with self.get_connection() as conn:
            cursor = conn.execute("SELECT * FROM automation_rules WHERE id = ?", (rule_id,))
            row = cursor.fetchone()
            if not row:
                return None
            
            rule = dict(row)
            # Parse JSON fields
            if rule['rule_filter']:
                rule['rule_filter'] = json.loads(rule['rule_filter'])
            if rule['action_parameters']:
                rule['action_parameters'] = json.loads(rule['action_parameters'])
            return rule
    
        
    def record_automation_execution(self, execution_data: Dict[str, Any]) -> None:
        """Record automation execution in log"""
        with self.get_connection() as conn:
            conn.execute("""
                INSERT INTO automation_log 
                (execution_id, thread_id, rule_id, rule_name, rule_version,
                 action_type, action_parameters, execution_status, execution_result,
                 confidence, risk_score, material_change_detected, protected_override,
                 exception_reason, execution_time_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (execution_data['execution_id'], execution_data['thread_id'],
                  execution_data['rule_id'], execution_data['rule_name'],
                  execution_data.get('rule_version'), execution_data['action_type'],
                  json.dumps(execution_data.get('action_parameters', {})),
                  execution_data['execution_status'],
                  json.dumps(execution_data.get('execution_result', {})),
                  execution_data.get('confidence'), execution_data.get('risk_score'),
                  execution_data.get('material_change_detected', False),
                  execution_data.get('protected_override', False),
                  execution_data.get('exception_reason'),
                  execution_data.get('execution_time_ms', 0)))
    
    def get_automation_log(self, execution_id: str = None, limit: int = 100) -> List[Dict[str, Any]]:
        """Get automation execution log"""
        with self.get_connection() as conn:
            if execution_id:
                cursor = conn.execute("""
                    SELECT * FROM automation_log 
                    WHERE execution_id = ?
                    ORDER BY created_at DESC
                """, (execution_id,))
            else:
                cursor = conn.execute("""
                    SELECT * FROM automation_log 
                    ORDER BY created_at DESC 
                    LIMIT ?
                """, (limit,))
            
            logs = []
            for row in cursor.fetchall():
                log = dict(row)
                # Parse JSON fields
                if log['action_parameters']:
                    log['action_parameters'] = json.loads(log['action_parameters'])
                if log['execution_result']:
                    log['execution_result'] = json.loads(log['execution_result'])
                logs.append(log)
            
            return logs
    
    def create_daily_digest(self, digest_data: Dict[str, Any]) -> int:
        """Create daily digest record"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO daily_digests 
                (digest_date, execution_id, execution_start, execution_end,
                 total_threads_processed, actions_automated, threads_skipped,
                 exceptions_raised, rules_applied, execution_summary, digest_html_path)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (digest_data['digest_date'], digest_data['execution_id'],
                  digest_data['execution_start'], digest_data['execution_end'],
                  digest_data['total_threads_processed'], digest_data['actions_automated'],
                  digest_data['threads_skipped'], digest_data['exceptions_raised'],
                  digest_data['rules_applied'], json.dumps(digest_data['execution_summary']),
                  digest_data['digest_html_path']))
            
            return cursor.lastrowid
    
    def get_daily_digest(self, digest_date: str) -> Dict[str, Any]:
        """Get daily digest by date"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM daily_digests 
                WHERE digest_date = ?
            """, (digest_date,))
            
            row = cursor.fetchone()
            if not row:
                return None
            
            digest = dict(row)
            # Parse JSON fields
            if digest['execution_summary']:
                digest['execution_summary'] = json.loads(digest['execution_summary'])
            return digest
    
    def get_latest_daily_digest(self) -> Dict[str, Any]:
        """Get latest daily digest"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM daily_digests 
                ORDER BY digest_date DESC 
                LIMIT 1
            """)
            
            row = cursor.fetchone()
            if not row:
                return None
            
            digest = dict(row)
            # Parse JSON fields
            if digest['execution_summary']:
                digest['execution_summary'] = json.loads(digest['execution_summary'])
            return digest
    
    def record_automation_exception(self, exception_data: Dict[str, Any]) -> int:
        """Record automation exception"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO automation_exceptions 
                (execution_id, thread_id, exception_type, exception_details,
                 severity, resolution_status, resolution_note)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (exception_data['execution_id'], exception_data['thread_id'],
                  exception_data['exception_type'], json.dumps(exception_data['exception_details']),
                  exception_data.get('severity', 'medium'), 
                  exception_data.get('resolution_status', 'pending'),
                  exception_data.get('resolution_note')))
            
            return cursor.lastrowid
    
    def get_automation_exceptions(self, execution_id: str = None, 
                                  resolution_status: str = None, limit: int = 100) -> List[Dict[str, Any]]:
        """Get automation exceptions"""
        with self.get_connection() as conn:
            query = "SELECT * FROM automation_exceptions WHERE 1=1"
            params = []
            
            if execution_id:
                query += " AND execution_id = ?"
                params.append(execution_id)
            
            if resolution_status:
                query += " AND resolution_status = ?"
                params.append(resolution_status)
            
            query += " ORDER BY created_at DESC LIMIT ?"
            params.append(limit)
            
            cursor = conn.execute(query, params)
            exceptions = []
            for row in cursor.fetchall():
                exception = dict(row)
                # Parse JSON fields
                if exception['exception_details']:
                    exception['exception_details'] = json.loads(exception['exception_details'])
                exceptions.append(exception)
            
            return exceptions
    
    def create_automation_schedule(self, schedule_name: str, schedule_type: str,
                                  schedule_config: Dict[str, Any]) -> int:
        """Create automation schedule"""
        with self.get_connection() as conn:
            cursor = conn.execute("""
                INSERT INTO automation_schedule 
                (schedule_name, schedule_type, schedule_config)
                VALUES (?, ?, ?)
            """, (schedule_name, schedule_type, json.dumps(schedule_config)))
            
            return cursor.lastrowid
    
    def get_automation_schedules(self, enabled_only: bool = True) -> List[Dict[str, Any]]:
        """Get automation schedules"""
        with self.get_connection() as conn:
            query = "SELECT * FROM automation_schedule"
            if enabled_only:
                query += " WHERE enabled = 1"
            query += " ORDER BY created_at DESC"
            
            cursor = conn.execute(query)
            schedules = []
            for row in cursor.fetchall():
                schedule = dict(row)
                # Parse JSON fields
                if schedule['schedule_config']:
                    schedule['schedule_config'] = json.loads(schedule['schedule_config'])
                schedules.append(schedule)
            
            return schedules
    
    def update_schedule_execution(self, schedule_id: int, execution_success: bool,
                                execution_time: datetime = None, error_message: str = None) -> None:
        """Update schedule execution status"""
        with self.get_connection() as conn:
            if execution_success:
                conn.execute("""
                    UPDATE automation_schedule 
                    SET last_execution = ?, execution_count = execution_count + 1,
                        last_success = 1, last_error = NULL, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (execution_time or datetime.now(), schedule_id))
            else:
                conn.execute("""
                    UPDATE automation_schedule 
                    SET last_execution = ?, execution_count = execution_count + 1,
                        last_success = 0, last_error = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (execution_time or datetime.now(), error_message, schedule_id))
