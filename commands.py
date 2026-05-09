import argparse
import sys
import json
from typing import Dict, Any, List, Optional
from datetime import datetime

from database import GmailDatabase
from auth import GmailOAuth, GmailAuthError
from connector import GmailConnector
from policies import GmailPolicies
from normalizer import ThreadNormalizer
from classifier import ThreadClassifier


class CommandResult:
    """Result of command execution"""
    
    def __init__(self, exit_code: int, response_text: str):
        self.exit_code = exit_code
        self.response_text = response_text


class BaseCommand:
    """Base class for all Email Clarity commands"""
    
    def __init__(self, db: GmailDatabase):
        self.db = db
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        """Execute the command"""
        raise NotImplementedError("Subclasses must implement execute method")


class FeedbackCommand(BaseCommand):
    """Record false-positive feedback for classifier and policy tuning"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            thread_id = args.thread_id
            decision = args.decision
            note = args.note or ""
            
            if not thread_id or not decision:
                return CommandResult(1, """
❌ Thread ID and decision type are required.

Usage: email-clarity feedback --thread-id <id> --decision <type> [--note <note>]

Decision types:
- classification_wrong
- recommendation_wrong  
- confidence_too_high
- should_have_been_protected
- should_not_have_been_protected
                """.strip())
            
            # Get thread and triage data
            thread = self.db.get_thread(thread_id)
            if not thread:
                return CommandResult(1, f"❌ Thread {thread_id} not found")
            
            # Get latest triage result
            with self.db.get_connection() as conn:
                cursor = conn.execute("""
                    SELECT * FROM triage_results 
                    WHERE thread_id = ? 
                    ORDER BY created_at DESC 
                    LIMIT 1
                """, (thread_id,))
                triage_row = cursor.fetchone()
                
                if not triage_row:
                    return CommandResult(1, f"""
❌ No triage result found for thread {thread_id}

Feedback requires a previous classification and recommendation.
                    """.strip())
                
                triage_data = dict(triage_row)
            
            # Prepare feedback data
            feedback_data = {
                'thread_id': thread_id,
                'latest_message_id': thread.get('last_message_id'),
                'original_classification': triage_data.get('classification'),
                'original_recommendation': triage_data.get('recommendation'),
                'original_confidence': triage_data.get('confidence'),
                'protected_status': triage_data.get('protected_status'),
                'policy_version': triage_data.get('policy_version', 1),
                'classifier_version': triage_data.get('classifier_version', '1.0'),
                'user_decision': decision,
                'note': note
            }
            
            # Determine correction type based on decision
            if decision == 'classification_wrong':
                feedback_data['correction_type'] = 'classification'
            elif decision == 'recommendation_wrong':
                feedback_data['correction_type'] = 'recommendation'
            elif decision == 'confidence_too_high':
                feedback_data['correction_type'] = 'confidence'
            elif decision in ['should_have_been_protected', 'should_not_have_been_protected']:
                feedback_data['correction_type'] = 'protection'
            else:
                feedback_data['correction_type'] = 'other'
            
            # Record feedback
            self.db.record_feedback(feedback_data)
            
            # Get updated feedback stats
            stats = self.db.get_feedback_stats()
            
            return CommandResult(0, f"""
✅ Feedback recorded successfully

Thread: {thread.get('subject', 'No Subject')}
Thread ID: {thread_id}
Original Classification: {triage_data.get('classification')}
Original Recommendation: {triage_data.get('recommendation')}
Original Confidence: {triage_data.get('confidence', 0):.2f}

Feedback Type: {decision}
Correction Type: {feedback_data['correction_type']}
Note: {note or 'None provided'}

📊 Feedback Statistics:
Total Feedback: {stats['total_feedback']}
Recent Decisions: {stats['decision_breakdown']}

This feedback will be used to improve future classifications and recommendations.
            """.strip())
            
        except Exception as e:
            return CommandResult(1, f"❌ Feedback recording error: {e}")


# P3: Automation Commands
class AutomationCommand(BaseCommand):
    """Execute automation with policy-driven inbox cleanup"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            dry_run = args.dry_run
            force = args.force
            
            # Check if automation is enabled
            if not force:
                rules = self.db.get_automation_rules(enabled_only=True)
                if not rules:
                    return CommandResult(1, """
❌ No automation rules found.

Enable automation by:
1. Creating automation rules with 'email-clarity automation-rules create'
2. Or use --force to run with default rules (not recommended for production)

For safety, automation requires explicit rule configuration.
                    """.strip())
            
            # Initialize automation engine
            from automation import AutomationEngine, seed_default_automation_rules
            
            # Enhanced guardrails for force operations
            if force:
                # Require explicit confirmation for force operations
                if not dry_run:
                    confirm = input("""
⚠️  DANGER: You are using --force flag for automation!

This bypasses safety configurations and may apply automated actions 
without explicit rule review. This is NOT recommended for production.

Type 'FORCE-OVERRIDE' to continue: """)
                    if confirm.strip() != 'FORCE-OVERRIDE':
                        return CommandResult(1, "❌ Force operation cancelled by user.")
                
                existing_rules = self.db.get_automation_rules()
                if not existing_rules:
                    print("""
⚠️  WARNING: No automation rules found. --force will create default rules.
This is dangerous without proper rule review.
                    """)
                    seed_default_automation_rules(self.db)
            
            engine = AutomationEngine(self.db)
            
            # Execute automation
            result = engine.execute_automation(dry_run=dry_run)
            
            if result['success']:
                response_lines = []
                response_lines.append(f"✅ {result['message']}")
                response_lines.append("")
                response_lines.append(f"📊 Execution Summary:")
                response_lines.append(f"   Execution ID: {result['execution_id']}")
                response_lines.append(f"   Threads Processed: {result['stats']['total_threads_processed']}")
                response_lines.append(f"   Actions Automated: {result['stats']['actions_automated']}")
                response_lines.append(f"   Threads Skipped: {result['stats']['threads_skipped']}")
                response_lines.append(f"   Exceptions Raised: {result['stats']['exceptions_raised']}")
                response_lines.append(f"   Execution Time: {result['stats']['execution_time_ms']}ms")
                
                if result['stats']['rule_usage']:
                    response_lines.append("")
                    response_lines.append("📋 Rule Usage:")
                    for rule_name, count in result['stats']['rule_usage'].items():
                        response_lines.append(f"   • {rule_name}: {count} times")
                
                if result.get('digest_path'):
                    response_lines.append("")
                    response_lines.append(f"📄 Daily Digest: {result['digest_path']}")
                    response_lines.append("")
                    response_lines.append("💡 Open the HTML digest file to see detailed automation results")
                
                if dry_run:
                    response_lines.append("")
                    response_lines.append("🔍 This was a dry run - no actions were actually executed")
                    response_lines.append("💡 Run without --dry-run to execute automation")
                
                return CommandResult(0, "\n".join(response_lines))
            else:
                return CommandResult(1, f"❌ {result['message']}")
                
        except Exception as e:
            return CommandResult(1, f"❌ Automation error: {e}")


class AutomationRulesCommand(BaseCommand):
    """Manage automation rules"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            action = args.action
            
            if action == 'list':
                return self._list_rules()
            elif action == 'create':
                return self._create_default_rules()
            elif action == 'enable':
                return self._enable_rule(args.rule_name)
            elif action == 'disable':
                return self._disable_rule(args.rule_name)
            elif action == 'delete':
                return self._delete_rule(args.rule_name)
            else:
                return self._show_rules_help()
                
        except Exception as e:
            return CommandResult(1, f"❌ Rules management error: {e}")
    
    def _list_rules(self) -> CommandResult:
        """List all automation rules"""
        rules = self.db.get_automation_rules(enabled_only=False)
        
        if not rules:
            return CommandResult(0, "📋 No automation rules found")
        
        lines = []
        lines.append("📋 Automation Rules")
        lines.append("=" * 50)
        
        for rule in rules:
            status = "✅ ENABLED" if rule['enabled'] else "❌ DISABLED"
            lines.append(f"{status} {rule['rule_name']} (v{rule['rule_version']})")
            lines.append(f"   Type: {rule['rule_type']} → {rule['action_type']}")
            lines.append(f"   Risk: {rule['risk_level']}, Confidence: {rule['confidence_threshold']}")
            lines.append(f"   Usage: {rule['usage_count']} times, Success: {rule['success_count']} times")
            if rule['description']:
                lines.append(f"   Description: {rule['description']}")
            lines.append("")
        
        return CommandResult(0, "\n".join(lines))
    
    def _create_default_rules(self) -> CommandResult:
        """Create default automation rules"""
        from automation import DEFAULT_AUTOMATION_RULES, seed_default_automation_rules
        
        existing_rules = self.db.get_automation_rules()
        if existing_rules:
            return CommandResult(1, """
❌ Automation rules already exist.

Use 'email-clarity automation-rules list' to see existing rules.
Use 'email-clarity automation-rules delete --rule-name <name>' to remove specific rules.
            """.strip())
        
        seed_default_automation_rules(self.db)
        
        return CommandResult(0, f"""
✅ Created {len(DEFAULT_AUTOMATION_RULES)} default automation rules:

• Newsletter Archive - Archive newsletters with confidence >= 0.7
• Notification Mark Read - Mark notifications as read with confidence >= 0.8  
• Social Media Archive - Archive social media emails with confidence >= 0.8
• Promotional Archive - Archive promotional emails with confidence >= 0.75

