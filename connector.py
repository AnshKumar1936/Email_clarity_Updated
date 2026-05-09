import time
import json
import random
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime, timedelta

try:
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from google.oauth2.credentials import Credentials
    GOOGLE_AVAILABLE = True
except ImportError:
    GOOGLE_AVAILABLE = False

from auth import GmailOAuth, GmailAuthError
from database import GmailDatabase

class GmailRateLimiter:
    QUOTA_READ_OPERATIONS = 250
    QUOTA_WRITE_OPERATIONS = 50
    QUOTA_QUERIES_PER_SECOND = 10

    def __init__(self):
        self.read_operations = 0
        self.write_operations = 0
        self.queries_this_second = 0
        self.last_second_reset = time.time()
        self.last_quota_reset = time.time()
        self.quota_window = 100

    def can_make_request(self, is_write: bool = False) -> bool:
        now = time.time()

        if now - self.last_second_reset >= 1:
            self.queries_this_second = 0
            self.last_second_reset = now

        if now - self.last_quota_reset >= self.quota_window:
            self.read_operations = 0
            self.write_operations = 0
            self.last_quota_reset = now

        if self.queries_this_second >= self.QUOTA_QUERIES_PER_SECOND:
            return False

        if is_write:
            if self.write_operations >= self.QUOTA_WRITE_OPERATIONS:
                return False
        else:
            if self.read_operations >= self.QUOTA_READ_OPERATIONS:
                return False

        return True

    def record_request(self, is_write: bool = False) -> None:
        self.queries_this_second += 1

        if is_write:
            self.write_operations += 1
        else:
            self.read_operations += 1

    def get_wait_time(self) -> float:
        now = time.time()

        if self.queries_this_second >= self.QUOTA_QUERIES_PER_SECOND - 1:
            return 1.0 - (now - self.last_second_reset)

        quota_reset_in = self.quota_window - (now - self.last_quota_reset)

        if self.write_operations >= self.QUOTA_WRITE_OPERATIONS - 5:
            return max(quota_reset_in, 5.0)

        if self.read_operations >= self.QUOTA_READ_OPERATIONS - 10:
            return max(quota_reset_in, 2.0)

        return 0.0

    def get_status(self) -> Dict[str, Any]:
        now = time.time()
        quota_reset_in = max(0, self.quota_window - (now - self.last_quota_reset))

        return {
            'read_operations': self.read_operations,
            'write_operations': self.write_operations,
            'queries_per_second': self.queries_this_second,
            'quota_reset_in_seconds': quota_reset_in,
            'read_quota_remaining': max(0, self.QUOTA_READ_OPERATIONS - self.read_operations),
            'write_quota_remaining': max(0, self.QUOTA_WRITE_OPERATIONS - self.write_operations)
        }

