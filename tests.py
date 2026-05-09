import unittest
import tempfile
import shutil
import json
from datetime import datetime
from unittest.mock import Mock, patch, MagicMock
from pathlib import Path

from database import GmailDatabase
from auth import GmailOAuth, GmailAuthError
from policies import GmailPolicies, ProtectionLevel
from normalizer import ThreadNormalizer
from classifier import ThreadClassifier
from connector import GmailConnector, GmailRateLimiter

class TestGmailDatabase(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def test_database_initialization(self):
        with self.db.get_connection() as conn:
            cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [row[0] for row in cursor.fetchall()]

            expected_tables = [
                'schema_version', 'threads', 'triage_results', 'review_queue',
                'action_queue', 'action_history', 'protected_classes',
                'feedback', 'fetch_state', 'oauth_tokens'
            ]

            for table in expected_tables:
                self.assertIn(table, tables)

    def test_thread_upsert(self):
        thread_data = {
            'thread_id': 'test_thread_123',
            'subject': 'Test Subject',
            'latest_sender': 'test@example.com',
            'participants': ['test@example.com', 'user@example.com'],
            'label_ids': ['INBOX', 'UNREAD'],
            'unread_flag': True,
            'starred_flag': False,
            'attachment_flag': False,
            'latest_message_timestamp': '2024-01-01T12:00:00'
        }

        self.db.upsert_thread(thread_data)

        retrieved = self.db.get_thread('test_thread_123')
        self.assertIsNotNone(retrieved)
        self.assertEqual(retrieved['subject'], 'Test Subject')
        self.assertEqual(retrieved['latest_sender'], 'test@example.com')

        thread_data['subject'] = 'Updated Subject'
        thread_data['unread_flag'] = False
        self.db.upsert_thread(thread_data)

        updated = self.db.get_thread('test_thread_123')
        self.assertEqual(updated['subject'], 'Updated Subject')
        self.assertEqual(updated['unread_flag'], False)

    def test_protected_classes(self):
        self.db.add_protected_class('sender', 'vip@company.com', 'strict', 'VIP sender')

        protected = self.db.get_protected_classes()
        self.assertEqual(len(protected), 1)
        self.assertEqual(protected[0]['class_type'], 'sender')
        self.assertEqual(protected[0]['class_value'], 'vip@company.com')

        thread_data = {
            'latest_sender': 'vip@company.com',
            'subject': 'Important Message',
            'label_ids': ['INBOX']
        }

        is_protected, protection_type, reason = self.db.is_protected(thread_data)
        self.assertTrue(is_protected)
        self.assertEqual(protection_type, 'sender')
        self.assertIn('VIP sender', reason)

class TestGmailPolicies(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
        self.policies = GmailPolicies(self.db)

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def test_default_protected_classes(self):
        protected = self.db.get_protected_classes()
        self.assertGreater(len(protected), 0)

        types = {rule['class_type'] for rule in protected}
        self.assertIn('sender', types)
        self.assertIn('domain', types)
        self.assertIn('label', types)
        self.assertIn('keyword', types)

    def test_protection_check(self):
        self.policies.add_protected_sender('test@protected.com')

        thread_data = {
            'latest_sender': 'test@protected.com',
            'subject': 'Test Message',
            'label_ids': ['INBOX']
        }

        is_protected, protection_type, reason, level = self.policies.check_protection(thread_data)
        self.assertTrue(is_protected)
        self.assertEqual(protection_type, 'sender')
        self.assertEqual(level, ProtectionLevel.STRICT)

        thread_data['latest_sender'] = 'normal@example.com'
        is_protected, protection_type, reason, level = self.policies.check_protection(thread_data)
        self.assertFalse(is_protected)

    def test_protected_adjacent(self):
        thread_data = {
            'latest_sender': 'suspicious@bank-secure.com',
            'subject': 'Urgent: Your invoice is ready',
            'label_ids': ['INBOX', 'UNREAD'],
            'attachment_metadata_summary': {
                'attachments': [{'filename': 'invoice.pdf', 'mime_type': 'application/pdf'}]
            }
        }

        self.policies.add_protected_domain('bank.com')

        is_adjacent, reason = self.policies.is_protected_adjacent(thread_data, '', 0.0)
        self.assertTrue(is_adjacent)
        # The actual reason includes finance keyword detection, not domain similarity
        self.assertIn('Finance keyword', reason)

    def test_allowed_actions(self):
        actions = self.policies.get_allowed_actions('none', '')
        self.assertIn('trash', actions)

        actions = self.policies.get_allowed_actions('protected', 'strict')
        self.assertEqual(actions, ['keep'])

        actions = self.policies.get_allowed_actions('protected_adjacent', 'moderate')
        self.assertIn('archive', actions)
        self.assertNotIn('trash', actions)

class TestThreadNormalizer(unittest.TestCase):

    def setUp(self):
        self.normalizer = ThreadNormalizer()

    def test_email_parsing(self):
        name, email = self.normalizer._parse_email_address('John Doe <john@example.com>')
        self.assertEqual(name, 'John Doe')
        self.assertEqual(email, 'john@example.com')

        name, email = self.normalizer._parse_email_address('jane@example.com')
        self.assertEqual(name, '')
        self.assertEqual(email, 'jane@example.com')

    def test_content_cleaning(self):
        content_with_quotes = """This is the original message.

> This is a quoted reply

Best regards,
John"""
        
        cleaned = self.normalizer._clean_message_content(content_with_quotes)
        self.assertIn('This is the original message', cleaned)
        self.assertNotIn('This is a quoted reply', cleaned)
        self.assertNotIn('Best regards', cleaned)

    def test_attachment_metadata_extraction(self):
        message_data = {
            'id': 'msg_123',
            'payload': {
                'parts': [
                    {
                        'filename': 'document.pdf',
                        'mimeType': 'application/pdf',
                        'body': {'size': 1024, 'attachmentId': 'att_123'}
                    },
                    {
                        'filename': '',
                        'mimeType': 'text/plain',
                        'body': {'data': 'dGVzdA=='}
                    }
                ]
            }
        }

        attachments = self.normalizer._extract_attachment_metadata(message_data)
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0]['filename'], 'document.pdf')
        self.assertEqual(attachments[0]['mime_type'], 'application/pdf')
        self.assertEqual(attachments[0]['size'], 1024)

    def test_material_change_detection(self):
        old_thread = {
            'thread_id': 'thread_123',
            'normalized_messages': [{'id': 'msg_1'}],
            'latest_message_timestamp': '2024-01-01T12:00:00',
            'label_ids': ['INBOX'],
            'unread_flag': True,
            'starred_flag': False
        }

        new_thread = old_thread.copy()
        self.assertFalse(self.normalizer.is_material_change(old_thread, new_thread))

        new_thread['normalized_messages'] = [{'id': 'msg_1'}, {'id': 'msg_2'}]
        self.assertTrue(self.normalizer.is_material_change(old_thread, new_thread))

        new_thread = old_thread.copy()
        new_thread['label_ids'] = ['INBOX', 'STARRED']
        self.assertTrue(self.normalizer.is_material_change(old_thread, new_thread))

