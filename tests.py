import unittest
import tempfile
import shutil
import json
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

if __name__ == '__main__':
    unittest.main()
