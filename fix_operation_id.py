# Fix the operation_id scope issue in OverrideProtectedCommand
with open('commands.py', 'r') as f:
    content = f.read()

# Fix the operation_id scope issue by moving the generation before usage
# Find the problematic section and fix it
old_section = """            confirm_proceed = input("\n⚠️  Proceed with this protected override? (TYPE 'PROCEED' to continue): ")
            if confirm_proceed.strip().upper() != 'PROCEED':
                return CommandResult(1, "❌ Override cancelled by user after dry-run review.")
            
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
            
            # Generate operation ID and approve the action
            import uuid
            operation_id = str(uuid.uuid4())"""

new_section = """            confirm_proceed = input("\n⚠️  Proceed with this protected override? (TYPE 'PROCEED' to continue): ")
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
            
            # Operation ID already generated above"""

content = content.replace(old_section, new_section)

with open('commands.py', 'w') as f:
    f.write(content)

print('Fixed operation_id scope issue')