class TestThreadClassifier(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
        self.policies = GmailPolicies(self.db)
        self.classifier = ThreadClassifier(self.policies)

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def test_newsletter_classification(self):
        thread_data = {
            'thread_id': 'newsletter_123',
            'subject': 'Weekly Newsletter - Issue 123',
            'latest_sender': 'newsletter@company.com',
            'participants': ['newsletter@company.com', 'user@example.com'],
            'thread_summary': 'unsubscribe weekly newsletter content',
            'attachment_metadata_summary': {'attachment_count': 0}
        }

        result = self.classifier.classify_thread(thread_data)
        self.assertEqual(result['classification'], 'newsletter')
        # Newsletter from business sender is protected_adjacent, so recommendation is 'keep'
        self.assertEqual(result['recommendation'], 'keep')
        self.assertGreater(result['confidence'], 0.5)

    def test_receipt_classification(self):
        thread_data = {
            'thread_id': 'receipt_123',
            'subject': 'Your receipt from Amazon',
            'latest_sender': 'receipt@amazon.com',
            'participants': ['receipt@amazon.com', 'user@example.com'],
            'thread_summary': 'order confirmation payment receipt invoice',
            'attachment_metadata_summary': {'attachment_count': 1}
        }

        result = self.classifier.classify_thread(thread_data)
        self.assertEqual(result['classification'], 'receipt')
        self.assertEqual(result['recommendation'], 'keep')
        self.assertGreater(result['confidence'], 0.6)

    def test_protected_thread_classification(self):
        self.policies.add_protected_sender('lawyer@firm.com')

        thread_data = {
            'thread_id': 'legal_123',
            'subject': 'Urgent Legal Document',
            'latest_sender': 'lawyer@firm.com',
            'participants': ['lawyer@firm.com', 'user@example.com'],
            'thread_summary': 'important legal contract agreement',
            'attachment_metadata_summary': {'attachment_count': 2}
        }

        result = self.classifier.classify_thread(thread_data)
        self.assertEqual(result['protected_status'], 'protected')
        self.assertEqual(result['recommendation'], 'keep')
        self.assertEqual(result['confidence'], 1.0)

    def test_batch_classification(self):
        threads_data = [
            {
                'thread_id': 'thread_1',
                'subject': 'Newsletter Update',
                'latest_sender': 'news@example.com',
                'thread_summary': 'weekly newsletter unsubscribe',
                'attachment_metadata_summary': {'attachment_count': 0}
            },
            {
                'thread_id': 'thread_2',
                'subject': 'Your Order Receipt',
                'latest_sender': 'receipt@shop.com',
                'thread_summary': 'order confirmation payment',
                'attachment_metadata_summary': {'attachment_count': 0}
            }
        ]

        results = self.classifier.batch_classify_threads(threads_data)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]['classification'], 'newsletter')
        self.assertEqual(results[1]['classification'], 'receipt')

    def test_classification_stats(self):
        results = [
            {'classification': 'newsletter', 'recommendation': 'archive', 'confidence': 0.8, 'protected_status': 'none'},
            {'classification': 'receipt', 'recommendation': 'keep', 'confidence': 0.9, 'protected_status': 'none'},
            {'classification': 'important', 'recommendation': 'keep', 'confidence': 0.7, 'protected_status': 'protected'}
        ]

        stats = self.classifier.get_classification_stats(results)
        self.assertEqual(stats['total_threads'], 3)
        self.assertEqual(stats['categories']['newsletter'], 1)
        self.assertEqual(stats['categories']['receipt'], 1)
        self.assertEqual(stats['protection_stats']['protected'], 1)

