import json
import uuid
import time
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional, Tuple
from pathlib import Path

from database import GmailDatabase
from policies import GmailPolicies, ProtectedClassType
from classifier import ThreadClassifier
from normalizer import ThreadNormalizer
from connector import GmailConnector
from auth import GmailOAuth


class AutomationRule:
    
    def __init__(self, rule_data: Dict[str, Any]):
        self.id = rule_data['id']
        self.rule_name = rule_data['rule_name']
        self.rule_version = rule_data['rule_version']
        self.enabled = rule_data['enabled']
        self.rule_type = rule_data['rule_type']
        self.rule_filter = rule_data['rule_filter']
        self.action_type = rule_data['action_type']
        self.action_parameters = rule_data['action_parameters'] or {}
        self.confidence_threshold = rule_data['confidence_threshold']
        self.risk_level = rule_data['risk_level']
        self.description = rule_data['description']
        self.usage_count = rule_data['usage_count']
        self.success_count = rule_data['success_count']
    
    def matches_thread(self, thread_data: Dict[str, Any], triage_data: Dict[str, Any]) -> Tuple[bool, str]:
        """Check if this rule matches the given thread"""
        if not self.enabled:
            return False, "Rule disabled"
        
        # Check confidence threshold
        confidence = triage_data.get('confidence', 0.0)
        if confidence < self.confidence_threshold:
            return False, f"Confidence {confidence:.2f} below threshold {self.confidence_threshold}"
        
        # Apply rule-specific filtering
        if self.rule_type == 'category':
            return self._matches_category_filter(triage_data)
        elif self.rule_type == 'sender':
            return self._matches_sender_filter(thread_data)
        elif self.rule_type == 'domain':
            return self._matches_domain_filter(thread_data)
        elif self.rule_type == 'keyword':
            return self._matches_keyword_filter(thread_data)
        elif self.rule_type == 'confidence':
            return self._matches_confidence_filter(triage_data)
        else:
            return False, f"Unknown rule type: {self.rule_type}"
    
    def _matches_category_filter(self, triage_data: Dict[str, Any]) -> Tuple[bool, str]:
        """Check category-based filter"""
        target_categories = self.rule_filter.get('categories', [])
        current_category = triage_data.get('classification')
        
        if not target_categories:
            return False, "No target categories specified"
        
        if current_category in target_categories:
            return True, f"Category {current_category} matches rule"
        
        return False, f"Category {current_category} not in target categories"
    
    def _matches_sender_filter(self, thread_data: Dict[str, Any]) -> Tuple[bool, str]:
        """Check sender-based filter"""
        target_senders = self.rule_filter.get('senders', [])
        current_sender = thread_data.get('latest_sender', '').lower()
        
        if not target_senders:
            return False, "No target senders specified"
        
        # Check for exact matches or domain patterns
        for target in target_senders:
            target_lower = target.lower()
            if target_lower in current_sender:
                return True, f"Sender {current_sender} matches {target}"
        
        return False, f"Sender {current_sender} not in target senders"
    
    def _matches_domain_filter(self, thread_data: Dict[str, Any]) -> Tuple[bool, str]:
        """Check domain-based filter"""
        target_domains = self.rule_filter.get('domains', [])
        current_sender = thread_data.get('latest_sender', '')
        
        if '@' not in current_sender:
            return False, f"Invalid sender format: {current_sender}"
        
        current_domain = current_sender.split('@')[-1].lower()
        
        if not target_domains:
            return False, "No target domains specified"
        
        for target in target_domains:
            target_lower = target.lower()
            if target_lower in current_domain:
                return True, f"Domain {current_domain} matches {target}"
        
        return False, f"Domain {current_domain} not in target domains"
    
    def _matches_keyword_filter(self, thread_data: Dict[str, Any]) -> Tuple[bool, str]:
        """Check keyword-based filter"""
        target_keywords = self.rule_filter.get('keywords', [])
        subject = thread_data.get('subject', '').lower()
        
        if not target_keywords:
            return False, "No target keywords specified"
        
        for keyword in target_keywords:
            keyword_lower = keyword.lower()
            if keyword_lower in subject:
                return True, f"Keyword '{keyword}' found in subject"
        
        return False, f"No target keywords found in subject"
    
    def _matches_confidence_filter(self, triage_data: Dict[str, Any]) -> Tuple[bool, str]:
        """Check confidence-based filter"""
        min_confidence = self.rule_filter.get('min_confidence', 0.8)
        max_confidence = self.rule_filter.get('max_confidence', 1.0)
        current_confidence = triage_data.get('confidence', 0.0)
        
        if min_confidence <= current_confidence <= max_confidence:
            return True, f"Confidence {current_confidence:.2f} in range [{min_confidence}, {max_confidence}]"
        
        return False, f"Confidence {current_confidence:.2f} not in range [{min_confidence}, {max_confidence}]"