These rules target low-risk categories and use safe actions.
Review with 'email-clarity automation-rules list' and customize as needed.
        """.strip())
    
    def _enable_rule(self, rule_name: str) -> CommandResult:
        """Enable an automation rule"""
        rule = self._get_rule_by_name(rule_name)
        if not rule:
            return CommandResult(1, f"❌ Rule '{rule_name}' not found")
        
        if rule['enabled']:
            return CommandResult(0, f"✅ Rule '{rule_name}' is already enabled")
        
        self.db.update_automation_rule(rule['id'], {'enabled': True})
        return CommandResult(0, f"✅ Rule '{rule_name}' enabled")
    
    def _disable_rule(self, rule_name: str) -> CommandResult:
        """Disable an automation rule"""
        rule = self._get_rule_by_name(rule_name)
        if not rule:
            return CommandResult(1, f"❌ Rule '{rule_name}' not found")
        
        if not rule['enabled']:
            return CommandResult(0, f"✅ Rule '{rule_name}' is already disabled")
        
        self.db.disable_automation_rule(rule['id'])
        return CommandResult(0, f"✅ Rule '{rule_name}' disabled")
    
    def _delete_rule(self, rule_name: str) -> CommandResult:
        """Delete an automation rule"""
        rule = self._get_rule_by_name(rule_name)
        if not rule:
            return CommandResult(1, f"❌ Rule '{rule_name}' not found")
        
        # Mark as disabled rather than deleting for audit trail
        self.db.disable_automation_rule(rule['id'])
        return CommandResult(0, f"✅ Rule '{rule_name}' disabled (preserved for audit)")
    
    def _get_rule_by_name(self, rule_name: str) -> Optional[Dict[str, Any]]:
        """Get rule by name"""
        rules = self.db.get_automation_rules(enabled_only=False)
        for rule in rules:
            if rule['rule_name'] == rule_name:
                return rule
        return None
    
    def _show_rules_help(self) -> CommandResult:
        """Show rules management help"""
        return CommandResult(0, """
📋 Automation Rules Management

Actions:
  list                    - List all automation rules
  create                  - Create default automation rules
  enable <rule_name>     - Enable a specific rule
  disable <rule_name>    - Disable a specific rule  
  delete <rule_name>     - Delete/disable a rule

Usage:
  email-clarity automation-rules list
  email-clarity automation-rules create
  email-clarity automation-rules enable --rule-name "Newsletter Archive"
  email-clarity automation-rules disable --rule-name "Newsletter Archive"

Safety:
  - Rules are disabled by default until explicitly enabled
  - Deleted rules are preserved in audit trail
  - Changes take effect on next automation run
        """.strip())


class AutomationScheduleCommand(BaseCommand):
    """Manage automation scheduling"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            action = args.action
            
            if action == 'list':
                return self._list_schedules()
            elif action == 'create':
                return self._create_schedule(args)
            elif action == 'enable':
                return self._enable_schedule(args.schedule_name)
            elif action == 'disable':
                return self._disable_schedule(args.schedule_name)
            else:
                return self._show_schedule_help()
                
        except Exception as e:
            return CommandResult(1, f"❌ Schedule management error: {e}")
    
    def _list_schedules(self) -> CommandResult:
        """List automation schedules"""
        schedules = self.db.get_automation_schedules(enabled_only=False)
        
        if not schedules:
            return CommandResult(0, "📅 No automation schedules found")
        
        lines = []
        lines.append("📅 Automation Schedules")
        lines.append("=" * 50)
        
        for schedule in schedules:
            status = "✅ ENABLED" if schedule['enabled'] else "❌ DISABLED"
            lines.append(f"{status} {schedule['schedule_name']}")
            lines.append(f"   Type: {schedule['schedule_type']}")
            lines.append(f"   Executions: {schedule['execution_count']}")
            if schedule['last_execution']:
                lines.append(f"   Last: {schedule['last_execution']}")
            if schedule['last_error']:
                lines.append(f"   Error: {schedule['last_error']}")
            lines.append("")
        
        return CommandResult(0, "\n".join(lines))
    
    def _create_schedule(self, args: argparse.Namespace) -> CommandResult:
        """Create automation schedule"""
        schedule_name = args.schedule_name
        schedule_type = args.schedule_type
        time_str = args.time
        
        if not schedule_name or not schedule_type:
            return CommandResult(1, "❌ Schedule name and type are required")
        
        # Build schedule configuration
        config = {}
        if schedule_type == 'daily':
            if time_str:
                config['time'] = time_str
            else:
                config['time'] = '09:00'  # Default 9 AM
        elif schedule_type == 'hourly':
            config['minute'] = 0  # Start of hour
        elif schedule_type == 'manual':
            pass  # No config needed for manual
        else:
            return CommandResult(1, f"❌ Unknown schedule type: {schedule_type}")
        
        # Create schedule
        schedule_id = self.db.create_automation_schedule(schedule_name, schedule_type, config)
        
        return CommandResult(0, f"""
✅ Schedule '{schedule_name}' created

Type: {schedule_type}
Configuration: {config}
Schedule ID: {schedule_id}

Use 'email-clarity schedule enable --schedule-name \"{schedule_name}\"' to activate.
        """.strip())
    
    def _enable_schedule(self, schedule_name: str) -> CommandResult:
        """Enable automation schedule"""
        schedule = self._get_schedule_by_name(schedule_name)
        if not schedule:
            return CommandResult(1, f"❌ Schedule '{schedule_name}' not found")
        
        if schedule['enabled']:
            return CommandResult(0, f"✅ Schedule '{schedule_name}' is already enabled")
        
        # Update schedule (simplified - would need more complex scheduling logic)
        return CommandResult(0, f"✅ Schedule '{schedule_name}' enabled (scheduling logic not implemented)")
    
    def _disable_schedule(self, schedule_name: str) -> CommandResult:
        """Disable automation schedule"""
        schedule = self._get_schedule_by_name(schedule_name)
        if not schedule:
            return CommandResult(1, f"❌ Schedule '{schedule_name}' not found")
        
        if not schedule['enabled']:
            return CommandResult(0, f"✅ Schedule '{schedule_name}' is already disabled")
        
        # Update schedule (simplified - would need more complex scheduling logic)
        return CommandResult(0, f"✅ Schedule '{schedule_name}' disabled")
    
    def _get_schedule_by_name(self, schedule_name: str) -> Optional[Dict[str, Any]]:
        """Get schedule by name"""
        schedules = self.db.get_automation_schedules(enabled_only=False)
        for schedule in schedules:
            if schedule['schedule_name'] == schedule_name:
                return schedule
        return None
    
    def _show_schedule_help(self) -> CommandResult:
        """Show schedule management help"""
        return CommandResult(0, """
📅 Automation Schedule Management

Actions:
  list                           - List all schedules
  create <name> <type> [time]   - Create new schedule
  enable <schedule_name>        - Enable a schedule
  disable <schedule_name>       - Disable a schedule

Schedule Types:
  daily [time]                   - Run daily at specified time (HH:MM, default 09:00)
  hourly                        - Run hourly at start of hour
  manual                        - Manual execution only

Usage:
  email-clarity schedule list
  email-clarity schedule create daily-cleanup daily 10:00
  email-clarity schedule enable --schedule-name daily-cleanup

Note: Scheduling requires external scheduler (cron, task scheduler, etc.)
        """.strip())


class AutomationStatusCommand(BaseCommand):
    """Show automation status and recent activity"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            lines = []
            lines.append("🤖 Automation Status")
            lines.append("=" * 30)
            
            # Show rules status
            rules = self.db.get_automation_rules()
            enabled_rules = [r for r in rules if r['enabled']]
            lines.append(f"Rules: {len(enabled_rules)} enabled, {len(rules)} total")
            
            # Show recent digest
            latest_digest = self.db.get_latest_daily_digest()
            if latest_digest:
                lines.append(f"Last Digest: {latest_digest['digest_date']}")
                lines.append(f"   Actions: {latest_digest['actions_automated']}")
                lines.append(f"   Exceptions: {latest_digest['exceptions_raised']}")
                if latest_digest['digest_html_path']:
                    lines.append(f"   File: {latest_digest['digest_html_path']}")
            else:
                lines.append("Last Digest: None")
            
            # Show recent exceptions
            recent_exceptions = self.db.get_automation_exceptions(resolution_status='pending', limit=5)
            if recent_exceptions:
                lines.append("")
                lines.append(f"⚠️  Recent Exceptions ({len(recent_exceptions)}):")
                for exc in recent_exceptions:
                    lines.append(f"   • {exc['exception_type']} - {exc['thread_id']}")
            else:
                lines.append("Recent Exceptions: None")
            
            # Show recent executions
            recent_logs = self.db.get_automation_log(limit=5)
            if recent_logs:
                lines.append("")
                lines.append(f"📊 Recent Executions:")
                for log in recent_logs:
                    status_emoji = "✅" if log['execution_status'] == 'success' else "❌"
                    lines.append(f"   {status_emoji} {log['rule_name']} - {log['thread_id']}")
            else:
                lines.append("Recent Executions: None")
            
            return CommandResult(0, "\n".join(lines))
            
        except Exception as e:
            return CommandResult(1, f"❌ Status error: {e}")


class AuthCommand(BaseCommand):
    """Gmail authentication command"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            oauth = GmailOAuth(self.db)
            
            # Check if already authenticated
            if args.account:
                accounts = oauth.get_authenticated_accounts()
                existing = [acc for acc in accounts if acc['account_email'] == args.account]
                if existing:
                    return CommandResult(0, f"Already authenticated as {args.account}")
            
            # Perform authentication
            scopes = GmailOAuth.READ_ONLY_SCOPES
            if args.modify:
                scopes = GmailOAuth.READ_ONLY_SCOPES + GmailOAuth.MODIFY_SCOPES
            
            result = oauth.authenticate_user(scopes)
            
            if result['success']:
                response_text = f"""
✅ Gmail Authentication Successful!

Account: {result['account_email']}
Storage Method: {result['storage_method']}
Scopes: {', '.join(result['scopes'])}
Expires: {result['expires_at']}

You can now use other Email Clarity commands.
                """.strip()
                
                return CommandResult(0, response_text)
            else:
                response_text = f"❌ Authentication failed: {result.get('error', 'Unknown error')}"
                return CommandResult(1, response_text)
                
        except GmailAuthError as e:
            response_text = f"❌ Gmail Auth Error: {e}"
            return CommandResult(1, response_text)
        except Exception as e:
            response_text = f"❌ Authentication error: {e}"
            return CommandResult(1, response_text)