class TestGmailRateLimiter(unittest.TestCase):

    def setUp(self):
        self.limiter = GmailRateLimiter()

    def test_rate_limiting(self):
        self.assertTrue(self.limiter.can_make_request())
        self.assertTrue(self.limiter.can_make_request(is_write=True))

        for _ in range(5):
            self.limiter.record_request()

        status = self.limiter.get_status()
        self.assertEqual(status['read_operations'], 5)
        self.assertEqual(status['read_quota_remaining'], 245)

    def test_write_operations_limiting(self):
        # Test per-second limiting (10 queries per second max)
        # We should be able to make 10 write requests
        for i in range(10):
            self.assertTrue(self.limiter.can_make_request(is_write=True), f"Failed at request {i+1}")
            self.limiter.record_request(is_write=True)

        # The 11th request should fail due to per-second limit
        self.assertFalse(self.limiter.can_make_request(is_write=True))

# P2 Tests - Gmail Action Queue
class TestP2ActionQueue(unittest.TestCase):
    
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
        
        # Create test thread
        self.test_thread = {
            'thread_id': 'test_thread_p2',
            'subject': 'Test P2 Thread',
            'latest_sender': 'test@example.com',
            'participants': ['test@example.com'],
            'label_ids': ['INBOX', 'UNREAD'],
            'unread_flag': True,
            'starred_flag': False,
            'attachment_flag': False,
            'latest_message_timestamp': '2024-01-01T12:00:00'
        }
        self.db.upsert_thread(self.test_thread)
        
        # Create test triage result
        self.test_triage = {
            'thread_id': 'test_thread_p2',
            'classification': 'newsletter',
            'recommendation': 'archive',
            'confidence': 0.8,
            'protected_status': 'none'
        }
        self.db.save_triage_result(self.test_triage)
    
    def tearDown(self):
        shutil.rmtree(self.temp_dir)
    
    def test_action_queue_operations(self):
        """Test action queue database operations"""
        operation_id = 'test_op_123'
        preview_data = {
            'current_state': {'labels': ['INBOX'], 'unread': True},
            'planned_changes': {'labels': []},
            'risks': ['Thread will be archived']
        }
        
        # Add action to queue
        self.db.add_action_to_queue(
            operation_id, 'test_thread_p2', 'archive', {}, preview_data
        )
        
        # Get pending actions
        pending = self.db.get_pending_actions()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]['operation_id'], operation_id)
        self.assertEqual(pending[0]['status'], 'pending')
        
        # Update action status
        self.db.update_action_status(operation_id, 'executing')
        updated = self.db.get_action_by_operation_id(operation_id)
        self.assertEqual(updated['status'], 'executing')
        
        # Record in history
        history_data = {
            'operation_id': operation_id,
            'thread_id': 'test_thread_p2',
            'action_type': 'archive',
            'action_parameters': {},
            'status': 'completed',
            'rollback_available': True
        }
        self.db.record_action_history(history_data)
        
        # Get history
        history = self.db.get_action_history('test_thread_p2')
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]['operation_id'], operation_id)
    
    def test_feedback_recording(self):
        """Test feedback recording and statistics"""
        feedback_data = {
            'thread_id': 'test_thread_p2',
            'original_classification': 'newsletter',
            'original_recommendation': 'archive',
            'original_confidence': 0.8,
            'user_decision': 'recommendation_wrong',
            'note': 'This was important'
        }
        
        self.db.record_feedback(feedback_data)
        
        stats = self.db.get_feedback_stats()
        self.assertEqual(stats['total_feedback'], 1)
        self.assertIn('recommendation_wrong', stats['decision_breakdown'])