class AutomationException:
    """Represents an automation exception with details and resolution status"""
    
    def __init__(self, exception_type: str, thread_id: str, details: Dict[str, Any],
                 severity: str = 'medium'):
        self.exception_type = exception_type
        self.thread_id = thread_id
        self.details = details
        self.severity = severity
        self.resolution_status = 'pending'
        self.resolution_note = None
        self.created_at = datetime.now()


class AutomationEngine:
    """Main automation engine for P3 policy-driven inbox cleanup"""
    
    # Low-risk categories that can be safely automated
    LOW_RISK_CATEGORIES = [
        'newsletter', 'notification', 'social', 'promotion', 'marketing'
    ]
    
    # High-risk categories that should never be automated
    HIGH_RISK_CATEGORIES = [
        'important', 'family', 'finance', 'legal', 'medical', 'receipt', 'invoice'
    ]
    
    # Safe actions for automation
    SAFE_ACTIONS = ['archive', 'mark_read', 'apply_label']
    
    # Restricted actions requiring special approval
    RESTRICTED_ACTIONS = ['trash', 'remove_label']
    
    def __init__(self, database: GmailDatabase):
        self.db = database
        self.policies = GmailPolicies(database)
        self.classifier = ThreadClassifier(database)
        self.normalizer = ThreadNormalizer()
        self.execution_id = str(uuid.uuid4())
        self.execution_start = datetime.now()
        
        # Statistics for this execution
        self.stats = {
            'total_threads_processed': 0,
            'actions_automated': 0,
            'threads_skipped': 0,
            'exceptions_raised': 0,
            'rules_applied': 0,
            'rule_usage': {},
            'exceptions_by_type': {},
            'execution_time_ms': 0
        }
        
        # Exceptions collected during execution
        self.exceptions: List[AutomationException] = []
    
    def execute_automation(self, dry_run: bool = False) -> Dict[str, Any]:
        """Execute automation with comprehensive guardrails"""
        try:
            start_time = time.time()
            
            # Load automation rules
            rules = self._load_automation_rules()
            if not rules:
                return self._create_result("No automation rules found", dry_run)
            
            # Get threads for processing
            threads = self._get_threads_for_automation()
            if not threads:
                return self._create_result("No threads found for automation", dry_run)
            
            # Process each thread
            for thread_data in threads:
                self._process_thread(thread_data, rules, dry_run)
            
            # Calculate execution time
            self.stats['execution_time_ms'] = int((time.time() - start_time) * 1000)
            
            # Create daily digest
            if not dry_run:
                digest_path = self._create_daily_digest()
                return self._create_result("Automation completed successfully", dry_run, digest_path)
            else:
                return self._create_result("Dry run completed", dry_run)
            
        except Exception as e:
            error_msg = f"Automation execution failed: {str(e)}"
            self._record_exception('system_error', '', {'error': str(e)}, 'critical')
            return self._create_result(error_msg, dry_run)
    
    def _load_automation_rules(self) -> List[AutomationRule]:
        """Load enabled automation rules"""
        rules_data = self.db.get_automation_rules(enabled_only=True)
        return [AutomationRule(rule_data) for rule_data in rules_data]
    
    def _get_threads_for_automation(self, limit: int = 1000) -> List[Dict[str, Any]]:
        """Get threads that are candidates for automation"""
        with self.db.get_connection() as conn:
            # Get recent threads (last 7 days) that are unread
            seven_days_ago = (datetime.now() - timedelta(days=7)).isoformat()
            
            cursor = conn.execute("""
                SELECT t.*, tr.classification, tr.confidence, tr.protected_status
                FROM threads t
                LEFT JOIN triage_results tr ON t.thread_id = tr.thread_id
                WHERE t.unread_flag = 1 
                AND t.latest_message_timestamp >= ?
                ORDER BY t.latest_message_timestamp DESC
                LIMIT ?
            """, (seven_days_ago, limit))
            
            threads = []
            for row in cursor.fetchall():
                thread = dict(row)
                # Parse JSON fields
                if thread['label_ids']:
                    thread['label_ids'] = json.loads(thread['label_ids'])
                else:
                    thread['label_ids'] = []
                threads.append(thread)
            
            return threads
    
    def _process_thread(self, thread_data: Dict[str, Any], rules: List[AutomationRule], dry_run: bool) -> None:
        """Process a single thread through automation rules"""
        self.stats['total_threads_processed'] += 1
        
        thread_id = thread_data['thread_id']
        
        try:
            # Check protection status first
            is_protected, protection_type, protection_reason, protection_level = self.policies.check_protection(thread_data)
            
            if is_protected:
                self._record_exception('protected_class', thread_id, {
                    'protection_type': protection_type,
                    'protection_reason': protection_reason,
                    'protection_level': protection_level
                }, 'medium')
                self.stats['threads_skipped'] += 1
                return
            
            # Get triage data
            triage_data = self._get_thread_triage(thread_id)
            if not triage_data:
                self._record_exception('no_triage', thread_id, {}, 'low')
                self.stats['threads_skipped'] += 1
                return
            
            # Check if category is high-risk
            if triage_data['classification'] in self.HIGH_RISK_CATEGORIES:
                self._record_exception('high_risk_category', thread_id, {
                    'category': triage_data['classification']
                }, 'high')
                self.stats['threads_skipped'] += 1
                return
            
            # Find matching rule
            matching_rule = None
            match_reason = None
            
            for rule in rules:
                matches, reason = rule.matches_thread(thread_data, triage_data)
                if matches:
                    matching_rule = rule
                    match_reason = reason
                    break
            
            if not matching_rule:
                self.stats['threads_skipped'] += 1
                return
            
            # Validate action safety
            if not self._is_action_safe(matching_rule.action_type, triage_data['classification']):
                self._record_exception('unsafe_action', thread_id, {
                    'action': matching_rule.action_type,
                    'category': triage_data['classification']
                }, 'high')
                self.stats['threads_skipped'] += 1
                return
            
            # Check for material changes
            if self._detect_material_change(thread_data):
                self._record_exception('material_change', thread_id, {
                    'change_detected': True
                }, 'medium')
                self.stats['threads_skipped'] += 1
                return
            
            # Execute action
            if not dry_run:
                execution_result = self._execute_action(thread_data, matching_rule, triage_data)
                
                # Record execution
                self._record_automation_execution(thread_id, matching_rule, triage_data, execution_result)
                
                if execution_result['success']:
                    self.stats['actions_automated'] += 1
                    self.stats['rules_applied'] += 1
                    
                    # Update rule statistics
                    self._update_rule_stats(matching_rule.id, True)
                    
                    # Track rule usage
                    rule_name = matching_rule.rule_name
                    self.stats['rule_usage'][rule_name] = self.stats['rule_usage'].get(rule_name, 0) + 1
                else:
                    self.stats['exceptions_raised'] += 1
                    self._record_exception('execution_error', thread_id, {
                        'error': execution_result.get('error', 'Unknown error')
                    }, 'medium')
                    self._update_rule_stats(matching_rule.id, False)
            else:
                # Dry run - just record what would happen
                self.stats['actions_automated'] += 1
                self.stats['rules_applied'] += 1
                
        except Exception as e:
            self._record_exception('processing_error', thread_id, {'error': str(e)}, 'high')
            self.stats['exceptions_raised'] += 1
    
    def _get_thread_triage(self, thread_id: str) -> Optional[Dict[str, Any]]:
        """Get triage data for a thread"""
        with self.db.get_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM triage_results 
                WHERE thread_id = ? 
                ORDER BY created_at DESC 
                LIMIT 1
            """, (thread_id,))
            
            row = cursor.fetchone()
            return dict(row) if row else None
    
    def _is_action_safe(self, action_type: str, category: str) -> bool:
        """Check if an action is safe for the given category"""
        # Trash is only allowed for very low-risk categories
        if action_type == 'trash':
            return category in ['newsletter', 'notification']
        
        # Archive is safe for most low-risk categories
        if action_type == 'archive':
            return category in self.LOW_RISK_CATEGORIES
        
        # Mark read is always safe
        if action_type == 'mark_read':
            return True
        
        # Apply label is safe if not removing important labels
        if action_type == 'apply_label':
            return True
        
        # Remove label is restricted
        if action_type == 'remove_label':
            return False
        
        return False
    
    def _detect_material_change(self, thread_data: Dict[str, Any]) -> bool:
        """Detect if thread has materially changed since triage"""
        # Check if thread is very recent (within last hour)
        try:
            latest_timestamp = datetime.fromisoformat(thread_data['latest_message_timestamp'])
            if datetime.now() - latest_timestamp < timedelta(hours=1):
                return True
        except:
            pass
        
        return False
    
    def _execute_action(self, thread_data: Dict[str, Any], rule: AutomationRule, 
                       triage_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the automated action"""
        try:
            # Initialize Gmail connector
            from auth import GmailOAuth
            oauth = GmailOAuth(self.db)
            accounts = oauth.get_authenticated_accounts()
            if not accounts:
                return {'success': False, 'error': 'No authenticated accounts'}
            
            connector = GmailConnector(self.db, accounts[0]['account_email'])
            
            # Execute the action
            thread_id = thread_data['thread_id']
            action_type = rule.action_type
            action_parameters = rule.action_parameters
            
            if action_type == 'archive':
                result = connector.archive_thread(thread_id)
            elif action_type == 'trash':
                result = connector.trash_thread(thread_id)
            elif action_type == 'mark_read':
                result = connector.mark_thread_read(thread_id)
            elif action_type == 'apply_label':
                label = action_parameters.get('label', 'AUTOMATED')
                result = connector.apply_label(thread_id, label)
            elif action_type == 'remove_label':
                label = action_parameters.get('label')
                result = connector.remove_label(thread_id, label)
            else:
                return {'success': False, 'error': f'Unknown action type: {action_type}'}
            
            return result
            
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def _record_automation_execution(self, thread_id: str, rule: AutomationRule, 
                                    triage_data: Dict[str, Any], execution_result: Dict[str, Any]) -> None:
        """Record automation execution in database"""
        execution_data = {
            'execution_id': self.execution_id,
            'thread_id': thread_id,
            'rule_id': rule.id,
            'rule_name': rule.rule_name,
            'rule_version': rule.rule_version,
            'action_type': rule.action_type,
            'action_parameters': rule.action_parameters,
            'execution_status': 'success' if execution_result['success'] else 'error',
            'execution_result': execution_result,
            'confidence': triage_data.get('confidence'),
            'risk_score': self._calculate_risk_score(rule, triage_data),
            'material_change_detected': False,
            'protected_override': False,
            'exception_reason': execution_result.get('error') if not execution_result['success'] else None
        }
        
        self.db.record_automation_execution(execution_data)
    
    def _calculate_risk_score(self, rule: AutomationRule, triage_data: Dict[str, Any]) -> float:
        """Calculate risk score for the automation action"""
        base_score = 0.0
        
        # Rule risk level
        if rule.risk_level == 'high':
            base_score += 0.7
        elif rule.risk_level == 'medium':
            base_score += 0.4
        # low risk adds 0.0
        
        # Action type risk
        if rule.action_type == 'trash':
            base_score += 0.3
        elif rule.action_type == 'archive':
            base_score += 0.1
        
        # Confidence factor (inverse - lower confidence = higher risk)
        confidence = triage_data.get('confidence', 0.0)
        base_score += (1.0 - confidence) * 0.2
        
        return min(base_score, 1.0)
    
    def _update_rule_stats(self, rule_id: int, success: bool) -> None:
        """Update rule usage statistics"""
        with self.db.get_connection() as conn:
            if success:
                conn.execute("""
                    UPDATE automation_rules 
                    SET usage_count = usage_count + 1, 
                        success_count = success_count + 1,
                        last_used = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (rule_id,))
            else:
                conn.execute("""
                    UPDATE automation_rules 
                    SET usage_count = usage_count + 1,
                        last_used = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (rule_id,))
    
    def _record_exception(self, exception_type: str, thread_id: str, details: Dict[str, Any], 
                         severity: str = 'medium') -> None:
        """Record an automation exception"""
        exception = AutomationException(exception_type, thread_id, details, severity)
        self.exceptions.append(exception)
        
        # Record in database
        exception_data = {
            'execution_id': self.execution_id,
            'thread_id': thread_id,
            'exception_type': exception_type,
            'exception_details': details,
            'severity': severity
        }
        
        self.db.record_automation_exception(exception_data)
        
        # Update statistics
        self.stats['exceptions_by_type'][exception_type] = self.stats['exceptions_by_type'].get(exception_type, 0) + 1
    
    def _create_daily_digest(self) -> str:
        """Create daily digest HTML file"""
        digest_date = datetime.now().strftime('%Y-%m-%d')
        digest_path = Path(f"daily_digest_{digest_date}.html")
        
        # Generate HTML content
        html_content = self._generate_digest_html()
        
        # Write to file
        with open(digest_path, 'w', encoding='utf-8') as f:
            f.write(html_content)
        
        # Record digest in database
        digest_data = {
            'digest_date': digest_date,
            'execution_id': self.execution_id,
            'execution_start': self.execution_start,
            'execution_end': datetime.now(),
            'total_threads_processed': self.stats['total_threads_processed'],
            'actions_automated': self.stats['actions_automated'],
            'threads_skipped': self.stats['threads_skipped'],
            'exceptions_raised': self.stats['exceptions_raised'],
            'rules_applied': self.stats['rules_applied'],
            'execution_summary': self.stats,
            'digest_html_path': str(digest_path)
        }
        
        self.db.create_daily_digest(digest_data)
        
        return str(digest_path)
    
    def _generate_digest_html(self) -> str:
        """Generate HTML content for daily digest"""
        return f"""
<!DOCTYPE html>
<html>
<head>
    <title>Email Clarity Daily Digest - {datetime.now().strftime('%Y-%m-%d')}</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 20px; background-color: #f5f5f5; }}
        .container {{ max-width: 800px; margin: 0 auto; background-color: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
        .header {{ text-align: center; margin-bottom: 30px; }}
        .stats {{ display: flex; justify-content: space-around; margin: 20px 0; }}
        .stat-box {{ text-align: center; padding: 15px; background-color: #f8f9fa; border-radius: 6px; min-width: 100px; }}
        .stat-number {{ font-size: 24px; font-weight: bold; color: #007bff; }}
        .stat-label {{ font-size: 12px; color: #6c757d; }}
        .section {{ margin: 30px 0; }}
        .section h2 {{ color: #333; border-bottom: 2px solid #007bff; padding-bottom: 10px; }}
        .success {{ color: #28a745; }}
        .warning {{ color: #ffc107; }}
        .error {{ color: #dc3545; }}
        .exception {{ background-color: #f8d7da; border: 1px solid #f5c6cb; padding: 10px; margin: 5px 0; border-radius: 4px; }}
        .rule-usage {{ display: flex; justify-content: space-between; padding: 5px 0; border-bottom: 1px solid #eee; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📧 Email Clarity Daily Digest</h1>
            <p>{datetime.now().strftime('%B %d, %Y at %I:%M %p')}</p>
        </div>
        
        <div class="stats">
            <div class="stat-box">
                <div class="stat-number">{self.stats['total_threads_processed']}</div>
                <div class="stat-label">Threads Processed</div>
            </div>
            <div class="stat-box">
                <div class="stat-number success">{self.stats['actions_automated']}</div>
                <div class="stat-label">Actions Automated</div>
            </div>
            <div class="stat-box">
                <div class="stat-number warning">{self.stats['threads_skipped']}</div>
                <div class="stat-label">Threads Skipped</div>
            </div>
            <div class="stat-box">
                <div class="stat-number error">{self.stats['exceptions_raised']}</div>
                <div class="stat-label">Exceptions</div>
            </div>
        </div>
        
        <div class="section">
            <h2>📊 Execution Summary</h2>
            <p><strong>Execution ID:</strong> {self.execution_id}</p>
            <p><strong>Execution Time:</strong> {self.stats['execution_time_ms']}ms</p>
            <p><strong>Rules Applied:</strong> {self.stats['rules_applied']}</p>
        </div>
        
        {self._generate_rule_usage_section()}
        
        {self._generate_exceptions_section()}
        
        <div class="section">
            <h2>⚙️ Automation Configuration</h2>
            <p><strong>Low-Risk Categories:</strong> {', '.join(self.LOW_RISK_CATEGORIES)}</p>
            <p><strong>Safe Actions:</strong> {', '.join(self.SAFE_ACTIONS)}</p>
            <p><strong>Guardrails:</strong> Protected classes, material change detection, confidence thresholds</p>
        </div>
    </div>
</body>
</html>
        """
    
    def _generate_rule_usage_section(self) -> str:
        """Generate rule usage section for digest"""
        if not self.stats['rule_usage']:
            return ""
        
        rows = ""
        for rule_name, count in self.stats['rule_usage'].items():
            rows += f'<div class="rule-usage"><span>{rule_name}</span><span>{count} times</span></div>'
        
        return f"""
        <div class="section">
            <h2>📋 Rule Usage</h2>
            {rows}
        </div>
        """
    
    def _generate_exceptions_section(self) -> str:
        """Generate exceptions section for digest"""
        if not self.exceptions:
            return ""
        
        exception_html = ""
        for exception in self.exceptions[:10]:  # Show max 10 exceptions
            severity_class = exception.severity
            exception_html += f"""
            <div class="exception">
                <strong>{exception.exception_type.replace('_', ' ').title()}</strong> ({severity_class})
                <br>Thread: {exception.thread_id}
                <br>Details: {json.dumps(exception.details, indent=2)}
            </div>
            """
        
        if len(self.exceptions) > 10:
            exception_html += f"<p><em>... and {len(self.exceptions) - 10} more exceptions</em></p>"
        
        return f"""
        <div class="section">
            <h2>⚠️ Exceptions ({len(self.exceptions)})</h2>
            {exception_html}
        </div>
        """
    
    def _create_result(self, message: str, dry_run: bool, digest_path: str = None) -> Dict[str, Any]:
        """Create execution result"""
        result = {
            'success': True,
            'message': message,
            'dry_run': dry_run,
            'execution_id': self.execution_id,
            'stats': self.stats,
            'exceptions': len(self.exceptions)
        }
        
        if digest_path:
            result['digest_path'] = digest_path
        
        return result