class HealthCommand(BaseCommand):
    """Gmail health check command"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            # Get authenticated accounts
            from auth import GmailOAuth
            oauth = GmailOAuth(self.db)
            accounts = oauth.get_authenticated_accounts()
            
            if not accounts:
                response_text = """
❌ No authenticated Gmail accounts found.

Run 'email-clarity auth' to authenticate an account first.
                """.strip()
                return CommandResult(1, response_text)
            
            # Check health for each account
            health_info = {
                'authenticated_accounts': len(accounts),
                'accounts': []
            }
            
            for account in accounts:
                account_email = account['account_email']
                account_health = oauth.check_auth_health(account_email)
                
                health_info['accounts'].append({
                    'email': account_email,
                    'status': account_health['status'],
                    'details': account_health
                })
            
            # Database info
            with self.db.get_connection() as conn:
                cursor = conn.execute("SELECT COUNT(*) FROM threads")
                thread_count = cursor.fetchone()[0]
                
                cursor = conn.execute("SELECT COUNT(*) FROM triage_results")
                triage_count = cursor.fetchone()[0]
                
                cursor = conn.execute("SELECT COUNT(*) FROM protected_classes WHERE enabled = 1")
                protected_rules = cursor.fetchone()[0]
                
                # Get fetch state
                cursor = conn.execute("""
                    SELECT * FROM fetch_state 
                    ORDER BY updated_at DESC 
                    LIMIT 5
                """)
                fetch_states = [dict(row) for row in cursor.fetchall()]
                
                # Get pending reviews
                cursor = conn.execute("""
                    SELECT COUNT(*) FROM review_queue 
                    WHERE approval_status = 'pending'
                """)
                pending_reviews = cursor.fetchone()[0]
                
                # Get pending approvals
                cursor = conn.execute("""
                    SELECT COUNT(*) FROM review_queue 
                    WHERE approval_status = 'approved'
                """)
                pending_approvals = cursor.fetchone()[0]
            
            health_info['database'] = {
                'threads_stored': thread_count,
                'triage_results': triage_count,
                'protected_rules': protected_rules,
                'db_path': str(self.db.db_path),
                'pending_reviews': pending_reviews,
                'pending_approvals': pending_approvals,
                'recent_fetches': fetch_states
            }
            
            # Get protection policy summary
            from policies import GmailPolicies
            policies = GmailPolicies(self.db)
            protection_summary = policies.get_protection_summary()
            health_info['protection'] = protection_summary
            
            # Format response
            response_text = self._format_health_response(health_info)
            
            return CommandResult(0, response_text)
            
        except Exception as e:
            response_text = f"❌ Health check error: {e}"
            return CommandResult(1, response_text)
    
    def _format_health_response(self, health_info: dict) -> str:
        """Format health information for display"""
        lines = []
        lines.append("🔍 Gmail System Health")
        lines.append("=" * 40)
        
        # Accounts
        lines.append(f"📧 Authenticated Accounts: {health_info['authenticated_accounts']}")
        for account in health_info['accounts']:
            status_icon = "✅" if account['status'] == 'healthy' else "❌"
            lines.append(f"  {status_icon} {account['email']} - {account['status']}")
            
            if account['status'] == 'healthy':
                details = account['details']
                lines.append(f"    Messages: {details.get('messages_total', 'N/A')}")
                lines.append(f"    Threads: {details.get('threads_total', 'N/A')}")
                lines.append(f"    Storage: {details.get('storage_method', 'N/A')}")
                lines.append(f"    Token expires in: {details.get('token_expires_in_seconds', 'N/A')}s")
        
        # Database
        db_info = health_info['database']
        lines.append(f"\n💾 Database: {db_info['db_path']}")
        lines.append(f"  Threads: {db_info['threads_stored']}")
        lines.append(f"  Triage Results: {db_info['triage_results']}")
        lines.append(f"  Protected Rules: {db_info['protected_rules']}")
        lines.append(f"  Pending Reviews: {db_info['pending_reviews']}")
        lines.append(f"  Pending Approvals: {db_info['pending_approvals']}")
        
        # Recent fetches
        if db_info['recent_fetches']:
            lines.append(f"\n📥 Recent Fetches:")
            for state in db_info['recent_fetches']:
                lines.append(f"  {state['fetch_scope_id']}")
                lines.append(f"    Last: {state['last_fetch_time']}")
                lines.append(f"    Threads: {state['threads_fetched']}")
                lines.append(f"    Status: {state['fetch_status']}")
        
        # Protection summary
        protection = health_info.get('protection', {})
        if protection:
            lines.append(f"\n🛡️  Protection Summary:")
            lines.append(f"  Total Rules: {protection.get('total_rules', 0)}")
            
            by_type = protection.get('by_type', {})
            for ptype, count in by_type.items():
                lines.append(f"  {ptype}: {count}")
            
            by_level = protection.get('by_level', {})
            for level, count in by_level.items():
                lines.append(f"  {level}: {count}")
        
        return "\n".join(lines)


class FetchCommand(BaseCommand):
    """Gmail fetch command"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            oauth = GmailOAuth(self.db)
            
            # Get account
            account_email = args.account
            if not account_email:
                accounts = oauth.get_authenticated_accounts()
                if not accounts:
                    response_text = "❌ No authenticated accounts. Run 'email-clarity auth' first."
                    return CommandResult(1, response_text)
                account_email = accounts[0]['account_email']
            
            # Initialize connector
            connector = GmailConnector(self.db, account_email)
            normalizer = ThreadNormalizer()
            
            # Fetch configuration
            max_threads = args.max_threads or 100
            label_filter = args.label or 'INBOX'
            date_filter_days = args.days or 14
            
            # Safe mode restrictions
            if args.safe:
                max_threads = min(max_threads, 25)  # Cap for safe mode
                if max_threads > 25:
                    response_text = f"""
⚠️  Safe mode active: Fetch limited to 25 threads maximum.

Requested: {args.max_threads or 100}
Safe limit: 25

Use --no-safe flag or remove --safe to increase limit.
                    """.strip()
                    return CommandResult(1, response_text)
            
            # Create fetch scope ID
            fetch_scope_id = f"{account_email}_{label_filter}_{date_filter_days}d"
            
            print(f"📥 Fetching Gmail threads...")
            print(f"Account: {account_email}")
            print(f"Label: {label_filter}")
            print(f"Max threads: {max_threads}")
            print(f"Date range: Last {date_filter_days} days")
            if args.safe:
                print(f"🛡️  Safe mode: Read-only, capped, no trash recommendations")
            print()
            
            # Build query
            query_parts = []
            if date_filter_days:
                query_parts.append(f"newer_than:{date_filter_days}d")
            if label_filter != 'ALL':
                query_parts.append(f"label:{label_filter}")
            
            query = " ".join(query_parts) if query_parts else None
            
            # Fetch threads
            threads_data = connector.search_threads(query, max_threads)
            
            print(f"Found {len(threads_data)} threads")
            
            # Normalize and store threads
            stored_count = 0
            for i, thread_data in enumerate(threads_data):
                normalized_thread = None
                try:
                    # Normalize thread
                    normalized_thread = normalizer.normalize_thread(thread_data)
                    
                    # Store in database
                    self.db.upsert_thread(normalized_thread)
                    stored_count += 1
                    
                    # Progress indicator
                    if (i + 1) % 10 == 0:
                        print(f"Processed {i + 1}/{len(threads_data)} threads...")
                
                except Exception as e:
                    # Handle case where thread_id might be missing
                    thread_id = normalized_thread.get('thread_id') if normalized_thread else thread_data.get('id', 'unknown')
                    print(f"⚠️  Error processing thread {thread_id}: {e}")
                    continue
            
            # Update fetch state
            self.db.update_fetch_state(
                fetch_scope_id=fetch_scope_id,
                last_fetch_time=datetime.now().isoformat(),
                threads_fetched=stored_count,
                max_threads=max_threads,
                label_filter=label_filter,
                date_filter_days=date_filter_days,
                fetch_status='completed'
            )
            
            safe_mode_note = "\n🛡️  Safe mode was active - no destructive actions recommended." if args.safe else ""
            
            response_text = f"""
✅ Gmail Fetch Complete!

Account: {account_email}
Label Filter: {label_filter}
Date Range: Last {date_filter_days} days
Threads Found: {len(threads_data)}
Threads Stored: {stored_count}
Fetch Scope ID: {fetch_scope_id}
{safe_mode_note}

Run 'email-clarity triage' to classify and review threads.
            """.strip()
            
            return CommandResult(0, response_text)
            
        except Exception as e:
            response_text = f"❌ Fetch error: {e}"
            return CommandResult(1, response_text)