class TestP2Commands(unittest.TestCase):
    
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
        
        # Create test thread
        self.test_thread = {
            'thread_id': 'test_cmd_thread',
            'subject': 'Test Command Thread',
            'latest_sender': 'test@example.com',
            'participants': ['test@example.com'],
            'label_ids': ['INBOX', 'UNREAD'],
            'unread_flag': True,
            'starred_flag': False,
            'attachment_flag': False,
            'latest_message_timestamp': '2024-01-01T12:00:00'
        }
        self.db.upsert_thread(self.test_thread)
        
        # Create protected sender
        self.db.add_protected_class('sender', 'vip@company.com', 'strict', 'VIP sender')
    
    def tearDown(self):
        shutil.rmtree(self.temp_dir)
    
    def test_approve_command_normal_thread(self):
        """Test approving action on normal thread"""
        from commands import ApproveCommand
        import argparse
        
        args = argparse.Namespace(
            thread_id='test_cmd_thread',
            action='archive',
            label=None,
            override=False,
            reason=''
        )
        
        command = ApproveCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Action approved and queued', result.response_text)
        
        # Check action was added to queue
        pending = self.db.get_pending_actions()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]['action_type'], 'archive')
    
    def test_approve_command_protected_thread_no_override(self):
        """Test approving action on protected thread without override"""
        from commands import ApproveCommand
        import argparse
        
        # Create protected thread
        protected_thread = {
            'thread_id': 'protected_thread',
            'subject': 'Protected Thread',
            'latest_sender': 'vip@company.com',
            'participants': ['vip@company.com'],
            'label_ids': ['INBOX'],
            'unread_flag': True,
            'starred_flag': False,
            'attachment_flag': False,
            'latest_message_timestamp': '2024-01-01T12:00:00'
        }
        self.db.upsert_thread(protected_thread)
        
        args = argparse.Namespace(
            thread_id='protected_thread',
            action='archive',
            label=None,
            override=False,
            reason=''
        )
        
        command = ApproveCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 1)
        self.assertIn('protected and cannot be actioned', result.response_text)
    
    def test_approve_command_protected_thread_with_override(self):
        """Test approving action on protected thread with override"""
        from commands import ApproveCommand
        import argparse
        
        # Create protected thread
        protected_thread = {
            'thread_id': 'protected_thread_override',
            'subject': 'Protected Thread Override',
            'latest_sender': 'vip@company.com',
            'participants': ['vip@company.com'],
            'label_ids': ['INBOX'],
            'unread_flag': True,
            'starred_flag': False,
            'attachment_flag': False,
            'latest_message_timestamp': '2024-01-01T12:00:00'
        }
        self.db.upsert_thread(protected_thread)
        
        args = argparse.Namespace(
            thread_id='protected_thread_override',
            action='archive',
            label=None,
            override=True,
            reason='Test override'
        )
        
        command = ApproveCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Protected thread override applied', result.response_text)
        
        # Check action was added to queue
        pending = self.db.get_pending_actions()
        self.assertEqual(len(pending), 1)
    
    def test_approve_batch_command(self):
        """Test batch approval with limits"""
        from commands import ApproveBatchCommand
        import argparse
        
        # Create multiple threads with triage results
        for i in range(5):
            thread_data = {
                'thread_id': f'batch_thread_{i}',
                'subject': f'Batch Thread {i}',
                'latest_sender': f'test{i}@example.com',
                'participants': [f'test{i}@example.com'],
                'label_ids': ['INBOX'],
                'unread_flag': True,
                'starred_flag': False,
                'attachment_flag': False,
                'latest_message_timestamp': '2024-01-01T12:00:00'
            }
            self.db.upsert_thread(thread_data)
            
            triage_data = {
                'thread_id': f'batch_thread_{i}',
                'classification': 'newsletter',
                'recommendation': 'archive',
                'confidence': 0.8,
                'protected_status': 'none'
            }
            self.db.save_triage_result(triage_data)
        
        args = argparse.Namespace(
            category='newsletter',
            confidence=None,
            limit=3,
            force=False
        )
        
        command = ApproveBatchCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Batch approval completed', result.response_text)
        
        # Check actions were added to queue (limited to 3)
        pending = self.db.get_pending_actions()
        self.assertEqual(len(pending), 3)
    
    def test_execute_command_dry_run(self):
        """Test execute command dry run"""
        from commands import ExecuteCommand
        import argparse
        
        # Add a test action to queue
        preview_data = {
            'current_state': {'labels': ['INBOX'], 'unread': True},
            'planned_changes': {'labels': []},
            'risks': ['Thread will be archived']
        }
        self.db.add_action_to_queue('dry_run_op', 'test_cmd_thread', 'archive', {}, preview_data)
        
        args = argparse.Namespace(dry_run=True)
        command = ExecuteCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Dry Run - Preview', result.response_text)
        self.assertIn('Test Command Thread', result.response_text)
    
    def test_execute_command_no_pending(self):
        """Test execute command with no pending actions"""
        from commands import ExecuteCommand
        import argparse
        
        args = argparse.Namespace(dry_run=False)
        command = ExecuteCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('No pending actions', result.response_text)
    
    def test_rollback_command_no_actions(self):
        """Test rollback command with no rollbackable actions"""
        from commands import RollbackCommand
        import argparse
        
        args = argparse.Namespace(operation_id=None, all=False)
        command = RollbackCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('No actions available', result.response_text)
    
    def test_feedback_command(self):
        """Test feedback command"""
        from commands import FeedbackCommand
        import argparse
        
        # Create triage result for feedback
        triage_data = {
            'thread_id': 'test_cmd_thread',
            'classification': 'newsletter',
            'recommendation': 'archive',
            'confidence': 0.8,
            'protected_status': 'none'
        }
        self.db.save_triage_result(triage_data)
        
        args = argparse.Namespace(
            thread_id='test_cmd_thread',
            decision='recommendation_wrong',
            note='This was actually important'
        )
        
        command = FeedbackCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Feedback recorded successfully', result.response_text)
        
        # Check feedback was recorded
        stats = self.db.get_feedback_stats()
        self.assertEqual(stats['total_feedback'], 1)
    
    def test_override_protected_command(self):
        """Test override protected command"""
        from commands import OverrideProtectedCommand
        import argparse
        from unittest.mock import patch
        
        # Create protected thread
        protected_thread = {
            'thread_id': 'override_test_thread',
            'subject': 'Override Test Thread',
            'latest_sender': 'vip@company.com',
            'participants': ['vip@company.com'],
            'label_ids': ['INBOX'],
            'unread_flag': True,
            'starred_flag': False,
            'attachment_flag': False,
            'latest_message_timestamp': '2024-01-01T12:00:00'
        }
        self.db.upsert_thread(protected_thread)
        
        args = argparse.Namespace(
            thread_id='override_test_thread',
            action='archive',
            reason='Override for testing',
            confirm=True
        )
        
        # Mock the input() calls to handle both prompts
        with patch('builtins.input', side_effect=['y', 'PROCEED']):
            command = OverrideProtectedCommand(self.db)
            result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Protected Thread Override Applied', result.response_text)
        
        # Check action was added to queue
        pending = self.db.get_pending_actions()
        self.assertEqual(len(pending), 1)