class GmailConnector:

    def __init__(self, database: GmailDatabase, account_email: str):
        if not GOOGLE_AVAILABLE:
            raise ImportError("Google libraries not installed")

        self.db = database
        self.account_email = account_email
        self.oauth = GmailOAuth(database)
        self.rate_limiter = GmailRateLimiter()
        self.service = None
        self._initialize_service()

    def _initialize_service(self) -> None:
        credentials = self.oauth.get_credentials(self.account_email)
        if not credentials:
            raise GmailAuthError(f"No valid credentials for {self.account_email}")

        self.service = build('gmail', 'v1', credentials=credentials)

    def _execute_with_backoff(self, operation_func, is_write=False, **kwargs) -> Any:
        max_retries = 5
        base_delay = 1.0
        max_delay = 60.0

        for attempt in range(max_retries):
            while not self.rate_limiter.can_make_request():
                wait_time = self.rate_limiter.get_wait_time()
                if wait_time > 0:
                    time.sleep(wait_time)

            try:
                self.rate_limiter.record_request(is_write)

                result = operation_func(**kwargs)
                return result

            except HttpError as e:
                error_details = self._parse_http_error(e)

                if error_details['reason'] == 'userRateLimitExceeded':
                    delay = min(base_delay * (2 ** attempt) + random.uniform(0, 1), max_delay)
                    print(f"Rate limit exceeded, waiting {delay:.2f}s before retry {attempt + 1}/{max_retries}")
                    time.sleep(delay)
                    continue

                elif error_details['reason'] == 'quotaExceeded':
                    delay = min(base_delay * (3 ** attempt) + random.uniform(0, 2), max_delay)
                    print(f"Quota exceeded, waiting {delay:.2f}s before retry {attempt + 1}/{max_retries}")
                    time.sleep(delay)
                    continue

                elif error_details['reason'] in ['invalidCredentials', 'unauthorized']:
                    print("Authentication error, attempting to refresh credentials...")
                    self._initialize_service()
                    continue

                else:
                    raise e

            except Exception as e:
                if attempt == max_retries - 1:
                    raise e

                delay = min(base_delay * (2 ** attempt) + random.uniform(0, 1), max_delay)
                print(f"Error occurred, waiting {delay:.2f}s before retry {attempt + 1}/{max_retries}: {e}")
                time.sleep(delay)

        raise Exception(f"Operation failed after {max_retries} retries")

    def _parse_http_error(self, error: HttpError) -> Dict[str, Any]:
        error_data = json.loads(error.content.decode('utf-8'))
        error_info = error_data.get('error', {})

        return {
            'reason': error_info.get('errors', [{}])[0].get('reason', 'unknown'),
            'message': error_info.get('message', str(error)),
            'code': error_info.get('code', error.resp.status)
        }

    def get_profile(self) -> Dict[str, Any]:
        try:
            result = self._execute_with_backoff(
                self.service.users().getProfile,
                userId='me'
            )
            return dict(result)
        except Exception as e:
            raise Exception(f"Failed to get profile: {e}")

    def list_threads(self, max_results: int = 100,
                    label_ids: Optional[List[str]] = None,
                    query: Optional[str] = None) -> List[Dict[str, Any]]:
        try:
            kwargs = {
                'userId': 'me',
                'maxResults': max_results
            }

            if label_ids:
                kwargs['labelIds'] = label_ids

            if query:
                kwargs['q'] = query

            result = self._execute_with_backoff(
                lambda: self.service.users().threads().list(**kwargs).execute()
            )

            threads = result.get('threads', [])
            return threads

        except Exception as e:
            raise Exception(f"Failed to list threads: {e}")

    def get_thread(self, thread_id: str) -> Dict[str, Any]:
        try:
            result = self._execute_with_backoff(
                lambda: self.service.users().threads().get(
                    userId='me',
                    id=thread_id,
                    format='full'
                ).execute()
            )
            return dict(result)

        except Exception as e:
            raise Exception(f"Failed to get thread {thread_id}: {e}")

    def get_message(self, message_id: str) -> Dict[str, Any]:
        try:
            result = self._execute_with_backoff(
                lambda: self.service.users().messages().get(
                    userId='me',
                    id=message_id,
                    format='full'
                ).execute()
            )
            return dict(result)

        except Exception as e:
            raise Exception(f"Failed to get message {message_id}: {e}")

    def get_history(self, start_history_id: str,
                   history_types: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        try:
            kwargs = {
                'userId': 'me',
                'startHistoryId': start_history_id
            }

            if history_types:
                kwargs['historyTypes'] = history_types

            result = self._execute_with_backoff(
                lambda: self.service.users().history().list(**kwargs).execute()
            )

            histories = result.get('history', [])
            return [dict(history) for history in histories]

        except Exception as e:
            raise Exception(f"Failed to get history: {e}")

    def modify_thread_labels(self, thread_id: str,
                           add_label_ids: Optional[List[str]] = None,
                           remove_label_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        try:
            # Build body for label changes only
            body = {}
            if add_label_ids:
                body['addLabelIds'] = add_label_ids
            if remove_label_ids:
                body['removeLabelIds'] = remove_label_ids

            result = self._execute_with_backoff(
                lambda: self.service.users().threads().modify(
                    userId='me',
                    id=thread_id,
                    body=body
                ).execute(),
                is_write=True
            )

            return dict(result)

        except Exception as e:
            raise Exception(f"Failed to modify thread labels: {e}")

    def trash_thread(self, thread_id: str) -> Dict[str, Any]:
        """Trash a thread (P2 closeout: no-trash test for important emails)"""
        try:
            # P2 Closeout Requirement: Do not test trash against important mail
            # Check if thread is important before allowing trash
            thread = self.db.get_thread(thread_id)
            if not thread:
                return {'success': False, 'error': 'Thread not found'}
            
            # Check if thread is marked as important
            labels = thread.get('label_ids', [])
            if isinstance(labels, str):
                labels = json.loads(labels)
            
            # Important indicators (can be extended based on requirements)
            important_indicators = ['IMPORTANT', 'STARRED', 'UNREAD']
            is_important = any(
                label in labels for label in important_indicators or
                (label == 'IMPORTANT' or any(indicator in thread.get('subject', '').lower() for indicator in important_indicators))
            )
            
            if is_important:
                return {'success': False, 'error': 'Cannot trash important email. Use override-protected command if needed.'}
            
            # Allow trashing for non-important emails
            result = self._execute_with_backoff(
                lambda: self.service.users().threads().trash(
                    userId='me',
                    id=thread_id
                ).execute(),
                is_write=True
            )
            
            return dict(result)

        except Exception as e:
            raise Exception(f"Failed to trash thread: {e}")

    def untrash_thread(self, thread_id: str) -> Dict[str, Any]:
        try:
            result = self._execute_with_backoff(
                lambda: self.service.users().threads().untrash(
                    userId='me',
                    id=thread_id
                ).execute(),
                is_write=True
            )

            return dict(result)

        except Exception as e:
            raise Exception(f"Failed to untrash thread: {e}")

    def get_rate_limit_status(self) -> Dict[str, Any]:
        return self.rate_limiter.get_status()

    def fetch_threads_batch(self, thread_ids: List[str]) -> List[Dict[str, Any]]:
        threads = []

        for thread_id in thread_ids:
            try:
                thread_data = self.get_thread(thread_id)
                threads.append(thread_data)

                time.sleep(0.1)

            except Exception as e:
                print(f"Failed to fetch thread {thread_id}: {e}")
                continue

        return threads

    def search_threads(self, query: str, max_results: int = 50) -> List[Dict[str, Any]]:
        try:
            thread_list = self.list_threads(
                max_results=max_results,
                query=query
            )

            thread_ids = [thread['id'] for thread in thread_list]
            return self.fetch_threads_batch(thread_ids)

        except Exception as e:
            raise Exception(f"Failed to search threads: {e}")

    # P2 Action Methods
    def archive_thread(self, thread_id: str) -> Dict[str, Any]:
        """Archive a thread by removing INBOX label"""
        try:
            result = self.modify_thread_labels(
                thread_id=thread_id,
                remove_label_ids=['INBOX']
            )
            return {'success': True, 'result': result}
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def apply_label(self, thread_id: str, label: str) -> Dict[str, Any]:
        """Apply a label to a thread"""
        try:
            result = self.modify_thread_labels(
                thread_id=thread_id,
                add_label_ids=[label]
            )
            return {'success': True, 'result': result}
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def remove_label(self, thread_id: str, label: str) -> Dict[str, Any]:
        """Remove a label from a thread"""
        try:
            result = self.modify_thread_labels(
                thread_id=thread_id,
                remove_label_ids=[label]
            )
            return {'success': True, 'result': result}
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def mark_thread_read(self, thread_id: str) -> Dict[str, Any]:
        """Mark a thread as read by removing UNREAD label"""
        try:
            result = self.modify_thread_labels(
                thread_id=thread_id,
                remove_label_ids=['UNREAD']
            )
            return {'success': True, 'result': result}
        except Exception as e:
            return {'success': False, 'error': str(e)}

    def mark_thread_unread(self, thread_id: str) -> Dict[str, Any]:
        """Mark a thread as unread by adding UNREAD label"""
        try:
            result = self.modify_thread_labels(
                thread_id=thread_id,
                add_label_ids=['UNREAD']
            )
            return {'success': True, 'result': result}
        except Exception as e:
            return {'success': False, 'error': str(e)}