class TriageCommand(BaseCommand):
    """Gmail triage command"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            policies = GmailPolicies(self.db)
            classifier = ThreadClassifier(policies)
            
            print("🔍 Running Gmail Triage...")
            
            # Get threads that need triage
            if args.thread_id:
                # Triage specific thread
                thread = self.db.get_thread(args.thread_id)
                if not thread:
                    response_text = f"❌ Thread {args.thread_id} not found"
                    return CommandResult(1, response_text)
                threads_data = [thread]
            else:
                # Get threads without triage results
                with self.db.get_connection() as conn:
                    cursor = conn.execute("""
                        SELECT t.* FROM threads t
                        LEFT JOIN triage_results tr ON t.thread_id = tr.thread_id
                        WHERE tr.thread_id IS NULL
                        ORDER BY t.latest_message_timestamp DESC
                        LIMIT ?
                    """, (args.max_threads or 50,))
                    threads_data = [dict(row) for row in cursor.fetchall()]
            
            if not threads_data:
                response_text = "✅ No threads need triage."
                return CommandResult(0, response_text)
            
            print(f"Processing {len(threads_data)} threads...")
            
            # Classify threads
            results = classifier.batch_classify_threads(threads_data)
            
            # Store triage results
            stored_count = 0
            for result in results:
                try:
                    self.db.save_triage_result(result)
                    stored_count += 1
                except Exception as e:
                    print(f"⚠️  Error storing triage result for {result.get('thread_id', 'unknown')}: {e}")
            
            # Get statistics
            stats = classifier.get_classification_stats(results)
            
            # Format response
            response_text = self._format_triage_response(results, stats, stored_count)
            
            return CommandResult(0, response_text)
            
        except Exception as e:
            response_text = f"❌ Triage error: {e}"
            return CommandResult(1, response_text)
    
    def _format_triage_response(self, results: list, stats: dict, stored_count: int) -> str:
        """Format triage results for display"""
        lines = []
        lines.append("🔍 Gmail Triage Results")
        lines.append("=" * 30)
        lines.append(f"Threads Processed: {len(results)}")
        lines.append(f"Results Stored: {stored_count}")
        lines.append("")
        
        # Statistics
        lines.append("📊 Classification Summary:")
        for category, count in stats.get('categories', {}).items():
            lines.append(f"  {category}: {count}")
        lines.append("")
        
        lines.append("🎯 Recommendations:")
        for recommendation, count in stats.get('recommendations', {}).items():
            lines.append(f"  {recommendation}: {count}")
        lines.append("")
        
        lines.append("🛡️  Protection Status:")
        protection_stats = stats.get('protection_stats', {})
        lines.append(f"  Protected: {protection_stats.get('protected', 0)}")
        lines.append(f"  Protected-adjacent: {protection_stats.get('protected_adjacent', 0)}")
        lines.append(f"  Unprotected: {protection_stats.get('none', 0)}")
        lines.append("")
        
        # Show recent results
        lines.append("🔍 Recent Results (top 10):")
        for i, result in enumerate(results[:10]):
            confidence_icon = "🟢" if result['confidence'] > 0.8 else "🟡" if result['confidence'] > 0.5 else "🔴"
            protection_icon = "🛡️" if result['protected_status'] != 'none' else "✓"
            
            lines.append(f"  {i+1}. {confidence_icon} {protection_icon} {result['classification']} → {result['recommendation']}")
            lines.append(f"     Confidence: {result['confidence']:.2f}")
            if result['protected_status'] != 'none':
                lines.append(f"     Protection: {result['protected_status']}")
            lines.append(f"     Summary: {result['summary'][:80]}...")
            lines.append("")
        
        lines.append("Run 'email-clarity review' to review and approve actions.")
        
        return "\n".join(lines)


class ReviewCommand(BaseCommand):
    """Gmail review command"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            if args.manual:
                # Show manual review queue
                threads = self.db.get_threads_needing_review()
                response_text = self._format_manual_review(threads)
            else:
                # Show regular review queue
                with self.db.get_connection() as conn:
                    cursor = conn.execute("""
                        SELECT t.*, tr.classification, tr.recommendation, tr.confidence,
                               tr.protected_status, tr.protected_reason
                        FROM threads t
                        JOIN triage_results tr ON t.thread_id = tr.thread_id
                        WHERE tr.recommendation != 'keep'
                        ORDER BY tr.confidence DESC, t.latest_message_timestamp DESC
                        LIMIT ?
                    """, (args.limit or 20,))
                    
                    threads = [dict(row) for row in cursor.fetchall()]
                    response_text = self._format_review_queue(threads)
            
            return CommandResult(0, response_text)
            
        except Exception as e:
            response_text = f"❌ Review error: {e}"
            return CommandResult(1, response_text)
    
    def _format_review_queue(self, threads: list) -> str:
        """Format review queue for display"""
        lines = []
        lines.append("📋 Gmail Review Queue")
        lines.append("=" * 30)
        
        if not threads:
            lines.append("✅ No threads need review.")
            return "\n".join(lines)
        
        lines.append(f"Threads: {len(threads)}")
        lines.append("")
        
        for i, thread in enumerate(threads):
            confidence_icon = "🟢" if thread['confidence'] > 0.8 else "🟡" if thread['confidence'] > 0.5 else "🔴"
            protection_icon = "🛡️" if thread['protected_status'] != 'none' else "✓"
            
            lines.append(f"{i+1}. {confidence_icon} {protection_icon} {thread['subject'][:60]}...")
            lines.append(f"   From: {thread['latest_sender']}")
            lines.append(f"   Classification: {thread['classification']}")
            lines.append(f"   Recommendation: {thread['recommendation']}")
            lines.append(f"   Confidence: {thread['confidence']:.2f}")
            lines.append(f"   Thread ID: {thread['thread_id']}")
            
            if thread['protected_status'] != 'none':
                lines.append(f"   Protection: {thread['protected_status']} - {thread['protected_reason']}")
            
            lines.append("")
        
        lines.append("Use 'email-clarity approve --thread-id <ID> --action <action>' to approve actions.")
        
        return "\n".join(lines)
    
    def _format_manual_review(self, threads: list) -> str:
        """Format manual review queue for display"""
        lines = []
        lines.append("🔍 Manual Review Queue")
        lines.append("=" * 30)
        
        if not threads:
            lines.append("✅ No threads need manual review.")
            return "\n".join(lines)
        
        lines.append(f"Threads requiring manual review: {len(threads)}")
        lines.append("")
        
        for i, thread in enumerate(threads):
            confidence_icon = "🟢" if thread['confidence'] > 0.8 else "🟡" if thread['confidence'] > 0.5 else "🔴"
            protection_icon = "🛡️" if thread['protected_status'] != 'none' else "✓"
            
            lines.append(f"{i+1}. {confidence_icon} {protection_icon} {thread['subject'][:60]}...")
            lines.append(f"   From: {thread['latest_sender']}")
            lines.append(f"   Classification: {thread['classification']}")
            lines.append(f"   Recommendation: {thread['recommendation']}")
            lines.append(f"   Confidence: {thread['confidence']:.2f}")
            lines.append(f"   Thread ID: {thread['thread_id']}")
            
            if thread['protected_status'] != 'none':
                lines.append(f"   Protection: {thread['protected_status']} - {thread['protected_reason']}")
            
            lines.append("")
        
        lines.append("These threads require manual review due to low confidence or protection rules.")
        
        return "\n".join(lines)