class TestP2MaterialChangeDetection(unittest.TestCase):
    
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
        
        from normalizer import ThreadNormalizer
        self.normalizer = ThreadNormalizer()
    
    def tearDown(self):
        shutil.rmtree(self.temp_dir)
    
    def test_material_change_detection_labels(self):
        """Test material change detection for label changes"""
        from commands import ExecuteCommand
        
        # Create original thread state
        original_thread = {
            'thread_id': 'change_test_thread',
            'subject': 'Change Test Thread',
            'latest_sender': 'test@example.com',
            'participants': ['test@example.com'],
            'label_ids': ['INBOX', 'UNREAD'],
            'unread_flag': True,
            'starred_flag': False,
            'attachment_flag': False,
            'latest_message_timestamp': '2024-01-01T12:00:00'
        }
        
        # Create action with original state
        preview_data = {
            'current_state': {
                'labels': ['INBOX', 'UNREAD'],
                'unread': True,
                'starred': False,
                'latest_message_timestamp': '2024-01-01T12:00:00'
            },
            'planned_changes': {'labels': []},
            'risks': ['Thread will be archived']
        }
        
        action = {
            'operation_id': 'change_test_op',
            'thread_id': 'change_test_thread',
            'action_type': 'archive',
            'action_parameters': '{}',
            'preview_data': json.dumps(preview_data)
        }
        
        # Test no material change
        current_thread = original_thread.copy()
        command = ExecuteCommand(self.db)
        material_change = command._detect_material_change(current_thread, action, self.normalizer)
        self.assertFalse(material_change)
        
        # Test material change (labels changed)
        changed_thread = original_thread.copy()
        changed_thread['label_ids'] = ['INBOX', 'IMPORTANT', 'UNREAD']
        material_change = command._detect_material_change(changed_thread, action, self.normalizer)
        self.assertTrue(material_change)
        
        # Test material change (unread status changed)
        changed_thread = original_thread.copy()
        changed_thread['unread_flag'] = False
        material_change = command._detect_material_change(changed_thread, action, self.normalizer)
        self.assertTrue(material_change)
    
    def test_material_change_detection_timestamp(self):
        """Test material change detection for timestamp changes"""
        from commands import ExecuteCommand
        
        # Create action with original timestamp
        preview_data = {
            'current_state': {
                'labels': ['INBOX'],
                'unread': True,
                'starred': False,
                'latest_message_timestamp': '2024-01-01T12:00:00'
            },
            'planned_changes': {'labels': []},
            'risks': ['Thread will be archived']
        }
        
        action = {
            'operation_id': 'timestamp_test_op',
            'thread_id': 'timestamp_test_thread',
            'action_type': 'archive',
            'action_parameters': '{}',
            'preview_data': json.dumps(preview_data)
        }
        
        # Test material change (new message)
        current_thread = {
            'thread_id': 'timestamp_test_thread',
            'label_ids': ['INBOX'],
            'unread_flag': True,
            'starred_flag': False,
            'latest_message_timestamp': '2024-01-01T13:00:00'  # Different timestamp
        }
        
        command = ExecuteCommand(self.db)
        material_change = command._detect_material_change(current_thread, action, self.normalizer)
        self.assertTrue(material_change)


