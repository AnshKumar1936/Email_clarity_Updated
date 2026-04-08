"""
Email Clarity Commands

Command implementations for Gmail authentication, fetching, triage, and review.
Each command handles a specific aspect of the Gmail management workflow.
"""

import argparse
import sys
from typing import Dict, Any, List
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


# Placeholder classes for P2 commands (not implemented in P1)
class ApproveCommand(BaseCommand):
    def execute(self, args: argparse.Namespace) -> CommandResult:
        return CommandResult(0, "Approve command not implemented in P1 phase")

class ApproveBatchCommand(BaseCommand):
    def execute(self, args: argparse.Namespace) -> CommandResult:
        return CommandResult(0, "Approve-batch command not implemented in P1 phase")

class ExecuteCommand(BaseCommand):
    def execute(self, args: argparse.Namespace) -> CommandResult:
        return CommandResult(0, "Execute command not implemented in P1 phase")

class RollbackCommand(BaseCommand):
    def execute(self, args: argparse.Namespace) -> CommandResult:
        return CommandResult(0, "Rollback command not implemented in P1 phase")

class OverrideProtectedCommand(BaseCommand):
    def execute(self, args: argparse.Namespace) -> CommandResult:
        return CommandResult(0, "Override-protected command not implemented in P1 phase")

class FeedbackCommand(BaseCommand):
    def execute(self, args: argparse.Namespace) -> CommandResult:
        return CommandResult(0, "Feedback command not implemented in P1 phase")
