import argparse
import sys
import os
from pathlib import Path
from typing import Dict, Any
from datetime import datetime

from database import GmailDatabase
from commands import (
    AuthCommand, HealthCommand, FetchCommand, FetchStatusCommand,
    TriageCommand, ReviewCommand, ApproveCommand, ApproveBatchCommand,
    ExecuteCommand, RollbackCommand, OverrideProtectedCommand, FeedbackCommand,
    AutomationCommand, AutomationRulesCommand, AutomationScheduleCommand, AutomationStatusCommand
)

class EmailClarityApp:

    def __init__(self):
        self.db = GmailDatabase()
        self.db.initialize_database()
    
    def _is_automation_enabled(self) -> bool:
        """Check if automation is enabled (P3 is experimental)"""
        # Check feature flag first
        import os
        if os.getenv('ENABLE_P3_AUTOMATION', 'false').lower() != 'true':
            return False
        
        # For now, P3 is disabled by default until P1/P2 are trusted
        # In a real implementation, this could check a config file or database setting
        return False

    def run(self, args: argparse.Namespace) -> int:
        try:
            if args.command == 'auth':
                return self._handle_auth(args)
            elif args.command == 'health':
                return self._handle_health(args)
            elif args.command == 'fetch':
                return self._handle_fetch(args)
            elif args.command == 'triage':
                return self._handle_triage(args)
            elif args.command == 'review':
                return self._handle_review(args)
            elif args.command == 'approve':
                return self._handle_approve(args)
            elif args.command == 'approve-batch':
                return self._handle_approve_batch(args)
            elif args.command == 'execute':
                return self._handle_execute(args)
            elif args.command == 'rollback':
                return self._handle_rollback(args)
            elif args.command == 'override-protected':
                return self._handle_override_protected(args)
            elif args.command == 'feedback':
                return self._handle_feedback(args)
            elif args.command == 'automation':
                # P2 Closeout Requirement: Freeze P3 automation until P1/P2 stable
                if not self._is_automation_enabled():
                    return print("""
❌ P3 Automation Disabled

P3 (Policy-Driven Automation) is frozen until P1 and P2 are stable.

To enable P3 automation:
export ENABLE_P3_AUTOMATION=true

Current status:
• P1 (Triage) - Needs stability verification
• P2 (Action Queue) - Needs testing and validation
• P3 (Automation) - Frozen for safety

This is a safety measure to prevent automated actions on production data.
                    """)
                return self._handle_automation(args)
            elif args.command == 'automation-rules':
                # P3 experimental protection
                if not self._is_automation_enabled():
                    return print("""
❌ P3 Automation Rules Disabled

P3 (Policy-Driven Automation) is frozen until P1 and P2 are stable.

To enable P3 automation:
export ENABLE_P3_AUTOMATION=true

Current status:
• P1 (Triage) - Needs stability verification
• P2 (Action Queue) - Needs testing and validation
• P3 (Automation) - Frozen for safety

This is a safety measure to prevent automated rule management on production data.
                    """)
                return self._handle_automation_rules(args)
            elif args.command == 'schedule':
                # P3 experimental protection
                if not self._is_automation_enabled():
                    return print("""
❌ P3 Automation Schedule Disabled

P3 (Policy-Driven Automation) is frozen until P1 and P2 are stable.

To enable P3 automation:
export ENABLE_P3_AUTOMATION=true

Current status:
• P1 (Triage) - Needs stability verification
• P2 (Action Queue) - Needs testing and validation
• P3 (Automation) - Frozen for safety

This is a safety measure to prevent automated scheduling on production data.
                    """)
                return self._handle_automation_schedule(args)
            elif args.command == 'automation-status':
                # P3 experimental protection
                if not self._is_automation_enabled():
                    return print("""
❌ P3 Automation Status Disabled

P3 (Policy-Driven Automation) is frozen until P1 and P2 are stable.

To enable P3 automation:
export ENABLE_P3_AUTOMATION=true

Current status:
• P1 (Triage) - Needs stability verification
• P2 (Action Queue) - Needs testing and validation
• P3 (Automation) - Frozen for safety

This is a safety measure to prevent automated status checks on production data.
                    """)
                return self._handle_automation_status(args)
            else:
                print("Unknown command. Use --help for available commands.")
                return 1
        except KeyboardInterrupt:
            print("\nOperation cancelled by user.")
            return 1
        except Exception as e:
            print(f"Error: {e}")
            return 1

    def _handle_auth(self, args: argparse.Namespace) -> int:
        command = AuthCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_health(self, args: argparse.Namespace) -> int:
        command = HealthCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_fetch(self, args: argparse.Namespace) -> int:
        if args.fetch_command == 'status':
            return self._handle_fetch_status(args)
        elif args.fetch_command == 'main':
            return self._handle_fetch_main(args)
        else:
            print("Unknown fetch command. Use 'fetch --help' for available options.")
            return 1

    def _handle_fetch_main(self, args: argparse.Namespace) -> int:
        command = FetchCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_fetch_status(self, args: argparse.Namespace) -> int:
        command = FetchStatusCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_triage(self, args: argparse.Namespace) -> int:
        command = TriageCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_review(self, args: argparse.Namespace) -> int:
        command = ReviewCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_approve(self, args: argparse.Namespace) -> int:
        command = ApproveCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_approve_batch(self, args: argparse.Namespace) -> int:
        command = ApproveBatchCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_execute(self, args: argparse.Namespace) -> int:
        command = ExecuteCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_rollback(self, args: argparse.Namespace) -> int:
        command = RollbackCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_override_protected(self, args: argparse.Namespace) -> int:
        command = OverrideProtectedCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_feedback(self, args: argparse.Namespace) -> int:
        command = FeedbackCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_automation(self, args: argparse.Namespace) -> int:
        # Check if automation is enabled (P3 is experimental)
        if not self._is_automation_enabled():
            print("❌ Automation (P3) is experimental. Use 'automation-rules enable --help' to enable.")
            return 1
        
        command = AutomationCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_automation_rules(self, args: argparse.Namespace) -> int:
        # Check if automation is enabled (P3 is experimental)
        if not self._is_automation_enabled():
            print("❌ Automation (P3) is experimental. Use 'automation-rules enable --help' to enable.")
            return 1
        
        command = AutomationRulesCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_automation_schedule(self, args: argparse.Namespace) -> int:
        # Check if automation is enabled (P3 is experimental)
        if not self._is_automation_enabled():
            print("❌ Automation (P3) is experimental. Use 'automation-rules enable --help' to enable.")
            return 1
        
        command = AutomationScheduleCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

    def _handle_automation_status(self, args: argparse.Namespace) -> int:
        # Check if automation is enabled (P3 is experimental)
        if not self._is_automation_enabled():
            print("❌ Automation (P3) is experimental. Use 'automation-rules enable --help' to enable.")
            return 1
        
        command = AutomationStatusCommand(self.db)
        result = command.execute(args)
        print(result.response_text)
        return result.exit_code