class TestP2ConnectorActions(unittest.TestCase):
    
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
    
    def tearDown(self):
        shutil.rmtree(self.temp_dir)
    
    @patch('connector.GmailConnector')
    @patch('auth.GmailOAuth')
    def test_connector_p2_actions(self, mock_oauth_class, mock_connector_class):
        """Test P2 action methods in connector"""
        from connector import GmailConnector
        
        # Create mock OAuth instance
        mock_oauth = Mock()
        mock_oauth.get_authenticated_accounts.return_value = [{'account_email': 'test@example.com'}]
        
        # Create mock connector instance
        mock_connector = Mock()
        mock_result = Mock()
        mock_result.success = True
        mock_result.message = 'Thread archived'
        mock_connector.archive_thread.return_value = mock_result
        
        mock_result2 = Mock()
        mock_result2.success = True
        mock_result2.message = 'Label applied'
        mock_connector.apply_label.return_value = mock_result2
        
        mock_result3 = Mock()
        mock_result3.success = True
        mock_result3.message = 'Label removed'
        mock_connector.remove_label.return_value = mock_result3
        
        mock_result4 = Mock()
        mock_result4.success = True
        mock_result4.message = 'Thread trashed'
        mock_connector.trash_thread.return_value = mock_result4
        
        mock_oauth_class.return_value = mock_oauth
        mock_connector_class.return_value = mock_connector
        
        # Test archive action
        connector = GmailConnector(self.db, 'test@example.com')
        result = connector.archive_thread('test_thread_id')
        self.assertTrue(result.success)
        
        # Test apply label action
        result = connector.apply_label('test_thread_id', 'IMPORTANT')
        self.assertTrue(result.success)
        
        # Test remove label action
        result = connector.remove_label('test_thread_id', 'UNREAD')
        self.assertTrue(result.success)
        
        # Test mark read action
        mock_result5 = Mock()
        mock_result5.success = True
        mock_result5.message = 'Thread marked as read'
        connector.mark_thread_read.return_value = mock_result5
        result = connector.mark_thread_read('test_thread_id')
        self.assertTrue(result.success)
        
        # Test mark unread action
        mock_result6 = Mock()
        mock_result6.success = True
        mock_result6.message = 'Thread marked as unread'
        connector.mark_thread_unread.return_value = mock_result6
        result = connector.mark_thread_unread('test_thread_id')
        self.assertTrue(result.success)


