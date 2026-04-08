import re
import json
from typing import Dict, Any, List, Tuple, Optional
from datetime import datetime, timedelta

from normalizer import ThreadNormalizer
from policies import GmailPolicies, ProtectionLevel

class ThreadClassifier:

    def __init__(self, policies: GmailPolicies):
        self.policies = policies
        self.normalizer = ThreadNormalizer()

        self.categories = {
            'important': {
                'keywords': ['urgent', 'important', 'asap', 'immediate', 'critical'],
                'sender_patterns': [r'.*@.*\.gov$', r'.*@.*\.edu$'],
                'subject_patterns': [r'urgent', r'important', r'critical'],
                'confidence_weight': 0.8
            },
            'newsletter': {
                'keywords': ['unsubscribe', 'newsletter', 'digest', 'weekly', 'monthly'],
                'sender_patterns': [r'.*newsletter@.*', r'.*digest@.*', r'.*noreply@.*'],
                'subject_patterns': [r'newsletter', r'digest', r'weekly'],
                'confidence_weight': 0.7
            },
            'cold_outreach': {
                'keywords': ['introduction', 'reaching out', 'nice to meet', 'new connection'],
                'sender_patterns': [r'.*@.*\.com$'],
                'subject_patterns': [r'introduction', r'reaching out', r'connection'],
                'confidence_weight': 0.6
            },
            'receipt': {
                'keywords': ['receipt', 'invoice', 'order confirmation', 'payment', 'transaction'],
                'sender_patterns': [r'.*receipt@.*', r'.*billing@.*', r'.*payment@.*'],
                'subject_patterns': [r'receipt', r'invoice', r'order', r'payment'],
                'confidence_weight': 0.8
            },
            'notification': {
                'keywords': ['notification', 'alert', 'update', 'reminder', 'notice'],
                'sender_patterns': [r'.*notification@.*', r'.*alert@.*', r'.*noreply@.*'],
                'subject_patterns': [r'notification', r'alert', r'update', r'reminder'],
                'confidence_weight': 0.6
            },
            'spam_like': {
                'keywords': ['free', 'winner', 'congratulations', 'limited time', 'act now'],
                'sender_patterns': [r'.*@.*\.xyz$', r'.*@.*\.info$'],
                'subject_patterns': [r'free', r'winner', r'congratulations', r'limited'],
                'confidence_weight': 0.7
            },
            'unknown': {
                'keywords': [],
                'sender_patterns': [],
                'subject_patterns': [],
                'confidence_weight': 0.3
            }
        }

        self.recommendations = {
            'important': 'keep',
            'newsletter': 'archive',
            'cold_outreach': 'manual_review',
            'receipt': 'keep',
            'notification': 'archive',
            'spam_like': 'trash',
            'unknown': 'manual_review'
        }

    def classify_thread(self, thread_data: Dict[str, Any]) -> Dict[str, Any]:
        is_protected, protection_type, protection_reason, protection_level = self.policies.check_protection(thread_data)

        is_protected_adjacent, adjacent_reason = self.policies.is_protected_adjacent(
            thread_data, '', 0.0
        )

        classification_result = self._perform_classification(thread_data)

        if is_protected:
            protected_status = 'protected'
            recommendation = 'keep'
            confidence = 1.0
            rationale = f"Protected by {protection_type} rule: {protection_reason}"

        elif is_protected_adjacent:
            protected_status = 'protected_adjacent'
            allowed_actions = self.policies.get_allowed_actions('protected_adjacent', protection_level)
            recommendation = self._choose_safe_action(classification_result['category'], allowed_actions)
            confidence = min(classification_result['confidence'], 0.7)
            rationale = f"Protected-adjacent: {adjacent_reason}. Original: {classification_result['rationale']}"

        else:
            protected_status = 'none'
            recommendation = classification_result['recommendation']
            confidence = classification_result['confidence']
            rationale = classification_result['rationale']

        if recommendation == 'trash':
            if not self.policies.should_trash_recommendation(protected_status, protection_level, confidence):
                recommendation = 'archive'
                rationale += " (Trash not allowed - downgraded to archive)"

        summary = self._generate_summary(thread_data, classification_result)

        return {
            'thread_id': thread_data.get('thread_id', ''),
            'classification': classification_result['category'],
            'recommendation': recommendation,
            'confidence': confidence,
            'rationale': rationale,
            'summary': summary,
            'protected_status': protected_status,
            'protected_reason': protection_reason if is_protected else adjacent_reason if is_protected_adjacent else '',
            'protection_level': protection_level if is_protected else '',
            'classification_details': classification_result.get('details', {}),
            'attachment_dependency': self._check_attachment_dependency(thread_data)
        }

    def _perform_classification(self, thread_data: Dict[str, Any]) -> Dict[str, Any]:
        scores = {}
        details = {}

        subject = thread_data.get('subject', '').lower()
        content = thread_data.get('thread_summary', '').lower()
        sender = thread_data.get('latest_sender', '').lower()
        participants = [p.lower() for p in thread_data.get('participants', [])]

        for category, config in self.categories.items():
            score = 0.0
            category_details = []

            for keyword in config['keywords']:
                if keyword in subject or keyword in content:
                    score += 0.3
                    category_details.append(f"Keyword '{keyword}' found")

            for pattern in config['sender_patterns']:
                if re.search(pattern, sender):
                    score += 0.4
                    category_details.append(f"Sender pattern '{pattern}' matched")

            for pattern in config['subject_patterns']:
                if re.search(pattern, subject):
                    score += 0.3
                    category_details.append(f"Subject pattern '{pattern}' matched")

            scores[category] = score * config['confidence_weight']
            details[category] = category_details

        best_category = max(scores, key=scores.get)
        best_score = scores[best_category]

        max_possible_score = max(config['confidence_weight'] for config in self.categories.values())
        confidence = min(best_score / max_possible_score, 1.0)

        rationale = f"Classified as {best_category} based on: " + "; ".join(details[best_category])

        recommendation = self.recommendations.get(best_category, 'manual_review')

        return {
            'category': best_category,
            'confidence': confidence,
            'recommendation': recommendation,
            'rationale': rationale,
            'details': {
                'scores': scores,
                'category_details': details
            }
        }

    def _choose_safe_action(self, category: str, allowed_actions: List[str]) -> str:
        action_preference = ['keep', 'archive', 'apply_label', 'remove_label', 'mark_read', 'trash']

        for action in action_preference:
            if action in allowed_actions:
                return action

        return 'keep'

    def _generate_summary(self, thread_data: Dict[str, Any], classification_result: Dict[str, Any]) -> str:
        subject = thread_data.get('subject', 'No subject')
        sender = thread_data.get('latest_sender', 'Unknown sender')
        participants = thread_data.get('participants', [])
        message_count = len(thread_data.get('normalized_messages', []))
        attachments = thread_data.get('attachment_metadata_summary', {})

        if isinstance(attachments, str):
            try:
                attachments = json.loads(attachments)
            except:
                attachments = {}

        attachment_count = attachments.get('attachment_count', 0)

        summary_parts = []

        summary_parts.append(f"Thread: {subject}")
        summary_parts.append(f"Latest from: {sender}")
        summary_parts.append(f"Messages: {message_count}")

        if len(participants) > 2:
            summary_parts.append(f"Participants: {len(participants)} people")
        elif len(participants) == 2:
            summary_parts.append(f"Conversation between 2 people")

        if attachment_count > 0:
            if isinstance(attachments, str):
                try:
                    attachments = json.loads(attachments)
                except:
                    attachments = {}

            file_types = attachments.get('file_types', [])
            summary_parts.append(f"Attachments: {attachment_count} ({', '.join(file_types[:3])})")

        category = classification_result['category']
        confidence = classification_result['confidence']
        summary_parts.append(f"Classified as: {category} (confidence: {confidence:.2f})")

        return " | ".join(summary_parts)

    def _check_attachment_dependency(self, thread_data: Dict[str, Any]) -> bool:
        attachments = thread_data.get('attachment_metadata_summary', {})

        if isinstance(attachments, str):
            try:
                attachments = json.loads(attachments)
            except:
                attachments = {}

        attachment_count = attachments.get('attachment_count', 0)

        if attachment_count == 0:
            return False

        content = thread_data.get('thread_summary', '').lower()
        subject = thread_data.get('subject', '').lower()

        attachment_references = [
            'attachment', 'attached', 'enclosed', 'see attached',
            'pdf', 'document', 'file', 'image', 'screenshot'
        ]

        for ref in attachment_references:
            if ref in content or ref in subject:
                return True

        important_docs = [
            'invoice', 'receipt', 'contract', 'agreement',
            'report', 'proposal', 'presentation'
        ]

        for doc in important_docs:
            if doc in content or doc in subject:
                return True

        return False

    def batch_classify_threads(self, threads_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        results = []

        for thread_data in threads_data:
            try:
                result = self.classify_thread(thread_data)
                results.append(result)
            except Exception as e:
                error_result = {
                    'thread_id': thread_data.get('thread_id', ''),
                    'classification': 'unknown',
                    'recommendation': 'manual_review',
                    'confidence': 0.0,
                    'rationale': f'Classification error: {str(e)}',
                    'summary': 'Error processing thread',
                    'protected_status': 'none',
                    'protected_reason': '',
                    'protection_level': '',
                    'classification_details': {'error': str(e)},
                    'attachment_dependency': False
                }
                results.append(error_result)

        return results

    def get_classification_stats(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not results:
            return {}

        total = len(results)
        stats = {
            'total_threads': total,
            'categories': {},
            'recommendations': {},
            'protection_stats': {
                'protected': 0,
                'protected_adjacent': 0,
                'none': 0
            },
            'confidence_distribution': {
                'high': 0,
                'medium': 0,
                'low': 0
            },
            'attachment_dependent': 0
        }

        for result in results:
            category = result.get('classification', 'unknown')
            stats['categories'][category] = stats['categories'].get(category, 0) + 1

            recommendation = result.get('recommendation', 'manual_review')
            stats['recommendations'][recommendation] = stats['recommendations'].get(recommendation, 0) + 1

            protected_status = result.get('protected_status', 'none')
            stats['protection_stats'][protected_status] += 1

            confidence = result.get('confidence', 0.0)
            if confidence > 0.8:
                stats['confidence_distribution']['high'] += 1
            elif confidence >= 0.5:
                stats['confidence_distribution']['medium'] += 1
            else:
                stats['confidence_distribution']['low'] += 1

            if result.get('attachment_dependency', False):
                stats['attachment_dependent'] += 1

        return stats
