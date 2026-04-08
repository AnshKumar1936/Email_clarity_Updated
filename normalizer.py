import re
import html
import json
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
from email.utils import parsedate_to_datetime

try:
    from bs4 import BeautifulSoup
    BS4_AVAILABLE = True
except ImportError:
    BS4_AVAILABLE = False

class ThreadNormalizer:

    def __init__(self):
        self.signature_patterns = [
            r'--\s*\n.*?(?=\n\n|\Z)',
            r'Regards,.*?(?=\n\n|\Z)',
            r'Best,.*?(?=\n\n|\Z)',
            r'Thanks,.*?(?=\n\n|\Z)',
            r'Sincerely,.*?(?=\n\n|\Z)',
            r'Cheers,.*?(?=\n\n|\Z)',
        ]

        self.quoted_patterns = [
            r'On.*wrote:.*?(?=\n\n|\Z)',
            r'>.*?(?=\n\n|\Z)',
            r'From:.*?(?=\n\n|\Z)',
            r'-----Original Message-----.*?(?=\n\n|\Z)',
        ]

        self.forwarded_patterns = [
            r'Begin forwarded message:.*?(?=\n\n|\Z)',
            r'Forwarded message.*?(?=\n\n|\Z)',
        ]

    def normalize_thread(self, thread_data: Dict[str, Any]) -> Dict[str, Any]:
        messages = thread_data.get('messages', [])
        if not messages:
            return thread_data

        messages.sort(key=lambda m: m.get('internalDate', 0))

        normalized_messages = []
        attachment_metadata = []

        for message in messages:
            normalized_msg = self._normalize_message(message)
            normalized_messages.append(normalized_msg)

            msg_attachments = self._extract_attachment_metadata(message)
            attachment_metadata.extend(msg_attachments)

        thread_summary = self._create_thread_summary(normalized_messages)

        normalized_thread = {}
        normalized_thread.update(thread_data)
        normalized_thread['normalized_messages'] = normalized_messages
        normalized_thread['thread_summary'] = thread_summary
        normalized_thread['attachment_metadata_summary'] = {
            'attachment_count': len(attachment_metadata),
            'total_size_bytes': sum(a.get('size', 0) for a in attachment_metadata),
            'file_types': list(set(a.get('mime_type', '').split('/')[-1] for a in attachment_metadata if a.get('mime_type'))),
            'attachments': attachment_metadata[:10]
        }

        if 'thread_id' not in normalized_thread and 'id' in thread_data:
            normalized_thread['thread_id'] = thread_data['id']

        latest_message = normalized_messages[-1] if normalized_messages else None
        if latest_message:
            normalized_thread.update({
                'latest_sender': latest_message.get('sender_email', ''),
                'latest_message_timestamp': latest_message.get('date', ''),
                'subject': latest_message.get('subject', thread_data.get('snippet', '')),
                'participants': self._extract_participants(normalized_messages),
                'recipient_summary': self._create_recipient_summary(normalized_messages),
                'attachment_flag': len(attachment_metadata) > 0,
                'label_ids': thread_data.get('messages', [])[-1].get('labelIds', []) if messages else [],
                'unread_flag': 'UNREAD' in thread_data.get('messages', [])[-1].get('labelIds', []) if messages else False,
                'starred_flag': 'STARRED' in thread_data.get('messages', [])[-1].get('labelIds', []) if messages else False
            })

        return normalized_thread

    def _normalize_message(self, message: Dict[str, Any]) -> Dict[str, Any]:
        headers = message.get('payload', {}).get('headers', [])
        payload = message.get('payload', {})

        subject = self._get_header(headers, 'Subject')
        from_header = self._get_header(headers, 'From')
        to_header = self._get_header(headers, 'To')
        cc_header = self._get_header(headers, 'Cc')
        date_header = self._get_header(headers, 'Date')

        sender_name, sender_email = self._parse_email_address(from_header)

        recipients = self._parse_multiple_emails(to_header) + self._parse_multiple_emails(cc_header)

        parsed_date = self._parse_date(date_header) or datetime.fromtimestamp(int(message.get('internalDate', 0)) / 1000)

        content = self._extract_message_content(payload)

        cleaned_content = self._clean_message_content(content)

        return {
            'message_id': message.get('id', ''),
            'thread_id': message.get('threadId', ''),
            'subject': subject,
            'sender_name': sender_name,
            'sender_email': sender_email,
            'recipients': recipients,
            'date': parsed_date.isoformat() if parsed_date else '',
            'content': cleaned_content,
            'snippet': message.get('snippet', ''),
            'label_ids': message.get('labelIds', [])
        }

    def _get_header(self, headers: List[Dict[str, str]], name: str) -> str:
        try:
            for header in headers:
                if header.get('name') == name:
                    return header.get('value', '')
            return ''
        except Exception as e:
            print(f"Warning: Error extracting header {name}: {e}")
            return ''

    def _parse_email_address(self, email_string: str) -> Tuple[str, str]:
        if not email_string:
            return '', ''

        match = re.match(r'^(.*?)\s*<([^>]+)>$', email_string.strip())
        if match:
            name = match.group(1).strip().strip('"')
            email = match.group(2).strip()
            return name, email

        if '@' in email_string:
            return '', email_string.strip()

        return email_string.strip(), ''

    def _parse_multiple_emails(self, email_string: str) -> List[Dict[str, str]]:
        if not email_string:
            return []

        emails = []
        parts = email_string.split(',')

        for part in parts:
            name, email = self._parse_email_address(part)
            if email:
                emails.append({'name': name, 'email': email})

        return emails

    def _parse_date(self, date_string: str) -> Optional[datetime]:
        if not date_string:
            return None

        try:
            return parsedate_to_datetime(date_string)
        except:
            return None

    def _extract_message_content(self, payload: Dict[str, Any]) -> str:
        content = ""

        if payload.get('mimeType') == 'text/plain':
            data = payload.get('body', {}).get('data', '')
            if data:
                content = self._decode_base64(data)

        elif payload.get('mimeType') == 'text/html':
            data = payload.get('body', {}).get('data', '')
            if data:
                html_content = self._decode_base64(data)
                content = self._html_to_text(html_content)

        elif payload.get('mimeType', '').startswith('multipart/'):
            parts = payload.get('parts', [])
            for part in parts:
                part_content = self._extract_message_content(part)
                if part_content:
                    content += part_content + "\n"

        return content

    def _decode_base64(self, data: str) -> str:
        try:
            import base64
            padding = '=' * (-len(data) % 4)
            return base64.urlsafe_b64decode(data + padding).decode('utf-8', errors='ignore')
        except:
            return ""

    def _html_to_text(self, html_content: str) -> str:
        if not BS4_AVAILABLE:
            text = re.sub(r'<[^>]+>', '', html_content)
            return html.unescape(text)

        try:
            soup = BeautifulSoup(html_content, 'html.parser')

            for script in soup(["script", "style"]):
                script.decompose()

            text = soup.get_text()
            lines = (line.strip() for line in text.splitlines())
            chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
            text = ' '.join(chunk for chunk in chunks if chunk)

            return text
        except:
            text = re.sub(r'<[^>]+>', '', html_content)
            return html.unescape(text)

    def _clean_message_content(self, content: str) -> str:
        if not content:
            return ""

        cleaned = content

        for pattern in self.quoted_patterns:
            cleaned = re.sub(pattern, '', cleaned, flags=re.DOTALL | re.IGNORECASE)

        for pattern in self.forwarded_patterns:
            cleaned = re.sub(pattern, '', cleaned, flags=re.DOTALL | re.IGNORECASE)

        for pattern in self.signature_patterns:
            cleaned = re.sub(pattern, '', cleaned, flags=re.DOTALL | re.IGNORECASE)

        cleaned = re.sub(r'\n\s*\n\s*\n', '\n\n', cleaned)
        cleaned = re.sub(r'[ \t]+', ' ', cleaned)
        cleaned = cleaned.strip()

        return cleaned

    def _extract_attachment_metadata(self, message: Dict[str, Any]) -> List[Dict[str, Any]]:
        attachments = []
        payload = message.get('payload', {})

        def extract_parts(parts):
            for part in parts:
                if part.get('filename'):
                    attachment = {
                        'filename': part.get('filename', ''),
                        'mime_type': part.get('mimeType', ''),
                        'size': part.get('body', {}).get('size', 0),
                        'attachment_id': part.get('body', {}).get('attachmentId', ''),
                        'message_id': message.get('id', '')
                    }
                    attachments.append(attachment)

                if part.get('parts'):
                    extract_parts(part.get('parts', []))

        if payload.get('parts'):
            extract_parts(payload.get('parts', []))
        elif payload.get('filename'):
            attachment = {
                'filename': payload.get('filename', ''),
                'mime_type': payload.get('mimeType', ''),
                'size': payload.get('body', {}).get('size', 0),
                'attachment_id': payload.get('body', {}).get('attachmentId', ''),
                'message_id': message.get('id', '')
            }
            attachments.append(attachment)

        return attachments

    def _create_thread_summary(self, messages: List[Dict[str, Any]]) -> str:
        if not messages:
            return ""

        first_msg = messages[0]
        last_msg = messages[-1]

        summary_parts = []

        summary_parts.append(f"Thread with {len(messages)} messages")
        summary_parts.append(f"Started by {first_msg.get('sender_email', 'Unknown')}")
        summary_parts.append(f"Latest from {last_msg.get('sender_email', 'Unknown')}")

        subject = first_msg.get('subject', '')
        if subject and subject.lower() != 're: ' + subject.lower():
            summary_parts.append(f"Subject: {subject}")

        first_content = first_msg.get('content', '')
        if first_content:
            preview = first_content[:200] + "..." if len(first_content) > 200 else first_content
            summary_parts.append(f"First message: {preview}")

        return " | ".join(summary_parts)

    def _extract_participants(self, messages: List[Dict[str, Any]]) -> List[str]:
        participants = set()

        for message in messages:
            sender = message.get('sender_email', '')
            if sender:
                participants.add(sender)

            for recipient in message.get('recipients', []):
                email = recipient.get('email', '')
                if email:
                    participants.add(email)

        return sorted(list(participants))

    def _create_recipient_summary(self, messages: List[Dict[str, Any]]) -> str:
        participants = self._extract_participants(messages)

        if len(participants) <= 3:
            return ", ".join(participants)
        else:
            return f"{len(participants)} participants: {', '.join(participants[:3])}..."

    def is_material_change(self, old_thread: Dict[str, Any], new_thread: Dict[str, Any]) -> bool:
        old_labels = set(old_thread.get('label_ids', []))
        new_labels = set(new_thread.get('label_ids', []))

        old_msg_count = len(old_thread.get('normalized_messages', []))
        new_msg_count = len(new_thread.get('normalized_messages', []))
        if new_msg_count > old_msg_count:
            return True

        old_timestamp = old_thread.get('latest_message_timestamp', '')
        new_timestamp = new_thread.get('latest_message_timestamp', '')
        if old_timestamp != new_timestamp:
            return True

        if old_labels != new_labels:
            return True

        old_unread = old_thread.get('unread_flag', False)
        new_unread = new_thread.get('unread_flag', False)
        if old_unread != new_unread:
            return True

        old_starred = old_thread.get('starred_flag', False)
        new_starred = new_thread.get('starred_flag', False)
        if old_starred != new_starred:
            return True

        return False