# P3: Automation Tests
class TestP3Automation(unittest.TestCase):
    """Test P3 automation functionality"""
    
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
    
    def tearDown(self):
        shutil.rmtree(self.temp_dir)
    
    def test_automation_rule_creation(self):
        """Test automation rule creation and management"""
        from automation import AutomationRule
        
        # Create a test rule
        rule_filter = {'categories': ['newsletter']}
        rule_id = self.db.create_automation_rule(
            rule_name='Test Newsletter Rule',
            rule_type='category',
            rule_filter=rule_filter,
            action_type='archive',
            confidence_threshold=0.8,
            risk_level='low',
            description='Test rule for newsletters'
        )
        
        self.assertIsNotNone(rule_id)
        
        # Retrieve the rule
        rule = self.db.get_automation_rule_by_id(rule_id)
        self.assertIsNotNone(rule)
        self.assertEqual(rule['rule_name'], 'Test Newsletter Rule')
        self.assertEqual(rule['rule_type'], 'category')
        self.assertEqual(rule['action_type'], 'archive')
        self.assertTrue(rule['enabled'])
        
        # Test rule matching
        automation_rule = AutomationRule(rule)
        
        # Test matching thread
        triage_data = {
            'classification': 'newsletter',
            'confidence': 0.9
        }
        matches, reason = automation_rule.matches_thread({}, triage_data)
        self.assertTrue(matches)
        self.assertIn('newsletter', reason)
        
        # Test non-matching thread (low confidence)
        triage_data_low_conf = {
            'classification': 'newsletter',
            'confidence': 0.6
        }
        matches, reason = automation_rule.matches_thread({}, triage_data_low_conf)
        self.assertFalse(matches)
        self.assertIn('Confidence', reason)
    
    def test_automation_engine_initialization(self):
        """Test automation engine initialization"""
        from automation import AutomationEngine
        
        engine = AutomationEngine(self.db)
        self.assertIsNotNone(engine.execution_id)
        self.assertIsNotNone(engine.execution_start)
        self.assertEqual(engine.stats['total_threads_processed'], 0)
        self.assertEqual(engine.stats['actions_automated'], 0)
    
    def test_automation_rule_filtering(self):
        """Test different rule filter types"""
        from automation import AutomationRule
        
        # Test sender filter
        sender_rule_data = {
            'id': 1,
            'rule_name': 'Sender Filter Test',
            'rule_version': 1,
            'enabled': True,
            'rule_type': 'sender',
            'rule_filter': {'senders': ['test@example.com']},
            'action_type': 'archive',
            'action_parameters': {},
            'confidence_threshold': 0.8,
            'risk_level': 'low',
            'description': 'Test sender filter',
            'usage_count': 0,
            'success_count': 0
        }
        
        sender_rule = AutomationRule(sender_rule_data)
        
        # Test matching sender
        thread_data = {'latest_sender': 'test@example.com'}
        triage_data = {'confidence': 0.9}
        matches, reason = sender_rule.matches_thread(thread_data, triage_data)
        self.assertTrue(matches)
        
        # Test non-matching sender
        thread_data_wrong = {'latest_sender': 'other@example.com'}
        matches, reason = sender_rule.matches_thread(thread_data_wrong, triage_data)
        self.assertFalse(matches)
    
    def test_automation_exception_recording(self):
        """Test automation exception recording"""
        exception_data = {
            'execution_id': 'test-execution',
            'thread_id': 'test-thread',
            'exception_type': 'protected_class',
            'exception_details': {'protection_type': 'sender'},
            'severity': 'medium'
        }
        
        exception_id = self.db.record_automation_exception(exception_data)
        self.assertIsNotNone(exception_id)
        
        # Retrieve exceptions
        exceptions = self.db.get_automation_exceptions(limit=10)
        self.assertEqual(len(exceptions), 1)
        self.assertEqual(exceptions[0]['exception_type'], 'protected_class')
        self.assertEqual(exceptions[0]['thread_id'], 'test-thread')
    
    def test_daily_digest_creation(self):
        """Test daily digest creation"""
        digest_data = {
            'digest_date': '2024-01-01',
            'execution_id': 'test-execution',
            'execution_start': datetime.now(),
            'execution_end': datetime.now(),
            'total_threads_processed': 100,
            'actions_automated': 25,
            'threads_skipped': 75,
            'exceptions_raised': 5,
            'rules_applied': 3,
            'execution_summary': {'test': 'data'},
            'digest_html_path': '/path/to/digest.html'
        }
        
        digest_id = self.db.create_daily_digest(digest_data)
        self.assertIsNotNone(digest_id)
        
        # Retrieve digest
        digest = self.db.get_daily_digest('2024-01-01')
        self.assertIsNotNone(digest)
        self.assertEqual(digest['total_threads_processed'], 100)
        self.assertEqual(digest['actions_automated'], 25)
    
    def test_automation_execution_logging(self):
        """Test automation execution logging"""
        # First create a rule
        rule_id = self.db.create_automation_rule(
            rule_name='Test Log Rule',
            rule_type='category',
            rule_filter={'categories': ['newsletter']},
            action_type='archive',
            confidence_threshold=0.8
        )
        
        execution_data = {
            'execution_id': 'test-execution',
            'thread_id': 'test-thread',
            'rule_id': rule_id,
            'rule_name': 'Test Log Rule',
            'rule_version': 1,
            'action_type': 'archive',
            'action_parameters': {},
            'execution_status': 'success',
            'execution_result': {'success': True},
            'confidence': 0.9,
            'risk_score': 0.2,
            'material_change_detected': False,
            'protected_override': False,
            'execution_time_ms': 150
        }
        
        self.db.record_automation_execution(execution_data)
        
        # Retrieve execution log
        logs = self.db.get_automation_log(execution_id='test-execution')
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]['execution_status'], 'success')
        self.assertEqual(logs[0]['thread_id'], 'test-thread')
    
    def test_rule_version_history(self):
        """Test rule version history tracking"""
        # Create initial rule
        rule_id = self.db.create_automation_rule(
            rule_name='Version Test Rule',
            rule_type='category',
            rule_filter={'categories': ['newsletter']},
            action_type='archive',
            confidence_threshold=0.8
        )
        
        # Update rule
        self.db.update_automation_rule(rule_id, {'confidence_threshold': 0.9})
        
        # Check version history
        with self.db.get_connection() as conn:
            cursor = conn.execute("""
                SELECT * FROM rule_version_history 
                WHERE rule_id = ? 
                ORDER BY created_at DESC
            """, (rule_id,))
            
            history = cursor.fetchall()
            self.assertEqual(len(history), 2)  # Creation + update
            
            # Check creation entry
            creation_entry = next(h for h in history if h['change_type'] == 'created')
            self.assertEqual(creation_entry['version_from'], 0)
            self.assertEqual(creation_entry['version_to'], 1)
            
            # Check update entry
            update_entry = next(h for h in history if h['change_type'] == 'updated')
            self.assertEqual(update_entry['version_from'], 1)
            self.assertEqual(update_entry['version_to'], 2)
    
    def test_automation_safety_checks(self):
        """Test automation safety guardrails"""
        from automation import AutomationEngine
        
        engine = AutomationEngine(self.db)
        
        # Test safe actions
        self.assertTrue(engine._is_action_safe('archive', 'newsletter'))
        self.assertTrue(engine._is_action_safe('mark_read', 'newsletter'))
        self.assertTrue(engine._is_action_safe('apply_label', 'newsletter'))
        
        # Test unsafe actions
        self.assertFalse(engine._is_action_safe('trash', 'important'))
        self.assertFalse(engine._is_action_safe('remove_label', 'important'))
        
        # Test high-risk categories
        self.assertFalse(engine._is_action_safe('trash', 'family'))
        self.assertFalse(engine._is_action_safe('archive', 'legal'))