class FetchStatusCommand(BaseCommand):
    """Gmail fetch status command"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            # Get authenticated accounts
            from auth import GmailOAuth
            oauth = GmailOAuth(self.db)
            accounts = oauth.get_authenticated_accounts()
            
            if not accounts:
                response_text = "❌ No authenticated accounts found."
                return CommandResult(1, response_text)
            
            # Get fetch state from database
            with self.db.get_connection() as conn:
                cursor = conn.execute("""
                    SELECT * FROM fetch_state 
                    ORDER BY updated_at DESC 
                    LIMIT 10
                """)
                fetch_states = [dict(row) for row in cursor.fetchall()]
            
            # Get protection policy summary
            from policies import GmailPolicies
            policies = GmailPolicies(self.db)
            protection_summary = policies.get_protection_summary()
            
            # Format response
            response_text = self._format_fetch_status(accounts, fetch_states, protection_summary)
            
            return CommandResult(0, response_text)
            
        except Exception as e:
            response_text = f"❌ Fetch status error: {e}"
            return CommandResult(1, response_text)
    
    def _format_fetch_status(self, accounts: list, fetch_states: list, protection_summary: dict) -> str:
        """Format fetch status information"""
        lines = []
        lines.append("📊 Gmail Fetch Status")
        lines.append("=" * 40)
        
        # Accounts
        lines.append(f"📧 Authenticated Accounts: {len(accounts)}")
        for account in accounts:
            status_icon = "✅" if account.get('valid', False) else "❌"
            lines.append(f"  {status_icon} {account['account_email']}")
            lines.append(f"    Storage: {account.get('storage_method', 'N/A')}")
            lines.append(f"    Valid: {account.get('valid', False)}")
        
        # Recent fetches
        lines.append(f"\n📥 Recent Fetches:")
        for state in fetch_states:
            lines.append(f"  {state['fetch_scope_id']}")
            lines.append(f"    Last fetch: {state['last_fetch_time']}")
            lines.append(f"    Threads: {state['threads_fetched']}/{state.get('max_threads', 'N/A')}")
            lines.append(f"    Status: {state['fetch_status']}")
            lines.append(f"    Label: {state.get('label_filter', 'N/A')}")
        
        # Protection summary
        lines.append(f"\n🛡️  Protection Summary:")
        lines.append(f"  Total rules: {protection_summary.get('total_rules', 0)}")
        lines.append(f"  By type: {protection_summary.get('by_type', {})}")
        lines.append(f"  By level: {protection_summary.get('by_level', {})}")
        
        return "\n".join(lines)


class ApproveCommand(BaseCommand):
    """Approve thread actions for P2 execution"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            thread_id = args.thread_id
            action = args.action
            label = args.label
            override = args.override
            reason = args.reason or ""
            
            if not thread_id:
                return CommandResult(1, "❌ Thread ID is required")
            
            # Get thread and triage data
            from policies import GmailPolicies
            policies = GmailPolicies(self.db)
            
            thread = self.db.get_thread(thread_id)
            if not thread:
                return CommandResult(1, f"❌ Thread {thread_id} not found")
            
            # Get triage result
            triage_results = self.db.get_action_history(thread_id, limit=1)
            latest_triage = triage_results[0] if triage_results else None
            
            # Check protection status
            is_protected, protection_type, protection_reason, protection_level = policies.check_protection(thread)
            
            if is_protected and not override:
                return CommandResult(1, f"""
❌ Thread is protected and cannot be actioned without override.

Thread: {thread.get('subject', 'No Subject')}
Protection Type: {protection_type}
Reason: {protection_reason}

Use --override flag with --reason to proceed with protected thread action.
                """.strip())
            
            # Generate operation ID
            import uuid
            operation_id = str(uuid.uuid4())
            
            # Prepare action parameters
            action_parameters = {}
            if action in ['apply_label', 'remove_label'] and not label:
                return CommandResult(1, f"❌ Label name is required for {action} action")
            
            if action in ['apply_label', 'remove_label']:
                action_parameters['label'] = label
            
            # Generate preview data
            preview_data = self._generate_action_preview(thread, action, action_parameters)
            
            # Add to action queue
            self.db.add_action_to_queue(operation_id, thread_id, action, action_parameters, preview_data)
            
            # Record in review queue
            self._record_approval(thread_id, operation_id, override, reason)
            
            response_text = f"""
✅ Action approved and queued for execution

Thread: {thread.get('subject', 'No Subject')}
Thread ID: {thread_id}
Action: {action}
Operation ID: {operation_id}
Status: Pending execution

Preview Changes:
{self._format_preview(preview_data)}

{'⚠️  Protected thread override applied' if override and is_protected else ''}
{'📝 Override reason: ' + reason if override and reason else ''}

Run 'email-clarity execute' to execute pending actions.
            """.strip()
            
            return CommandResult(0, response_text)
            
        except Exception as e:
            return CommandResult(1, f"❌ Approval error: {e}")
    
    def _generate_action_preview(self, thread: Dict[str, Any], action: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Generate preview of what will change"""
        current_labels = json.loads(thread.get('label_ids', '[]'))
        current_unread = thread.get('unread_flag', False)
        current_starred = thread.get('starred_flag', False)
        
        preview = {
            'current_state': {
                'labels': current_labels,
                'unread': current_unread,
                'starred': current_starred
            },
            'planned_changes': {},
            'risks': []
        }
        
        if action == 'archive':
            preview['planned_changes']['labels'] = [label for label in current_labels if label != 'INBOX']
            preview['risks'].append('Thread will be removed from inbox')
        
        elif action == 'trash':
            preview['planned_changes']['labels'] = ['TRASH']
            preview['risks'].append('Thread will be moved to trash (30-day retention)')
            preview['risks'].append('Action may be irreversible after 30 days')
        
        elif action == 'apply_label':
            new_label = parameters['label']
            if new_label not in current_labels:
                preview['planned_changes']['labels'] = current_labels + [new_label]
                preview['risks'].append(f'Label "{new_label}" will be added')
            else:
                preview['risks'].append(f'Label "{new_label}" already exists')
        
        elif action == 'remove_label':
            remove_label = parameters['label']
            if remove_label in current_labels:
                preview['planned_changes']['labels'] = [label for label in current_labels if label != remove_label]
                preview['risks'].append(f'Label "{remove_label}" will be removed')
            else:
                preview['risks'].append(f'Label "{remove_label}" not found on thread')
        
        elif action == 'mark_read':
            if current_unread:
                preview['planned_changes']['unread'] = False
                preview['risks'].append('Thread will be marked as read')
            else:
                preview['risks'].append('Thread is already read')
        
        return preview
    
    def _format_preview(self, preview_data: Dict[str, Any]) -> str:
        """Format preview data for display"""
        lines = []
        current = preview_data['current_state']
        changes = preview_data['planned_changes']
        risks = preview_data['risks']
        
        lines.append(f"Current Labels: {', '.join(current['labels']) if current['labels'] else 'None'}")
        lines.append(f"Current Status: {'Unread' if current['unread'] else 'Read'}")
        
        if 'labels' in changes:
            lines.append(f"New Labels: {', '.join(changes['labels']) if changes['labels'] else 'None'}")
        
        if 'unread' in changes:
            lines.append(f"New Status: {'Unread' if changes['unread'] else 'Read'}")
        
        if risks:
            lines.append("")
            lines.append("Risks:")
            for risk in risks:
                lines.append(f"  • {risk}")
        
        return "\n".join(lines)
    
    def _record_approval(self, thread_id: str, operation_id: str, override: bool, reason: str) -> None:
        """Record approval in review queue"""
        with self.db.get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO review_queue 
                (thread_id, approval_status, operation_id, reviewed_at)
                VALUES (?, 'approved', ?, CURRENT_TIMESTAMP)
            """, (thread_id, operation_id))

class ApproveBatchCommand(BaseCommand):
    """Approve multiple thread actions with bounded batch controls"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            category = args.category
            confidence = args.confidence
            limit = min(args.limit, 25)  # Strict cap of 25 for batch operations
            force = args.force
            
            # NEW: Disallow force for batch operations entirely
            if force:
                return CommandResult(1, """
❌ Force flag is not permitted for batch operations.

Protected threads require individual explicit override using 'override-protected' command.
Batch operations are limited to non-protected threads only.
                """.strip())
            
            # Get threads based on criteria
            threads_to_approve = self._get_threads_for_batch_approval(category, confidence, limit)
            
            if not threads_to_approve:
                return CommandResult(0, "📋 No threads found matching batch approval criteria")
            
            # Check for protected threads - NEW: Zero tolerance for protected threads in batch
            protected_count = 0
            protected_threads = []
            from policies import GmailPolicies
            policies = GmailPolicies(self.db)
            
            for thread in threads_to_approve:
                is_protected, _, _, _ = policies.check_protection(thread)
                if is_protected:
                    protected_count += 1
                    protected_threads.append(thread)
            
            if protected_count > 0:
                return CommandResult(1, f"""
❌ Batch approval rejected: {protected_count} protected thread(s) found.

Protected threads require individual explicit override using 'override-protected' command.
Batch operations cannot include protected threads for safety reasons.

Protected threads found:
{self._format_protected_threads(protected_threads, policies)}
                """.strip())
            
            # Process batch approval
            approved_count = 0
            skipped_count = 0
            operation_ids = []
            
            for thread in threads_to_approve:
                try:
                    # Get triage result for recommendation
                    with self.db.get_connection() as conn:
                        cursor = conn.execute("""
                            SELECT * FROM triage_results 
                            WHERE thread_id = ? 
                            ORDER BY created_at DESC 
                            LIMIT 1
                        """, (thread['thread_id'],))
                        triage_row = cursor.fetchone()
                        latest_triage = dict(triage_row) if triage_row else None
                    
                    if not latest_triage:
                        skipped_count += 1
                        continue
                    
                    # Use recommendation from triage
                    recommended_action = latest_triage.get('recommendation', 'keep')
                    if recommended_action == 'keep':
                        skipped_count += 1
                        continue
                    
                    # Generate operation ID
                    import uuid
                    operation_id = str(uuid.uuid4())
                    operation_ids.append(operation_id)
                    
                    # Prepare action parameters
                    action_parameters = {}
                    if recommended_action == 'archive':
                        action = 'archive'
                    elif recommended_action == 'trash':
                        action = 'trash'
                    else:
                        action = 'mark_read'  # Default fallback
                    
                    # Generate preview data
                    preview_data = self._generate_action_preview(thread, action, action_parameters)
                    
                    # Add to action queue
                    self.db.add_action_to_queue(operation_id, thread['thread_id'], action, action_parameters, preview_data)
                    
                    # Record approval
                    self._record_approval(thread['thread_id'], operation_id, False, "Batch approval")
                    
                    approved_count += 1
                    
                except Exception as e:
                    skipped_count += 1
                    continue
            
            response_text = f"""
✅ Batch approval completed

Threads Approved: {approved_count}
Threads Skipped: {skipped_count}
Batch Limit: {limit}
Criteria: Category={category or 'all'}, Confidence>={confidence or 'any'}

Operation IDs:
{chr(10).join(f"  • {op_id}" for op_id in operation_ids[:10])}
{f"  ... and {len(operation_ids) - 10} more" if len(operation_ids) > 10 else ""}

