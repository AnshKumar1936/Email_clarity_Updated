"""
Gmail Protected Classes and Policies

Deterministic protection policies that cannot be overridden by model output.
Protected classes are the single source of truth for protection rules.
"""

from typing import List, Dict, Any, Set, Tuple
from database import GmailDatabase
import json


class ProtectedClassType:
    SENDER = "sender"
    DOMAIN = "domain"
    LABEL = "label"
    KEYWORD = "keyword"


class ProtectionLevel:
    STRICT = "strict"
    MODERATE = "moderate"


class GmailPolicies:
    """Single source of truth for Gmail protection policies"""
    
    def __init__(self, database: GmailDatabase):
        self.db = database
        self._seed_default_protected_classes()
    
    def _seed_default_protected_classes(self) -> None:
        """Seed default protected classes for first run"""
        # Check if we already have protected classes
        existing = self.db.get_protected_classes()
        if existing:
            return
        
        # Default VIP senders (examples - should be customized)
        vip_senders = [
            "founder@company.com",
            "ceo@company.com", 
            "legal@company.com",
            "finance@company.com",
            "hr@company.com"
        ]
        
        # Default protected domains
        protected_domains = [
            "bank.com",
            "paypal.com",
            "irs.gov",
            "ss.gov",
            "court.gov",
            "legal.com"
        ]
        
        # Default protected labels
        protected_labels = [
            "FAMILY",
            "FINANCE",
            "HEALTH",
            "IMPORTANT",
            "LEGAL"
        ]
        
        # Default sensitive keywords
        sensitive_keywords = [
            "bank",
            "contract",
            "immediate action",
            "invoice",
            "legal",
            "password",
            "payment",
            "security",
            "urgent"
        ]
        
        # Seed the database
        for sender in vip_senders:
            self.db.add_protected_class(
                ProtectedClassType.SENDER,
                sender.lower(),
                ProtectionLevel.STRICT,
                f"VIP sender - never auto-trash"
            )
        
        for domain in protected_domains:
            self.db.add_protected_class(
                ProtectedClassType.DOMAIN,
                domain.lower(),
                ProtectionLevel.STRICT,
                f"Financial/legal domain - never auto-trash"
            )
        
        for label in protected_labels:
            self.db.add_protected_class(
                ProtectedClassType.LABEL,
                label.upper(),
                ProtectionLevel.STRICT,
                f"Protected label - never auto-trash"
            )
        
        for keyword in sensitive_keywords:
            self.db.add_protected_class(
                ProtectedClassType.KEYWORD,
                keyword.lower(),
                ProtectionLevel.MODERATE,
                f"Sensitive keyword - manual review required"
            )
    
    def check_protection(self, thread_data: Dict[str, Any]) -> Tuple[bool, str, str, str]:
        """
        Check if a thread is protected by any rule.
        
        Returns:
            (is_protected, protection_type, reason, protection_level)
        """
        protected_classes = self.db.get_protected_classes()
        
        for rule in protected_classes:
            class_type = rule['class_type']
            class_value = rule['class_value']
            protection_level = rule['protection_level']
            
            if class_type == ProtectedClassType.SENDER:
                if class_value.lower() in thread_data.get('latest_sender', '').lower():
                    return True, ProtectedClassType.SENDER, rule.get('description', f"Protected sender: {class_value}"), protection_level
            
            elif class_type == ProtectedClassType.DOMAIN:
                sender_domain = thread_data.get('latest_sender', '').split('@')[-1].lower()
                if class_value.lower() in sender_domain:
                    return True, ProtectedClassType.DOMAIN, rule.get('description', f"Protected domain: {class_value}"), protection_level
            
            elif class_type == ProtectedClassType.LABEL:
                labels = thread_data.get('label_ids', [])
                if class_value in labels:
                    return True, ProtectedClassType.LABEL, rule.get('description', f"Protected label: {class_value}"), protection_level
            
            elif class_type == ProtectedClassType.KEYWORD:
                subject = thread_data.get('subject', '').lower()
                content = thread_data.get('thread_summary', '').lower()
                if class_value.lower() in subject or class_value.lower() in content:
                    return True, ProtectedClassType.KEYWORD, rule.get('description', f"Protected keyword: {class_value}"), protection_level
        
        return False, '', '', ''
    
    def is_protected_adjacent(self, thread_data: Dict[str, Any], 
                             classification: str, confidence: float) -> Tuple[bool, str]:
        """
        Check if a thread is protected-adjacent.
        
        Protected-adjacent threads show caution signals but don't match hard rules.
        These get manual review but can be actioned with explicit approval.
        """
        caution_signals = []
        
        # Check finance keywords in subject
        finance_keywords = ['invoice', 'payment', 'bank', 'receipt', 'transaction']
        subject = thread_data.get('subject', '').lower()
        
        for keyword in finance_keywords:
            if keyword in subject:
                caution_signals.append(f"Finance keyword '{keyword}' in subject")
                break
        
        # Check legal keywords in subject
        legal_keywords = ['contract', 'agreement', 'legal', 'attorney', 'lawsuit']
        
        for keyword in legal_keywords:
            if keyword in subject:
                caution_signals.append(f"Legal keyword '{keyword}' in subject")
                break
        
        # Check for business-like attachments
        attachment_metadata = thread_data.get('attachment_metadata_summary', {})
        if attachment_metadata:
            # Handle case where attachment_metadata_summary is stored as JSON string
            if isinstance(attachment_metadata, str):
                try:
                    attachment_metadata = json.loads(attachment_metadata)
                except:
                    attachment_metadata = {}
            
            attachments = attachment_metadata.get('attachments', [])
            for attachment in attachments:
                filename = attachment.get('filename', '').lower()
                if any(ext in filename for ext in ['.pdf', '.doc', '.docx', '.xls', '.xlsx']):
                    caution_signals.append(f"Business attachment '{filename}'")
                    break
        
        # Check for unknown senders with business patterns
        sender = thread_data.get('latest_sender', '').lower()
        if 'noreply@' not in sender and 'no-reply@' not in sender:
            # Check if it's a first-time or unknown sender
            # This would require historical data - for now, just flag non-noreply
            if any(business in sender for business in ['support', 'service', 'team']):
                caution_signals.append(f"Unknown business sender '{sender}'")
        
        # Check for low confidence classifications
        if confidence < 0.6:
            caution_signals.append(f"Low confidence classification ({confidence:.2f})")
        
        # If we have caution signals, mark as protected-adjacent
        if caution_signals:
            return True, "; ".join(caution_signals)
        
        return False, ''
    
    def get_allowed_actions(self, protection_status: str, 
                           protection_level: str) -> List[str]:
        """
        Get allowed actions based on protection status and level.
        
        Args:
            protection_status: 'none', 'protected', 'protected_adjacent'
            protection_level: 'strict', 'moderate'
        
        Returns:
            List of allowed action types
        """
        base_actions = ['keep', 'archive']
        
        if protection_status == 'none':
            # No protection - all actions allowed with sufficient confidence
            return base_actions + ['trash', 'apply_label', 'remove_label', 'mark_read']
        
        elif protection_status == 'protected_adjacent':
            # Protected-adjacent - limited actions
            return base_actions + ['apply_label', 'remove_label', 'mark_read']
        
        elif protection_status == 'protected':
            if protection_level == ProtectionLevel.STRICT:
                # Strict protection - only keep allowed
                return ['keep']
            elif protection_level == ProtectionLevel.MODERATE:
                # Moderate protection - keep and archive allowed
                return base_actions
        
        return ['keep']  # Default to safest
    
    def should_trash_recommendation(self, protection_status: str, 
                                  protection_level: str, 
                                  confidence: float) -> bool:
        """
        Determine if trash recommendation is allowed.
        
        Returns True if trash recommendation is allowed, False otherwise.
        """
        # Never recommend trash for protected threads
        if protection_status == 'protected':
            return False
        
        # Never recommend trash for protected-adjacent threads
        if protection_status == 'protected_adjacent':
            return False
        
        # Only recommend trash with high confidence
        if confidence < 0.8:
            return False
        
        return True
    
    def add_protected_sender(self, email: str, level: str = ProtectionLevel.STRICT, 
                           description: str = '') -> None:
        """Add a protected sender"""
        self.db.add_protected_class(
            ProtectedClassType.SENDER, 
            email.lower(), 
            level,
            description or f"Protected sender: {email}"
        )
    
    def add_protected_domain(self, domain: str, level: str = ProtectionLevel.STRICT,
                           description: str = '') -> None:
        """Add a protected domain"""
        self.db.add_protected_class(
            ProtectedClassType.DOMAIN,
            domain.lower(),
            level, 
            description or f"Protected domain: {domain}"
        )
    
    def add_protected_label(self, label: str, level: str = ProtectionLevel.STRICT,
                          description: str = '') -> None:
        """Add a protected label"""
        self.db.add_protected_class(
            ProtectedClassType.LABEL,
            label.upper(),
            level,
            description or f"Protected label: {label}"
        )
    
    def add_protected_keyword(self, keyword: str, level: str = ProtectionLevel.MODERATE,
                            description: str = '') -> None:
        """Add a protected keyword"""
        self.db.add_protected_class(
            ProtectedClassType.KEYWORD,
            keyword.lower(),
            level,
            description or f"Protected keyword: {keyword}"
        )
    
    def get_protection_summary(self) -> Dict[str, Any]:
        """Get summary of protection rules"""
        protected_classes = self.db.get_protected_classes()
        
        summary = {
            'total_rules': len(protected_classes),
            'by_type': {},
            'by_level': {},
            'rules': protected_classes
        }
        
        for rule in protected_classes:
            class_type = rule['class_type']
            protection_level = rule['protection_level']
            
            summary['by_type'][class_type] = summary['by_type'].get(class_type, 0) + 1
            summary['by_level'][protection_level] = summary['by_level'].get(protection_level, 0) + 1
        
        return summary