# Default automation rules for narrow low-risk categories
DEFAULT_AUTOMATION_RULES = [
    {
        'rule_name': 'Newsletter Archive',
        'rule_type': 'category',
        'rule_filter': {'categories': ['newsletter']},
        'action_type': 'archive',
        'confidence_threshold': 0.7,
        'risk_level': 'low',
        'description': 'Archive newsletters with confidence >= 0.7'
    },
    {
        'rule_name': 'Notification Mark Read',
        'rule_type': 'category',
        'rule_filter': {'categories': ['notification']},
        'action_type': 'mark_read',
        'confidence_threshold': 0.8,
        'risk_level': 'low',
        'description': 'Mark notifications as read with confidence >= 0.8'
    },
    {
        'rule_name': 'Social Media Archive',
        'rule_type': 'category',
        'rule_filter': {'categories': ['social']},
        'action_type': 'archive',
        'confidence_threshold': 0.8,
        'risk_level': 'low',
        'description': 'Archive social media emails with confidence >= 0.8'
    },
    {
        'rule_name': 'Promotional Archive',
        'rule_type': 'category',
        'rule_filter': {'categories': ['promotion', 'marketing']},
        'action_type': 'archive',
        'confidence_threshold': 0.75,
        'risk_level': 'low',
        'description': 'Archive promotional emails with confidence >= 0.75'
    }
]


def seed_default_automation_rules(db: GmailDatabase) -> None:
    """Seed default automation rules"""
    existing_rules = db.get_automation_rules()
    if existing_rules:
        return  # Rules already exist
    
    for rule_config in DEFAULT_AUTOMATION_RULES:
        db.create_automation_rule(**rule_config)
    
    print(f"✅ Seeded {len(DEFAULT_AUTOMATION_RULES)} default automation rules")
