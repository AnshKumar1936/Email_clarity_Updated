#!/usr/bin/env python3
"""
Test script to verify D-015 integration clarity requirements.
"""

import sys
import os
from pathlib import Path

def test_readme_clarity():
    """Test that README clearly states what this repo is and is not"""
    print("🧪 Testing: README clarity about standalone nature...")
    
    readme_path = Path(__file__).parent / "README.md"
    
    if not readme_path.exists():
        print("❌ FAIL: README.md not found")
        return False
    
    with open(readme_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Check for clear standalone statements
    required_statements = [
        "standalone Gmail Manager",
        "NOT integrated with any external systems",
        "No Clarity T1-T4 Harness Integration",
        "No bootdocs or config.json",
        "No clarity_chat.py or MemoryStore",
        "No copilot or artifact system",
        "No T4 local search"
    ]
    
    missing_statements = []
    for statement in required_statements:
        if statement not in content:
            missing_statements.append(statement)
    
    if missing_statements:
        print(f"❌ FAIL: README missing required statements:")
        for stmt in missing_statements:
            print(f"  • {stmt}")
        return False
    
    # Check for integration documentation link
    if "INTEGRATION.md" not in content:
        print("❌ FAIL: README missing link to INTEGRATION.md")
        return False
    
    print("✅ PASS: README clearly states what this repo is and is not")
    return True

def test_integration_documentation_exists():
    """Test that INTEGRATION.md exists and contains required information"""
    print("🧪 Testing: Integration documentation exists...")
    
    integration_path = Path(__file__).parent / "INTEGRATION.md"
    
    if not integration_path.exists():
        print("❌ FAIL: INTEGRATION.md not found")
        return False
    
    with open(integration_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Check for required sections (more flexible matching)
    required_sections = [
        ("What This Repository IS", ["What This Repository **IS**", "What This Repository IS"]),
        ("What This Repository IS NOT", ["What This Repository **IS NOT**", "What This Repository IS NOT"]),
        ("Missing Integration Components", ["Missing Integration Components"]),
        ("Module Boundaries", ["Module Boundaries"]),
        ("Integration Points", ["Integration Points"]),
        ("Integration Requirements", ["Integration Requirements"])
    ]
    
    missing_sections = []
    for section_name, variations in required_sections:
        found = any(var in content for var in variations)
        if not found:
            missing_sections.append(section_name)
    
    if missing_sections:
        print(f"❌ FAIL: INTEGRATION.md missing required sections:")
        for section in missing_sections:
            print(f"  • {section}")
        return False
    
    # Check for specific missing components
    missing_components = [
        "bootdocs",
        "config.json", 
        "clarity_chat.py",
        "MemoryStore",
        "copilot",
        "artifact",
        "T4 local search"
    ]
    
    for component in missing_components:
        if component not in content:
            print(f"❌ FAIL: INTEGRATION.md missing mention of {component}")
            return False
    
    print("✅ PASS: INTEGRATION.md contains all required information")
    return True

def test_missing_components_confirmed():
    """Test that mentioned missing components are actually missing"""
    print("🧪 Testing: Confirmed missing components...")
    
    repo_root = Path(__file__).parent
    
    # Components that should be missing according to D-015
    should_be_missing = [
        "bootdocs",
        "config.json",
        "clarity_chat.py", 
        "MemoryStore",
        "copilot",
        "artifact",
        "T4"
    ]
    
    found_components = []
    for component in should_be_missing:
        # Search for files containing these names
        for file_path in repo_root.rglob("*"):
            if file_path.is_file() and component.lower() in file_path.name.lower():
                found_components.append(str(file_path.relative_to(repo_root)))
    
    if found_components:
        print(f"❌ FAIL: Found components that should be missing:")
        for comp in found_components:
            print(f"  • {comp}")
        return False
    
    print("✅ PASS: Confirmed missing components are actually missing")
    return True

def test_module_boundaries_clear():
    """Test that module boundaries are clearly documented"""
    print("🧪 Testing: Module boundaries clearly documented...")
    
    integration_path = Path(__file__).parent / "INTEGRATION.md"
    
    if not integration_path.exists():
        print("❌ FAIL: INTEGRATION.md not found")
        return False
    
    with open(integration_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Check for boundary documentation
    boundary_indicators = [
        "Module Boundaries",
        "Input/Output Interfaces", 
        "Data Flow",
        "External Dependencies",
        "Integration Points"
    ]
    
    missing_boundaries = []
    for indicator in boundary_indicators:
        if indicator not in content:
            missing_boundaries.append(indicator)
    
    if missing_boundaries:
        print(f"❌ FAIL: Module boundaries not clearly documented:")
        for boundary in missing_boundaries:
            print(f"  • {boundary}")
        return False
    
    print("✅ PASS: Module boundaries clearly documented")
    return True

def main():
    """Run all integration clarity tests"""
    print("🔍 Testing D-015 Integration Clarity")
    print("=" * 50)
    
    tests = [
        test_readme_clarity,
        test_integration_documentation_exists,
        test_missing_components_confirmed,
        test_module_boundaries_clear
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
        print("✅ All integration clarity requirements verified!")
        return 0
    else:
        print("❌ Some integration clarity tests failed!")
        return 1

if __name__ == "__main__":
    sys.exit(main())