def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="email-clarity",
        description="Email Clarity - Gmail Manager with Intelligent Triage"
    )

    parser.add_argument("--version", action="version", version="Email Clarity 1.0.0")

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    auth_parser = subparsers.add_parser("auth", help="Authenticate with Gmail")
    auth_parser.add_argument("--account", help="Specific account to authenticate")
    auth_parser.add_argument("--modify", action="store_true", help="Request modify permissions (for future phases)")

    health_parser = subparsers.add_parser("health", help="Check Gmail system health")

    fetch_parser = subparsers.add_parser("fetch", help="Fetch Gmail threads")
    fetch_subparsers = fetch_parser.add_subparsers(dest="fetch_command", help="Fetch commands")

    fetch_main_parser = fetch_subparsers.add_parser("main", help="Fetch Gmail threads")
    fetch_main_parser.add_argument("--account", help="Gmail account to use")
    fetch_main_parser.add_argument("--max-threads", type=int, help="Maximum threads to fetch")
    fetch_main_parser.add_argument("--label", default="INBOX", help="Label filter (default: INBOX)")
    fetch_main_parser.add_argument("--days", type=int, default=14, help="Days to look back (default: 14)")
    fetch_main_parser.add_argument("--safe", action="store_true", help="Safe onboarding mode (read-only, capped, no trash)")

    fetch_status_parser = fetch_subparsers.add_parser("status", help="Show fetch status")
    fetch_status_parser.add_argument("--account", help="Specific account to check")

    triage_parser = subparsers.add_parser("triage", help="Classify and triage Gmail threads")
    triage_parser.add_argument("--thread-id", help="Specific thread ID to triage")
    triage_parser.add_argument("--max-threads", type=int, default=50, help="Maximum threads to triage")

    review_parser = subparsers.add_parser("review", help="Review Gmail triage results")
    review_parser.add_argument("--manual", action="store_true", help="Show manual review queue")
    review_parser.add_argument("--limit", type=int, default=20, help="Number of threads to show")

    approve_parser = subparsers.add_parser("approve", help="Approve thread actions")
    approve_parser.add_argument("--thread-id", help="Specific thread ID to approve")
    approve_parser.add_argument("--action", required=True, choices=["archive", "trash", "apply_label", "remove_label", "mark_read"], help="Action to approve")
    approve_parser.add_argument("--label", help="Label name (for apply_label/remove_label actions)")
    approve_parser.add_argument("--override", action="store_true", help="Override protected class (requires manual review)")
    approve_parser.add_argument("--reason", help="Reason for override")

    approve_batch_parser = subparsers.add_parser("approve-batch", help="Approve multiple thread actions")
    approve_batch_parser.add_argument("--category", help="Approve all threads in category")
    approve_batch_parser.add_argument("--confidence", type=float, help="Approve threads above confidence threshold")
    approve_batch_parser.add_argument("--limit", type=int, default=25, help="Maximum threads to approve (max 25)")

    execute_parser = subparsers.add_parser("execute", help="Execute approved actions")
    execute_parser.add_argument("--dry-run", action="store_true", help="Preview actions without executing")

    rollback_parser = subparsers.add_parser("rollback", help="Rollback executed actions")
    rollback_parser.add_argument("--operation-id", help="Operation ID to rollback")
    rollback_parser.add_argument("--all", action="store_true", help="Rollback all recent actions")

    override_parser = subparsers.add_parser("override-protected", help="Override protected class restrictions")
    override_parser.add_argument("--thread-id", required=True, help="Thread ID to override")
    override_parser.add_argument("--action", required=True, choices=["archive", "trash", "apply_label", "remove_label", "mark_read"], help="Action to allow")
    override_parser.add_argument("--reason", required=True, help="Reason for override")
    override_parser.add_argument("--confirm", action="store_true", help="Confirm override action")

    feedback_parser = subparsers.add_parser("feedback", help="Record false-positive feedback")
    feedback_parser.add_argument("--thread-id", required=True, help="Thread ID for feedback")
    feedback_parser.add_argument("--decision", required=True, choices=["classification_wrong", "recommendation_wrong", "confidence_too_high", "should_have_been_protected", "should_not_have_been_protected"], help="Type of correction")
    feedback_parser.add_argument("--note", help="Additional notes about the correction")

    # P3: Automation Commands
    automation_parser = subparsers.add_parser("automation", help="Execute policy-driven inbox automation")
    automation_parser.add_argument("--dry-run", action="store_true", help="Preview automation without executing")
    automation_parser.add_argument("--force", action="store_true", help="Run with default rules (not recommended for production)")

    automation_rules_parser = subparsers.add_parser("automation-rules", help="Manage automation rules")
    automation_rules_subparsers = automation_rules_parser.add_subparsers(dest="action", help="Rules management actions")
    
    automation_rules_list_parser = automation_rules_subparsers.add_parser("list", help="List all automation rules")
    
    automation_rules_create_parser = automation_rules_subparsers.add_parser("create", help="Create default automation rules")
    
    automation_rules_enable_parser = automation_rules_subparsers.add_parser("enable", help="Enable automation rule")
    automation_rules_enable_parser.add_argument("--rule-name", required=True, help="Rule name to enable")
    
    automation_rules_disable_parser = automation_rules_subparsers.add_parser("disable", help="Disable automation rule")
    automation_rules_disable_parser.add_argument("--rule-name", required=True, help="Rule name to disable")
    
    automation_rules_delete_parser = automation_rules_subparsers.add_parser("delete", help="Delete/disable automation rule")
    automation_rules_delete_parser.add_argument("--rule-name", required=True, help="Rule name to delete")

    schedule_parser = subparsers.add_parser("schedule", help="Manage automation scheduling")
    schedule_subparsers = schedule_parser.add_subparsers(dest="action", help="Schedule management actions")
    
    schedule_list_parser = schedule_subparsers.add_parser("list", help="List automation schedules")
    
    schedule_create_parser = schedule_subparsers.add_parser("create", help="Create automation schedule")
    schedule_create_parser.add_argument("schedule_name", help="Schedule name")
    schedule_create_parser.add_argument("schedule_type", choices=["daily", "hourly", "manual"], help="Schedule type")
    schedule_create_parser.add_argument("time", nargs="?", help="Time for daily schedule (HH:MM)")
    
    schedule_enable_parser = schedule_subparsers.add_parser("enable", help="Enable automation schedule")
    schedule_enable_parser.add_argument("--schedule-name", required=True, help="Schedule name to enable")
    
    schedule_disable_parser = schedule_subparsers.add_parser("disable", help="Disable automation schedule")
    schedule_disable_parser.add_argument("--schedule-name", required=True, help="Schedule name to disable")

    automation_status_parser = subparsers.add_parser("automation-status", help="Show automation status and recent activity")

    return parser

def main():
    parser = create_parser()
    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 1

    app = EmailClarityApp()
    return app.run(args)

if __name__ == "__main__":
    sys.exit(main())