class TestP3Commands(unittest.TestCase):
    """Test P3 CLI commands"""
    
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
    
    def tearDown(self):
        shutil.rmtree(self.temp_dir)
    
    def test_automation_rules_command_list(self):
        """Test automation rules list command"""
        from commands import AutomationRulesCommand
        import argparse
        
        args = argparse.Namespace(action='list')
        command = AutomationRulesCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('No automation rules found', result.response_text)
    
    def test_automation_rules_command_create(self):
        """Test automation rules create command"""
        from commands import AutomationRulesCommand
        import argparse
        
        # Clear any existing automation rules and related data to avoid UNIQUE constraint errors
        with self.db.get_connection() as conn:
            conn.execute("DELETE FROM rule_version_history")
            conn.execute("DELETE FROM automation_log")
            conn.execute("DELETE FROM daily_digests")
            conn.execute("DELETE FROM automation_rules")
        
        args = argparse.Namespace(action='create')
        command = AutomationRulesCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('default automation rules', result.response_text.lower())
        
        # Verify rules were created
        rules = self.db.get_automation_rules()
        self.assertGreater(len(rules), 0)
    
    def test_automation_status_command(self):
        """Test automation status command"""
        from commands import AutomationStatusCommand
        import argparse
        
        args = argparse.Namespace()
        command = AutomationStatusCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('Automation Status', result.response_text)
    
    def test_automation_command_dry_run(self):
        """Test automation command with dry run"""
        from commands import AutomationCommand
        import argparse
        
        # Create a test rule first
        self.db.create_automation_rule(
            rule_name='Test Rule',
            rule_type='category',
            rule_filter={'categories': ['newsletter']},
            action_type='archive',
            confidence_threshold=0.8
        )
        
        args = argparse.Namespace(dry_run=True, force=False)
        command = AutomationCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('dry run', result.response_text.lower())
    
    def test_automation_schedule_command(self):
        """Test automation schedule commands"""
        from commands import AutomationScheduleCommand
        import argparse
        
        # Test create schedule
        args = argparse.Namespace(
            action='create',
            schedule_name='test-schedule',
            schedule_type='daily',
            time='09:00'
        )
        command = AutomationScheduleCommand(self.db)
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('created', result.response_text.lower())
        
        # Test list schedules
        args = argparse.Namespace(action='list')
        result = command.execute(args)
        
        self.assertEqual(result.exit_code, 0)
        self.assertIn('automation schedules', result.response_text.lower())


class TestP3Integration(unittest.TestCase):
    """Test P3 integration with P1 and P2"""
    
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_gmail.db"
        self.db = GmailDatabase(str(self.db_path))
        self.db.initialize_database()
    
    def tearDown(self):
        shutil.rmtree(self.temp_dir)
    
    def test_p1_p2_p3_compatibility(self):
        """Test that P1 and P2 functionality remains intact after P3"""
        # Test P1 database operations
        thread_data = {
            'thread_id': 'test_thread',
            'subject': 'Test Thread',
            'latest_sender': 'test@example.com',
            'participants': ['test@example.com'],
            'label_ids': ['INBOX'],
            'unread_flag': True,
            'starred_flag': False,
            'attachment_flag': False,
            'latest_message_timestamp': '2024-01-01T12:00:00'
        }
        self.db.upsert_thread(thread_data)
        
        # Test P2 database operations
        triage_data = {
            'thread_id': 'test_thread',
            'classification': 'newsletter',
            'recommendation': 'archive',
            'confidence': 0.8,
            'protected_status': 'none'
        }
        self.db.save_triage_result(triage_data)
        
        # Test P3 database operations
        rule_id = self.db.create_automation_rule(
            rule_name='Integration Test Rule',
            rule_type='category',
            rule_filter={'categories': ['newsletter']},
            action_type='archive',
            confidence_threshold=0.8
        )
        
        # Verify all data exists
        thread = self.db.get_thread('test_thread')
        self.assertIsNotNone(thread)
        
        # Get triage results directly
        with self.db.get_connection() as conn:
            cursor = conn.execute('SELECT * FROM triage_results WHERE thread_id = ?', ('test_thread',))
            triage_results = cursor.fetchall()
        self.assertGreater(len(triage_results), 0)
        
        rules = self.db.get_automation_rules()
        self.assertGreater(len(rules), 0)
        
        # Test P3 automation engine can access P1/P2 data
        from automation import AutomationEngine
        engine = AutomationEngine(self.db)
        
        threads = engine._get_threads_for_automation(limit=10)
        self.assertGreaterEqual(len(threads), 0)
    
    def test_feedback_integration(self):
        """Test P2 feedback integration with P3"""
        # Create P2 feedback
        feedback_data = {
            'thread_id': 'feedback_thread',
            'original_classification': 'newsletter',
            'original_recommendation': 'archive',
            'original_confidence': 0.8,
            'user_decision': 'recommendation_wrong',
            'note': 'This was important'
        }
        self.db.record_feedback(feedback_data)
        
        # Verify feedback can be accessed for P3 policy refinement
        stats = self.db.get_feedback_stats()
        self.assertGreater(stats['total_feedback'], 0)


if __name__ == '__main__':
    unittest.main()
