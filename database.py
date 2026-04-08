"""
Gmail Database Schema and Migration Management

Implements migration-safe SQLite database design for Gmail data persistence.
Includes schema_version table and all required data models for P1-P3 phases.
"""

import sqlite3
import json
import time
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime
from contextlib import contextmanager


class GmailDatabase:
    """Migration-safe SQLite database for Gmail persistence"""
    
    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            # Use project directory instead of ~/.email_clarity
            project_dir = Path(__file__).parent
            db_path = project_dir / "gmail.db"
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.current_schema_version = 1
    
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
            # Create schema_version table first
            conn.execute("""
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY,
                    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    description TEXT
                )
            """)
            
            # Check current version
            current_version = self._get_current_schema_version(conn)
            
            if current_version == 0:
                # Fresh installation - create all tables
                self._create_schema_v1(conn)
                self._set_schema_version(conn, 1, "Initial Gmail schema")
            elif current_version < self.current_schema_version:
                # Handle migrations (future proof)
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
        
        # Core threads table - Gmail state and identity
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
        
        # Triage output - classification and recommendations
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
        
        # Review queue - manual review and approvals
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
        
        # Action execution queue - P2 functionality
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
        
        # Action history - audit trail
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
        
        # Protected classes configuration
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
        
        # False positive feedback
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
        
        # Fetch state management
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
        
        # OAuth tokens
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
        
        # Create indexes for performance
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
            "CREATE INDEX idx_protected_enabled ON protected_classes (enabled)",
            "CREATE INDEX idx_fetch_scope ON fetch_state (fetch_scope_id)"
        ]
        
        for index_sql in indexes:
            conn.execute(index_sql)
    
    def _migrate_schema(self, conn: sqlite3.Connection, from_version: int, to_version: int) -> None:
        """Handle schema migrations (placeholder for future versions)"""
        # Future migrations will be added here
        # For now, we only have version 1
        pass
    
    # Thread operations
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
    
    # Triage operations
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
    
    # Protected classes management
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
    
    # OAuth token management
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
    
    # Fetch state management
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
