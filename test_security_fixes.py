#!/usr/bin/env python3
"""
Test script to verify D-014 security fixes for protected email handling.
"""

import sys
import os
import tempfile
import sqlite3
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent))

from database import GmailDatabase
from commands import ApproveBatchCommand, OverrideProtectedCommand
import argparse

def test_batch_force_disabled():
    """Test that force flag is disabled for batch operations"""
    print("🧪 Testing: Batch force flag disabled...")
    
    # Create test database
    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp_db:
        db_path = tmp_db.name
    
    try:
        db = GmailDatabase(db_path)
        db.initialize_database()
        
        # Test ApproveBatchCommand with force flag
        cmd = ApproveBatchCommand(db)
        args = argparse.Namespace(
            category=None,
            confidence=None,
            limit=10,
            force=True  # This should be rejected
        )
        
        result = cmd.execute(args)
        
        if result.exit_code == 1 and "Force flag is not permitted" in result.response_text:
            print("✅ PASS: Batch force flag properly rejected")
            return True
        else:
            print(f"❌ FAIL: Batch force flag should be rejected. Got: {result.response_text}")
            return False
            
    finally:
        os.unlink(db_path)

def test_protected_items_blocked_in_batch():
    """Test that protected items are blocked in batch operations"""
    print("🧪 Testing: Protected items blocked in batch...")
    
    # Create test database with protected thread
    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp_db:
        db_path = tmp_db.name
    
    try:
        db = GmailDatabase(db_path)
        db.initialize_database()
        
        # Insert test thread
        with db.get_connection() as conn:
            conn.execute("""
                INSERT INTO threads (thread_id, subject, participants, latest_sender, 
                                 label_ids, unread_flag, starred_flag, attachment_flag)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, ("test_protected_123", "Test Protected Thread", '["test@example.com"]', 
                  "test@example.com", '["INBOX"]', 1, 0, 0))
            
            conn.execute("""
                INSERT INTO triage_results (thread_id, classification, recommendation, 
                                         confidence, protected_status, protected_reason)
                VALUES (?, ?, ?, ?, ?, ?)
            """, ("test_protected_123", "newsletter", "archive", 0.8, "protected", "Test protection"))
        
        # Test batch approval with protected thread
        cmd = ApproveBatchCommand(db)
        args = argparse.Namespace(
            category=None,
            confidence=None,
            limit=10,
            force=False
        )
        
        result = cmd.execute(args)
        
        if result.exit_code == 1 and "protected thread(s) found" in result.response_text:
            print("✅ PASS: Protected threads properly blocked in batch")
            return True
        else:
            print(f"❌ FAIL: Protected threads should be blocked. Got: {result.response_text}")
            return False
            
    finally:
        os.unlink(db_path)

def test_override_requires_confirmation():
    """Test that override requires typed confirmation"""
    print("🧪 Testing: Override requires typed confirmation...")
    
    # Create test database with protected thread
    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp_db:
        db_path = tmp_db.name
    
    try:
        db = GmailDatabase(db_path)
        db.initialize_database()
        
        # Insert test thread
        with db.get_connection() as conn:
            conn.execute("""
                INSERT INTO threads (thread_id, subject, participants, latest_sender, 
                                 label_ids, unread_flag, starred_flag, attachment_flag)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, ("test_protected_456", "Test Protected Thread", '["test@example.com"]', 
                  "test@example.com", '["INBOX"]', 1, 0, 0))
            
            conn.execute("""
                INSERT INTO triage_results (thread_id, classification, recommendation, 
                                         confidence, protected_status, protected_reason)
                VALUES (?, ?, ?, ?, ?, ?)
            """, ("test_protected_456", "important", "keep", 0.9, "protected", "Test protection"))
        
        # Test override without confirmation flag
        cmd = OverrideProtectedCommand(db)
        args = argparse.Namespace(
            thread_id="test_protected_456",
            action="archive",
            reason="Test reason",
            confirm=False
        )
        
        result = cmd.execute(args)
        
        if result.exit_code == 1 and "requires explicit confirmation" in result.response_text:
            print("✅ PASS: Override requires confirmation flag")
            return True
        else:
            print(f"❌ FAIL: Override should require confirmation. Got: {result.response_text}")
            return False
            
    finally:
        os.unlink(db_path)

def test_audit_table_created():
    """Test that protected override audit table is created"""
    print("🧪 Testing: Protected override audit table created...")
    
    # Create test database
    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as tmp_db:
        db_path = tmp_db.name
    
    try:
        db = GmailDatabase(db_path)
        db.initialize_database()
        
        # Check if audit table exists
        with db.get_connection() as conn:
            cursor = conn.execute("""
                SELECT name FROM sqlite_master 
                WHERE type='table' AND name='protected_override_audit'
            """)
            table_exists = cursor.fetchone() is not None
        
        if table_exists:
            print("✅ PASS: Protected override audit table created")
            return True
        else:
            print("❌ FAIL: Protected override audit table not found")
            return False
            
    finally:
        os.unlink(db_path)

def main():
    """Run all security tests"""
    print("🛡️  Testing D-014 Security Fixes")
    print("=" * 50)
    
    tests = [
        test_batch_force_disabled,
        test_protected_items_blocked_in_batch,
        test_override_requires_confirmation,
        test_audit_table_created
    ]
    
    passed = 0
    total = len(tests)
    
    for test in tests:
        try:
            if test():
                passed += 1
            print()
        except Exception as e:
            print(f"❌ FAIL: Test error: {e}")
            print()
    
    print("=" * 50)
    print(f"📊 Test Results: {passed}/{total} tests passed")
    
    if passed == total:
        print("✅ All security fixes verified!")
        return 0
    else:
        print("❌ Some security tests failed!")
        return 1

if __name__ == "__main__":
    sys.exit(main())