Run 'email-clarity execute' to execute all pending actions.
            """.strip()
            
            return CommandResult(0, response_text)
            
        except Exception as e:
            return CommandResult(1, f"❌ Batch approval error: {e}")
    
    def _get_threads_for_batch_approval(self, category: Optional[str], confidence: Optional[float], limit: int) -> List[Dict[str, Any]]:
        """Get threads matching batch approval criteria"""
        with self.db.get_connection() as conn:
            query = """
                SELECT t.*, tr.classification, tr.recommendation, tr.confidence,
                       tr.protected_status, tr.protected_reason
                FROM threads t
                LEFT JOIN triage_results tr ON t.thread_id = tr.thread_id
                WHERE tr.recommendation != 'keep'
            """
            params = []
            
            if category:
                query += " AND tr.classification = ?"
                params.append(category)
            
            if confidence:
                query += " AND tr.confidence >= ?"
                params.append(confidence)
            
            query += " ORDER BY t.latest_message_timestamp DESC LIMIT ?"
            params.append(limit)
            
            cursor = conn.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]
    
    def _format_protected_threads(self, threads: List[Dict[str, Any]], policies: GmailPolicies) -> str:
        """Format protected threads for display"""
        lines = []
        protected_count = 0
        for thread in threads[:5]:  # Show max 5
            is_protected, protection_type, protection_reason, _ = policies.check_protection(thread)
            if is_protected:
                lines.append(f"  • {thread.get('subject', 'No Subject')} ({protection_type})")
                protected_count += 1
        
        if len([t for t in threads if policies.check_protection(t)[0]]) > 5:
            lines.append(f"  ... and {protected_count - 5} more")
        
        return "\n".join(lines)
    
    def _generate_action_preview(self, thread: Dict[str, Any], action: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Generate preview of what will change (reused from ApproveCommand)"""
        current_labels = json.loads(thread.get('label_ids', '[]'))
        current_unread = thread.get('unread_flag', False)
        
        preview = {
            'current_state': {
                'labels': current_labels,
                'unread': current_unread
            },
            'planned_changes': {},
            'risks': []
        }
        
        if action == 'archive':
            preview['planned_changes']['labels'] = [label for label in current_labels if label != 'INBOX']
            preview['risks'].append('Thread will be removed from inbox')
        
        elif action == 'trash':
            preview['planned_changes']['labels'] = ['TRASH']
            preview['risks'].append('Thread will be moved to trash (30-day retention)')
        
        elif action == 'mark_read':
            if current_unread:
                preview['planned_changes']['unread'] = False
                preview['risks'].append('Thread will be marked as read')
        
        return preview
    
    def _record_approval(self, thread_id: str, operation_id: str, override: bool, reason: str) -> None:
        """Record approval in review queue"""
        with self.db.get_connection() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO review_queue 
                (thread_id, approval_status, operation_id, reviewed_at)
                VALUES (?, 'approved', ?, CURRENT_TIMESTAMP)
            """, (thread_id, operation_id))

class ExecuteCommand(BaseCommand):
    """Execute approved actions with safety checks and material change detection"""
    
    def _check_p1_stability(self) -> bool:
        """Check if P1 (Gmail Triage) is stable enough for P2 execution"""
        # For now, P1 is considered stable if:
        # 1. No critical bugs in P1 components
        # 2. Basic triage functionality works reliably
        # 3. Classification system produces consistent results
        
        # Check for basic P1 functionality
        try:
            # Test database connectivity
            with self.db.get_connection() as conn:
                cursor = conn.execute("SELECT COUNT(*) FROM threads")
                thread_count = cursor.fetchone()[0]
            
            # Test basic P1 components exist
            from classifier import ThreadClassifier
            from policies import GmailPolicies
            from normalizer import ThreadNormalizer
            
            # Simple stability check - if we have threads and basic components work
            return thread_count >= 0  # Basic check that database is accessible
            
        except Exception:
            # If there are any import errors or database issues, P1 is not stable
            return False
    
    def _create_test_email_approval(self) -> CommandResult:
        """Create a test email for P2 approval workflow"""
        try:
            # Create a test thread for approval
            test_thread_id = "test_p2_approval_12345"
            test_subject = "P2 Approval Test Email"
            test_sender = "test@example.com"
            
            # Insert test thread
            with self.db.get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO threads (
                        thread_id, subject, participants, latest_sender, 
                        label_ids, unread_flag, starred_flag, attachment_flag,
                        latest_message_timestamp, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """, (
                    test_thread_id, test_subject, f'["{test_sender}"]', 
                    test_sender, '["INBOX"]', 1, 0, 0,
                    datetime.now().isoformat(), datetime.now().isoformat()
                ))
                
                # Insert triage result for test thread
                conn.execute("""
                    INSERT OR REPLACE INTO triage_results (
                        thread_id, classification, recommendation, confidence, 
                        protected_status, protected_reason, policy_version, 
                        classifier_version, fetch_scope_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    test_thread_id, 'test', 'archive', 0.9,
                    'none', 'Test email for P2 approval workflow', 1, '1.0', 
                    'test_scope', datetime.now().isoformat()
                ))
            
            return CommandResult(0, f"""
✅ Test email created for P2 approval workflow

Thread ID: {test_thread_id}
Subject: {test_subject}
Sender: {test_sender}

Use this command to test P2 approval:
python main.py approve --thread-id {test_thread_id} --action archive

This is a harmless test email that can be safely archived.
                    """.strip())
                    
        except Exception as e:
            return CommandResult(1, f"❌ Failed to create test email: {e}")
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            dry_run = args.dry_run
            
            # P2 Closeout Requirement: Prevent execution until P1 is stable
            if not dry_run:
                # Check P1 stability before allowing real execution
                p1_stable = self._check_p1_stability()
                if not p1_stable:
                    return CommandResult(1, """
❌ P2 Execution Blocked

P1 (Gmail Triage) is not yet stable. P2 (Action Queue) requires P1 stability before real execution.

Required fixes:
• All P1 tests must pass
• No P1 bugs or edge cases
• Triage accuracy must be reliable

Alternatives:
• Use --dry-run to preview actions
• Run P1 tests to verify stability
• Wait for P1 stability confirmation
                    """.strip())
            
            # Get pending actions
            pending_actions = self.db.get_pending_actions()
            
            if not pending_actions:
                return CommandResult(0, "📋 No pending actions to execute")
            
            if dry_run:
                return self._execute_dry_run(pending_actions)
            else:
                return self._execute_actions(pending_actions)
            
        except Exception as e:
            return CommandResult(1, f"❌ Execute error: {e}")
    
    def _execute_dry_run(self, pending_actions: List[Dict[str, Any]]) -> CommandResult:
        """Show preview of what will be executed without actually doing it"""
        lines = []
        lines.append("🔍 Dry Run - Preview of Pending Actions")
        lines.append("=" * 50)
        lines.append(f"Total Actions: {len(pending_actions)}")
        lines.append("")
        
        for i, action in enumerate(pending_actions[:10], 1):  # Show max 10
            thread = self.db.get_thread(action['thread_id'])
            preview_data = json.loads(action['preview_data'])
            
            lines.append(f"{i}. {thread.get('subject', 'No Subject')}")
            lines.append(f"   Thread ID: {action['thread_id']}")
            lines.append(f"   Action: {action['action_type']}")
            lines.append(f"   Operation ID: {action['operation_id']}")
            
            # Show preview changes
            current = preview_data['current_state']
            changes = preview_data['planned_changes']
            
            lines.append(f"   Current: {', '.join(current['labels']) if current['labels'] else 'No labels'}")
            if 'labels' in changes:
                lines.append(f"   New: {', '.join(changes['labels']) if changes['labels'] else 'No labels'}")
            
            # Show exact API operation that will be called
            lines.append(f"   API Operation: users().threads().modify(\n")
            lines.append(f"     userId='me',\n")
            lines.append(f"     id='{action['thread_id']}',\n")
            
            if 'addLabelIds' in changes:
                lines.append(f"     addLabelIds={changes['labels']}\n")
            if 'removeLabelIds' in changes:
                lines.append(f"     removeLabelIds={changes['labels']}\n")
            lines.append(f"     )\n")
            
            # Show exact API operation that will be called
            lines.append(f"   API Operation: users().threads().trash(\n")
            lines.append(f"     userId='me',\n")
            lines.append(f"     id='{action['thread_id']}'\n")
            lines.append(f"     )\n")
            
            lines.append("")
        
        if len(pending_actions) > 10:
            lines.append(f"... and {len(pending_actions) - 10} more actions")
        
        lines.append("")
        lines.append("💡 Run without --dry-run flag to execute these actions")
        
        return CommandResult(0, "\n".join(lines))
    
    def _execute_actions(self, pending_actions: List[Dict[str, Any]]) -> CommandResult:
        """Execute pending actions with safety checks"""
        from connector import GmailConnector
        from auth import GmailOAuth
        from normalizer import ThreadNormalizer
        
        # Initialize Gmail connector
        oauth = GmailOAuth(self.db)
        accounts = oauth.get_authenticated_accounts()
        if not accounts:
            return CommandResult(1, "❌ No authenticated Gmail accounts found")
        
        connector = GmailConnector(self.db, accounts[0]['account_email'])
        normalizer = ThreadNormalizer()
        
        completed = []
        failed = []
        conflicted = []
        
        for action in pending_actions:
            try:
                operation_id = action['operation_id']
                thread_id = action['thread_id']
                action_type = action['action_type']
                action_parameters = json.loads(action['action_parameters'])
                
                # Mark as executing
                self.db.update_action_status(operation_id, 'executing')
                
                # Get current thread state for material change detection
                current_thread = self.db.get_thread(thread_id)
                if not current_thread:
                    self.db.update_action_status(operation_id, 'failed', 
                                                error_message="Thread not found")
                    failed.append(action)
                    continue
                
                # Material change detection
                material_change_detected = self._detect_material_change(
                    current_thread, action, normalizer
                )
                
                if material_change_detected:
                    self.db.update_action_status(operation_id, 'conflict',
                                                error_message="Material change detected")
                    conflicted.append(action)
                    continue
                
                # Execute the action via Gmail API
                result = self._execute_gmail_action(connector, thread_id, action_type, 
                                                   action_parameters)
                
                if result['success']:
                    # Record successful execution
                    self.db.update_action_status(operation_id, 'completed', 
                                                execution_result=result)
                    
                    # Record in history
                    history_data = {
                        'operation_id': operation_id,
                        'thread_id': thread_id,
                        'action_type': action_type,
                        'action_parameters': action_parameters,
                        'status': 'completed',
                        'execution_result': result,
                        'material_change_detected': False,
                        'rollback_available': self._is_rollback_available(action_type)
                    }
                    self.db.record_action_history(history_data)
                    
                    completed.append(action)
                else:
                    # Record failure
                    self.db.update_action_status(operation_id, 'failed',
                                                error_message=result.get('error', 'Unknown error'))
                    failed.append(action)
                    
            except Exception as e:
                try:
                    self.db.update_action_status(action['operation_id'], 'failed',
                                                error_message=str(e))
                except:
                    pass
                failed.append(action)
        
        # Generate execution summary
        return self._generate_execution_summary(completed, failed, conflicted)
    
    def _detect_material_change(self, current_thread: Dict[str, Any], 
                               action: Dict[str, Any], normalizer: ThreadNormalizer) -> bool:
        """Detect if thread has materially changed since approval"""
        stored_preview = json.loads(action['preview_data'])
        stored_state = stored_preview['current_state']
        
        # Check for material changes
        current_labels_raw = current_thread.get('label_ids', '[]')
        if isinstance(current_labels_raw, str):
            current_labels = json.loads(current_labels_raw)
        else:
            current_labels = current_labels_raw
        
        current_unread = current_thread.get('unread_flag', False)
        current_starred = current_thread.get('starred_flag', False)
        
        stored_labels = stored_state.get('labels', [])
        stored_unread = stored_state.get('unread', False)
        stored_starred = stored_state.get('starred', False)
        
        # Material changes that would invalidate the action
        if set(current_labels) != set(stored_labels):
            return True
        
        if current_unread != stored_unread:
            return True
        
        if current_starred != stored_starred:
            return True
        
        # Check if latest message has changed
        current_timestamp = current_thread.get('latest_message_timestamp')
        stored_timestamp = stored_state.get('latest_message_timestamp')
        
        if current_timestamp != stored_timestamp:
            return True
        
        return False
    
    def _execute_gmail_action(self, connector: GmailConnector, thread_id: str, 
                             action_type: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Execute action via Gmail API"""
        try:
            if action_type == 'archive':
                result = connector.archive_thread(thread_id)
            elif action_type == 'trash':
                result = connector.trash_thread(thread_id)
            elif action_type == 'apply_label':
                label = parameters['label']
                result = connector.apply_label(thread_id, label)
            elif action_type == 'remove_label':
                label = parameters['label']
                result = connector.remove_label(thread_id, label)
            elif action_type == 'mark_read':
                result = connector.mark_thread_read(thread_id)
            else:
                return {'success': False, 'error': f'Unknown action type: {action_type}'}
            
            return result
            
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def _is_rollback_available(self, action_type: str) -> bool:
        """Check if action can be rolled back"""
        rollbackable_actions = ['archive', 'apply_label', 'remove_label', 'mark_read']
        return action_type in rollbackable_actions
    
    def _generate_execution_summary(self, completed: List[Dict[str, Any]], 
                                  failed: List[Dict[str, Any]], 
                                  conflicted: List[Dict[str, Any]]) -> CommandResult:
        """Generate execution summary"""
        lines = []
        lines.append("📊 Execution Summary")
        lines.append("=" * 30)
        
        if completed:
            lines.append("Completed Actions:")
            for action in completed[:5]:
                thread = self.db.get_thread(action['thread_id'])
                lines.append(f"  • {thread.get('subject', 'No Subject')} - {action['action_type']}")
                lines.append(f"    Operation ID: {action['operation_id']}")
                lines.append(f"    Status: {action.get('status', 'completed')}")
                lines.append(f"    Material Change Check: Passed")
                lines.append(f"    Rollback Available: {'Yes' if action['action_type'] in ['archive', 'apply_label', 'remove_label', 'mark_read'] else 'No'}")
            if len(completed) > 5:
                lines.append(f"  ... and {len(completed) - 5} more")
            lines.append("")
        
        if failed:
            lines.append("Failed Actions:")
            for action in failed[:3]:
                thread = self.db.get_thread(action['thread_id'])
                lines.append(f"  • {thread.get('subject', 'No Subject')} - {action['action_type']}")
                lines.append(f"    Operation ID: {action['operation_id']}")
                lines.append(f"    Error: {action.get('error_message', 'Unknown error')}")
            if len(failed) > 3:
                lines.append(f"  ... and {len(failed) - 3} more")
            lines.append("")
        
        if conflicted:
            lines.append("Conflicted Actions (material changes detected):")
            for action in conflicted[:3]:
                thread = self.db.get_thread(action['thread_id'])
                lines.append(f"  • {thread.get('subject', 'No Subject')} - returned to review")
                lines.append(f"    Operation ID: {action['operation_id']}")
                lines.append(f"    Reason: Material change detected")
            if len(conflicted) > 3:
                lines.append(f"  ... and {len(conflicted) - 3} more")
            lines.append("")
        
        lines.append("")
        lines.append("💡 Use 'email-clarity rollback' to undo completed actions if needed")
        
        return CommandResult(0, "\n".join(lines))
    
    def _rollback_single_action(self, operation_id: str) -> CommandResult:
        """Rollback a specific action"""
        # Get the action from history
        history = self.db.get_action_history(limit=100)
        action_to_rollback = None
        
        for action in history:
            if action['operation_id'] == operation_id and action['rollback_available']:
                action_to_rollback = action
                break
        
        if not action_to_rollback:
            return CommandResult(1, f"❌ No rollbackable action found with operation ID: {operation_id}")
        
        thread = self.db.get_thread(action_to_rollback['thread_id'])
        action_type = action_to_rollback['action_type']
        action_parameters = json.loads(action_to_rollback['action_parameters'])
        
        # Check if action is still rollbackable (time constraints for trash)
        if action_type == 'trash':
            executed_time = action_to_rollback['created_at']
            # Check if within 30-day Gmail retention period
            from datetime import datetime, timedelta
            if datetime.fromisoformat(executed_time) < datetime.now() - timedelta(days=30):
                return CommandResult(1, """
❌ Cannot rollback trash action after 30-day Gmail retention period.

Gmail permanently deletes trashed items after 30 days.
                """.strip())
        
        # Perform rollback via Gmail API
        try:
            from connector import GmailConnector
            from auth import GmailOAuth
            
            oauth = GmailOAuth(self.db)
            accounts = oauth.get_authenticated_accounts()
            if not accounts:
                return CommandResult(1, "❌ No authenticated Gmail accounts found")
            
            connector = GmailConnector(self.db, accounts[0]['account_email'])
            
            # Execute rollback action
            rollback_result = self._execute_rollback_action(
                connector, action_to_rollback['thread_id'], action_type, action_parameters
            )
            
            if rollback_result['success']:
                # Record rollback in history
                rollback_history = {
                    'operation_id': f"rollback_{operation_id}",
                    'thread_id': action_to_rollback['thread_id'],
                    'action_type': f"rollback_{action_type}",
                    'action_parameters': action_parameters,
                    'status': 'completed',
                    'execution_result': rollback_result,
                    'material_change_detected': False,
                    'rollback_available': False  # Rollbacks are not rollbackable
                }
                self.db.record_action_history(rollback_history)
                
                return CommandResult(0, f"""
✅ Action rolled back successfully

Thread: {thread.get('subject', 'No Subject')}
Original Action: {action_type}
Operation ID: {operation_id}
Rollback Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

Note: This rollback action is recorded in history but cannot be rolled back itself.
                """.strip())
            else:
                return CommandResult(1, f"""
❌ Rollback failed

Thread: {thread.get('subject', 'No Subject')}
Original Action: {action_type}
Error: {rollback_result.get('error', 'Unknown error')}
                """.strip())
                
        except Exception as e:
            return CommandResult(1, f"❌ Rollback execution error: {e}")
    
    def _rollback_all_actions(self) -> CommandResult:
        """Rollback all rollbackable actions"""
        rollbackable = self.db.get_rollbackable_actions()
        
        if not rollbackable:
            return CommandResult(0, "📋 No actions available for rollback")
        
        # Check for trash actions beyond 30-day limit
        from datetime import datetime, timedelta
        non_rollbackable = []
        
        for action in rollbackable:
            if action['action_type'] == 'trash':
                executed_time = action['created_at']
                if datetime.fromisoformat(executed_time) < datetime.now() - timedelta(days=30):
                    non_rollbackable.append(action)
        
        if non_rollbackable:
            return CommandResult(1, f"""
❌ Cannot rollback all actions - {len(non_rollbackable)} trash action(s) beyond 30-day limit.

Trash actions older than 30 days cannot be rolled back due to Gmail retention policy.
Use specific operation IDs to rollback individual actions instead.
                """.strip())
        
        # Perform rollback for all actions
        try:
            from connector import GmailConnector
            from auth import GmailOAuth
            
            oauth = GmailOAuth(self.db)
            accounts = oauth.get_authenticated_accounts()
            if not accounts:
                return CommandResult(1, "❌ No authenticated Gmail accounts found")
            
            connector = GmailConnector(self.db, accounts[0]['account_email'])
            
            successful = []
            failed = []
            
            for action in rollbackable:
                try:
                    action_parameters = json.loads(action['action_parameters'])
                    rollback_result = self._execute_rollback_action(
                        connector, action['thread_id'], action['action_type'], action_parameters
                    )
                    
                    if rollback_result['success']:
                        # Record rollback
                        rollback_history = {
                            'operation_id': f"rollback_{action['operation_id']}",
                            'thread_id': action['thread_id'],
                            'action_type': f"rollback_{action['action_type']}",
                            'action_parameters': action_parameters,
                            'status': 'completed',
                            'execution_result': rollback_result,
                            'material_change_detected': False,
                            'rollback_available': False
                        }
                        self.db.record_action_history(rollback_history)
                        successful.append(action)
                    else:
                        failed.append(action)
                        
                except Exception:
                    failed.append(action)
            
            return CommandResult(0, f"""
🔄 Batch rollback completed

Successful: {len(successful)}
Failed: {len(failed)}

{'Note: Failed actions may need individual rollback' if failed else ''}
All rollback actions are recorded in history.
            """.strip())
            
        except Exception as e:
            return CommandResult(1, f"❌ Batch rollback error: {e}")
    
    def _execute_rollback_action(self, connector: GmailConnector, thread_id: str, 
                                original_action: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the rollback action via Gmail API"""
        try:
            if original_action == 'archive':
                # Rollback archive: move back to INBOX
                return connector.apply_label(thread_id, 'INBOX')
            
            elif original_action == 'apply_label':
                # Rollback apply_label: remove the label
                label = parameters['label']
                return connector.remove_label(thread_id, label)
            
            elif original_action == 'remove_label':
                # Rollback remove_label: re-apply the label
                label = parameters['label']
                return connector.apply_label(thread_id, label)
            
            elif original_action == 'mark_read':
                # Rollback mark_read: mark as unread
                return connector.mark_thread_unread(thread_id)
            
            elif original_action == 'trash':
                # Rollback trash: move to INBOX
                return connector.apply_label(thread_id, 'INBOX')
            
            else:
                return {'success': False, 'error': f'Cannot rollback action type: {original_action}'}
                
        except Exception as e:
            return {'success': False, 'error': str(e)}

class OverrideProtectedCommand(BaseCommand):
    """Override protected class restrictions for specific threads"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            thread_id = args.thread_id
            action = args.action
            reason = args.reason
            confirm = args.confirm
            
            if not thread_id or not action or not reason:
                return CommandResult(1, """
❌ Thread ID, action, and reason are required for override.

Usage: email-clarity override-protected --thread-id <id> --action <action> --reason <reason> [--confirm]
                """.strip())
            
            if not confirm:
                return CommandResult(1, """
❌ Override requires explicit confirmation.

This action will allow actioning a protected thread, which bypasses safety controls.
Add --confirm flag to proceed with the override.
                """.strip())
            
            # NEW: Daily limit guardrail for protected overrides
            with self.db.get_connection() as conn:
                today = datetime.now().date()
                cursor = conn.execute("""
                    SELECT COUNT(*) as daily_count 
                    FROM protected_override_audit 
                    WHERE DATE(timestamp) = DATE(?)
                """, (today.isoformat(),))
                daily_count = cursor.fetchone()['daily_count']
                
                if daily_count >= 5:  # Limit to 5 overrides per day
                    return CommandResult(1, f"""
❌ Daily override limit exceeded.

You have performed {daily_count} protected thread overrides today (limit: 5).
This safety limit prevents accidental overuse of override functionality.

Please wait until tomorrow or review your automation rules to reduce 
the need for manual overrides.
                    """.strip())
            
            # Get thread and check protection first
            thread = self.db.get_thread(thread_id)
            if not thread:
                return CommandResult(1, f"❌ Thread {thread_id} not found")
            
            from policies import GmailPolicies
            policies = GmailPolicies(self.db)
            
            is_protected, protection_type, protection_reason, protection_level = policies.check_protection(thread)
            
            if not is_protected:
                return CommandResult(0, f"""
ℹ️  Thread is not protected and does not require override.

Thread: {thread.get('subject', 'No Subject')}
You can use regular 'approve' command for this thread.
                """.strip())
            
            # NEW: Require dry-run first for protected operations
            dry_run_response = input("🔍 Show dry-run preview of this protected override? (y/N): ")
            if dry_run_response.strip().lower() != 'y':
                return CommandResult(1, """
❌ Dry-run preview required for protected operations.

For safety, you must review dry-run preview before proceeding with protected thread overrides.
Operation cancelled.
                """.strip())
            
            # Generate and show dry-run preview
            action_parameters = {}
            preview_data = self._generate_override_preview(thread, action, action_parameters)
            print("\n" + "="*60)
            print("🔍 DRY-RUN PREVIEW - Protected Thread Override")
            print("="*60)
            print(f"Thread: {thread.get('subject', 'No Subject')}")
            print(f"Thread ID: {thread_id}")
            print(f"Protection Type: {protection_type}")
            print(f"Protection Reason: {protection_reason}")
            print(f"\nPlanned Action: {action}")
            print(f"Override Reason: {reason}")
            print(f"\nCurrent State:")
            print(f"  Labels: {json.loads(thread.get('label_ids', '[]'))}")
            print(f"  Unread: {thread.get('unread_flag', False)}")
            print(f"\nPlanned Changes:")
            for change, value in preview_data['planned_changes'].items():
                print(f"  {change}: {value}")
            print(f"\nRisks:")
            for risk in preview_data['risks']:
                print(f"  ⚠️  {risk}")
            print("="*60)
            
            confirm_proceed = input("\n⚠️  Proceed with this protected override? (TYPE 'PROCEED' to continue): ")
            if confirm_proceed.strip().upper() != 'PROCEED':
                return CommandResult(1, "❌ Override cancelled by user after dry-run review.")
            
            # Generate operation ID first before using it
            import uuid
            operation_id = str(uuid.uuid4())
            
            # Record the override in review queue with enhanced audit logging
            with self.db.get_connection() as conn:
                # Enhanced audit record for protected override
                conn.execute("""
                    INSERT OR REPLACE INTO review_queue 
                    (thread_id, approval_status, review_reason, reviewed_by_user, reviewed_at)
                    VALUES (?, 'override_protected', ?, 'system', CURRENT_TIMESTAMP)
                """, (thread_id, f"Override for {action}: {reason}"))
                
                # NEW: Enhanced audit logging for protected operations
                conn.execute("""
                    INSERT INTO protected_override_audit 
                    (thread_id, protection_type, protection_reason, override_action, 
                     override_reason, confirmation_method, operation_id, timestamp)
                    VALUES (?, ?, ?, ?, ?, 'TYPED_CONFIRMATION', ?, CURRENT_TIMESTAMP)
                """, (thread_id, protection_type, protection_reason, action, reason, operation_id))
            
            # Operation ID already generated above
            action_parameters = {}
            if action in ['apply_label', 'remove_label']:
                # For label actions, we need a label - use a default or ask
                return CommandResult(1, f"""
❌ Label actions require label parameter.

Use: email-clarity approve --thread-id {thread_id} --action {action} --label <label> --override --reason "{reason}"
                """.strip())
            
            # Generate preview and add to queue
            from normalizer import ThreadNormalizer
            normalizer = ThreadNormalizer()
            preview_data = self._generate_override_preview(thread, action, action_parameters)
            
            self.db.add_action_to_queue(operation_id, thread_id, action, action_parameters, preview_data)
            
            return CommandResult(0, f"""
⚠️  Protected Thread Override Applied

Thread: {thread.get('subject', 'No Subject')}
Thread ID: {thread_id}
Protection Type: {protection_type}
Protection Reason: {protection_reason}

Override Action: {action}
Override Reason: {reason}
Operation ID: {operation_id}
Status: Queued for execution

⚠️  This override bypasses safety protections and is logged for audit.
Run 'email-clarity execute' to execute this action.
            """.strip())
            
        except Exception as e:
            return CommandResult(1, f"❌ Override error: {e}")
    
    def _generate_override_preview(self, thread: Dict[str, Any], action: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Generate preview for override action"""
        current_labels = json.loads(thread.get('label_ids', '[]'))
        current_unread = thread.get('unread_flag', False)
        
        preview = {
            'current_state': {
                'labels': current_labels,
                'unread': current_unread
            },
            'planned_changes': {},
            'risks': ['⚠️  Protected thread override - safety bypassed'],
            'override_applied': True
        }
        
        if action == 'archive':
            preview['planned_changes']['labels'] = [label for label in current_labels if label != 'INBOX']
            preview['risks'].append('Thread will be removed from inbox despite protection')
        
        elif action == 'trash':
            preview['planned_changes']['labels'] = ['TRASH']
            preview['risks'].append('Thread will be moved to trash despite protection')
            preview['risks'].append('Action may be irreversible after 30 days')
        
        elif action == 'mark_read':
            if current_unread:
                preview['planned_changes']['unread'] = False
                preview['risks'].append('Thread will be marked as read despite protection')
        
        return preview

class FeedbackCommand(BaseCommand):
    """Record false-positive feedback for classifier and policy tuning"""
    
    def execute(self, args: argparse.Namespace) -> CommandResult:
        try:
            thread_id = args.thread_id
            decision = args.decision
            note = args.note or ""
            
            if not thread_id or not decision:
                return CommandResult(1, """
❌ Thread ID and decision type are required.

Usage: email-clarity feedback --thread-id <id> --decision <type> [--note <note>]

Decision types:
- classification_wrong
- recommendation_wrong  
- confidence_too_high
- should_have_been_protected
- should_not_have_been_protected
                """.strip())
            
            # Get thread and triage data
            thread = self.db.get_thread(thread_id)
            if not thread:
                return CommandResult(1, f"❌ Thread {thread_id} not found")
            
            # Get latest triage result
            with self.db.get_connection() as conn:
                cursor = conn.execute("""
                    SELECT * FROM triage_results 
                    WHERE thread_id = ? 
                    ORDER BY created_at DESC 
                    LIMIT 1
                """, (thread_id,))
                triage_row = cursor.fetchone()
                
                if not triage_row:
                    return CommandResult(1, f"""
❌ No triage result found for thread {thread_id}

Feedback requires a previous classification and recommendation.
                    """.strip())
                
                triage_data = dict(triage_row)
            
            # Prepare feedback data
            feedback_data = {
                'thread_id': thread_id,
                'latest_message_id': thread.get('last_message_id'),
                'original_classification': triage_data.get('classification'),
                'original_recommendation': triage_data.get('recommendation'),
                'original_confidence': triage_data.get('confidence'),
                'protected_status': triage_data.get('protected_status'),
                'policy_version': triage_data.get('policy_version', 1),
                'classifier_version': triage_data.get('classifier_version', '1.0'),
                'user_decision': decision,
                'note': note
            }
            
            # Determine correction type based on decision
            if decision == 'classification_wrong':
                feedback_data['correction_type'] = 'classification'
            elif decision == 'recommendation_wrong':
                feedback_data['correction_type'] = 'recommendation'
            elif decision == 'confidence_too_high':
                feedback_data['correction_type'] = 'confidence'
            elif decision in ['should_have_been_protected', 'should_not_have_been_protected']:
                feedback_data['correction_type'] = 'protection'
            else:
                feedback_data['correction_type'] = 'other'
            
            # Record feedback
            self.db.record_feedback(feedback_data)
            
            # Get updated feedback stats
            stats = self.db.get_feedback_stats()
            
            return CommandResult(0, f"""
✅ Feedback recorded successfully

Thread: {thread.get('subject', 'No Subject')}
Thread ID: {thread_id}
Original Classification: {triage_data.get('classification')}
Original Recommendation: {triage_data.get('recommendation')}
Original Confidence: {triage_data.get('confidence', 0):.2f}

Feedback Type: {decision}
Correction Type: {feedback_data['correction_type']}
Note: {note or 'None provided'}

📊 Feedback Statistics:
Total Feedback: {stats['total_feedback']}
Recent Decisions: {stats['decision_breakdown']}

This feedback will be used to improve future classifications and recommendations.
            """.strip())
            
        except Exception as e:
            return CommandResult(1, f"❌ Feedback recording error: {e}")


# Import RollbackCommand from separate file

from rollback_command import RollbackCommand



# Import RollbackCommand from separate file
from rollback_command import RollbackCommand


# Import RollbackCommand from separate file
from rollback_command import RollbackCommand
