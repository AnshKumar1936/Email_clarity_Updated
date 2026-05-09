import json
from datetime import datetime
from typing import Dict, Any

from database import GmailDatabase
from commands import CommandResult


class RollbackCommand:
    """Command for rolling back previously executed actions"""
    
    def __init__(self, db: GmailDatabase):
        self.db = db
    
    def execute(self, args) -> CommandResult:
        """Execute rollback command"""
        try:
            # Check for specific operation ID
            if args.operation_id:
                return self._rollback_single_action(args.operation_id)
            
            # Check for rollback all
            if args.all:
                return self._rollback_all_actions()
            
            # Default: show available rollback actions
            return self._show_rollbackable_actions()
            
        except Exception as e:
            return CommandResult(1, f"❌ Rollback command error: {e}")
    
    def _show_rollbackable_actions(self) -> CommandResult:
        """Show actions that can be rolled back"""
        rollbackable = self.db.get_rollbackable_actions()
        
        if not rollbackable:
            return CommandResult(0, "📋 No actions available for rollback")
        
        lines = ["🔄 Available Rollback Actions:", ""]
        
        for action in rollbackable:
            thread = self.db.get_thread(action['thread_id'])
            lines.append(f"Operation ID: {action['operation_id']}")
            lines.append(f"  Thread: {thread.get('subject', 'No Subject')}")
            lines.append(f"  Action: {action['action_type']}")
            lines.append(f"  Time: {action['created_at']}")
            lines.append("")
        
        lines.append("Use --operation-id <ID> to rollback a specific action")
        lines.append("Use --all to rollback all actions")
        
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
            
            # Get authenticated accounts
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
            
            # Get authenticated accounts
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
                        
                except Exception as e:
                    failed.append(action)
            
            return CommandResult(0, f"""
🔄 Rollback completed

✅ Successfully rolled back {len(successful)} actions
❌ Failed to rollback {len(failed)} actions

{'All actions have been rolled back successfully.' if not failed else 'Some actions could not be rolled back. Check individual action logs for details.'}
            """.strip())
            
        except Exception as e:
            return CommandResult(1, f"❌ Rollback all error: {e}")
    
    def _execute_rollback_action(self, connector: 'GmailConnector', thread_id: str, 
                               original_action: str, original_params: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the rollback action for a specific original action"""
        try:
            if original_action == 'archive':
                # Unarchive by moving to INBOX
                result = connector.modify_thread_labels(
                    thread_id=thread_id,
                    add_label_ids=['INBOX']
                )
                return {'success': True, 'result': result}
                
            elif original_action == 'apply_label':
                # Remove the applied label
                label_id = original_params.get('label_id')
                if label_id:
                    result = connector.modify_thread_labels(
                        thread_id=thread_id,
                        remove_label_ids=[label_id]
                    )
                    return {'success': True, 'result': result}
                else:
                    return {'success': False, 'error': 'No label ID found in original action'}
                    
            elif original_action == 'remove_label':
                # Re-apply the removed label
                label_id = original_params.get('label_id')
                if label_id:
                    result = connector.modify_thread_labels(
                        thread_id=thread_id,
                        add_label_ids=[label_id]
                    )
                    return {'success': True, 'result': result}
                else:
                    return {'success': False, 'error': 'No label ID found in original action'}
                    
            elif original_action == 'mark_read':
                # Mark as unread
                result = connector.modify_thread_labels(
                    thread_id=thread_id,
                    remove_label_ids=['UNREAD']
                )
                return {'success': True, 'result': result}
                
            elif original_action == 'mark_unread':
                # Mark as read
                result = connector.modify_thread_labels(
                    thread_id=thread_id,
                    add_label_ids=['UNREAD']
                )
                return {'success': True, 'result': result}
                
            elif original_action == 'trash':
                # Untrash by moving to INBOX
                result = connector.modify_thread_labels(
                    thread_id=thread_id,
                    add_label_ids=['INBOX']
                )
                return {'success': True, 'result': result}
                
            else:
                return {'success': False, 'error': f'Cannot rollback action type: {original_action}'}
                
        except Exception as e:
            return {'success': False, 'error': str(e)}
