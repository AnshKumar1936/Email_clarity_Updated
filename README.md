# Email Clarity - Standalone Gmail Manager

**A standalone Gmail management system** with deterministic triage, safe action execution, and policy-driven automation.

## 🎯 What This IS

**Email Clarity is a completely standalone Gmail Manager** that provides:
- **Direct Gmail API Integration** via OAuth 2.0 authentication
- **Local SQLite Database** for email storage and audit trails  
- **Command-Line Interface** for all operations
- **Three-Phase Architecture**: P1 (Triage), P2 (Action Queue), P3 (Automation)
- **Security-First Design** with protected email handling and comprehensive audit logging
- **Self-Contained Operation** - No external dependencies beyond Gmail API

## 🚫 What This IS NOT

This repository is **NOT** integrated with any external Clarity systems:
- ❌ **No Clarity T1-T4 Harness Integration** - This is a standalone system
- ❌ **No bootdocs or config.json** - Uses command-line arguments and local files
- ❌ **No clarity_chat.py or MemoryStore** - No chat interface or memory system
- ❌ **No copilot or artifact system** - No AI integration or artifact management
- ❌ **No T4 local search** - No external search engine integration
- ❌ **No plugin architecture** - Monolithic design without extensions
- ❌ **No enterprise connectors** - Gmail API only

**This repository operates completely independently** and is designed as a standalone Gmail Manager with no external system dependencies.

## 🔧 Integration Status

**This is a purpose-built standalone Gmail Manager** with the following design decisions:

### Self-Contained Architecture
- ✅ **Independent Database**: Local SQLite with no external dependencies
- ✅ **Direct Gmail API**: OAuth 2.0 integration without middleware
- ✅ **Command-Line Only**: No web interface or external UI frameworks
- ✅ **Local Configuration**: File-based settings, no external config services

### No External System Integration
- ❌ **No Clarity Platform**: Not connected to any Clarity T1-T4 systems
- ❌ **No Shared Services**: No shared authentication, databases, or APIs
- ❌ **No Plugin System**: Monolithic design without extension points
- ❌ **No Enterprise Features**: No multi-tenant, SSO, or enterprise integrations

### Integration Path (If Needed)
To integrate with external systems, you would need to:
1. **Database Layer**: Replace SQLite with your preferred database
2. **Authentication**: Adapt OAuth flow to your identity system
3. **API Layer**: Add REST/GraphQL endpoints for web integration
4. **Configuration**: Implement your configuration management system

## 🎯 Overview

Email Clarity provides safe, deterministic Gmail management with rule-based protection policies and comprehensive audit trails. It follows a three-phase approach:

- **📧 P1**: Gmail Triage Copilot - Read-only analysis and recommendations
- **⚡ P2**: Gmail Action Queue - Safe execution of approved actions  
- **🤖 P3**: Policy-Driven Inbox Automation - Narrow, low-risk automation

## 🚀 System Status: **DEVELOPMENT PROTOTYPE**

⚠️ **P1**: Prototype stage - basic triage functionality  
⚠️ **P2**: Experimental - execution fixes needed  
⚠️ **P3**: Experimental - automation features disabled by default  
⚠️ **Testing**: Comprehensive test suite needs validation  

**Not production ready until all acceptance tests pass**  

## 📋 Quick Start

**Prerequisites**: Python 3.8+

1. **Install Dependencies**
```bash
pip install -r requirements.txt
```

2. **Authenticate with Gmail**
```bash
python main.py auth --modify
```

3. **Fetch and Triage Emails**
```bash
python main.py fetch main --max-threads 50
python main.py triage --max-threads 25
python main.py review --limit 20
```

4. **Execute Actions (P2)**
```bash
python main.py approve --thread-id THREAD_ID --action archive
python main.py execute --dry-run
python main.py execute
```

## 🤖 P3 Automation Status

**P3 automation is currently frozen** until P1 and P2 are stable and trusted.

### Current Status:
- ❌ **P1 (Triage)**: Needs stability verification
- ❌ **P2 (Action Queue)**: Needs testing and validation
- ❌ **P3 (Automation)**: Frozen for safety

### To Enable P3 (when ready):
```bash
export ENABLE_P3_AUTOMATION=true
python main.py automation --help
```

⚠️ **Do not run automation against real Gmail until P1/P2 are proven stable.**

**P3 automation is currently frozen** until P1 and P2 are stable and trusted.

### Current Status:
- ❌ **P1 (Triage)**: Needs stability verification
- ❌ **P2 (Action Queue)**: Needs testing and validation
- ❌ **P3 (Automation)**: Frozen for safety

### To Enable P3 (when ready):
```bash
export ENABLE_P3_AUTOMATION=true
python main.py automation --help
```

⚠️ **Do not run automation against real Gmail until P1/P2 are proven stable.**

## �� System Status: **DEVELOPMENT PROTOTYPE**

⚠️ **P1**: Prototype stage - basic triage functionality  
⚠️ **P2**: Experimental - execution fixes needed  
⚠️ **P3**: Experimental - automation features disabled by default  
⚠️ **Testing**: Comprehensive test suite needs validation


## Installation

1. Clone or download the Email Clarity project
2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Set up Gmail API credentials:
   - Go to [Google Cloud Console](https://console.cloud.google.com/)
   - Create a new project or select existing one
   - Enable Gmail API
   - Create OAuth 2.0 credentials for "Desktop application"
   - Download the client configuration JSON file
   - Save it to `~/.email_clarity/gmail_credentials.json`

## Architecture

### Core Components
1. **Database Layer** (`database.py`) - SQLite with migration-safe schema
2. **Authentication** (`auth.py`) - OAuth 2.0 flow with secure token storage
3. **Gmail Connector** (`connector.py`) - Rate-limited Gmail API access
4. **Thread Normalizer** (`normalizer.py`) - HTML-to-text conversion and content cleaning
5. **Protection Policies** (`policies.py`) - Deterministic protection rules
6. **Classifier** (`classifier.py`) - Thread categorization and recommendations

### Data Model
- **Threads Table** - Gmail thread metadata and normalized content
- **Triage Results Table** - Classification and recommendations with confidence scores
- **Protected Classes Table** - Sender, domain, label, keyword rules
- **Action Queue Table** - Pending and executed actions (P2 foundation)
- **Automation Rules Table** - Policy-driven automation rules (P3 foundation)
- **Daily Digests Table** - HTML digest reports and execution statistics
- **Automation Log Table** - Complete audit trail for all automated actions

## 📧 Phase 1: Gmail Triage Copilot

**Status**: ⚠️ **PROTOTYPE**

Basic email analysis and recommendations with zero mailbox mutation. Core functionality implemented but needs testing and refinement.

### Features
- **Safe Fetch**: Read-only Gmail API access with rate limiting
- **Thread Classification**: Deterministic categorization using keyword/pattern matching (newsletter, important, etc.)
- **Protection Policies**: Deterministic rules for critical senders
- **Review Interface**: Manual inspection and approval workflow
- **Evidence Inspection**: Full thread data and classification details


## ⚡ Phase 2: Gmail Action Queue

**Status**: ⚠️ **EXPERIMENTAL**

Action execution framework implemented but requires fixes and validation before production use. Safety mechanisms in place but need testing.

### Features
- **Action Approval**: Individual and batch approval workflows
- **Material Change Detection**: Prevents execution of recently modified threads
- **Trustworthy Previews**: Exact change visualization before execution
- **Protected Overrides**: Auditable override of protection rules
- **Rollback Support**: Reversible actions within Gmail limits
- **Duplicate Prevention**: Unique operation IDs prevent duplicate actions


## 🤖 Phase 3: Policy-Driven Inbox Automation

**Status**: ⚠️ **EXPERIMENTAL**

Automation framework implemented but features are in development and require extensive testing. Guardrails in place but need validation.

### Features
- **Rule Management**: Create, enable, disable automation rules
- **Safety Guardrails**: Never automate critical senders or categories
- **Daily Digests**: Beautiful HTML reports with execution statistics
- **Exception Reporting**: Comprehensive detection of edge cases
- **Immediate Disable**: Rules can be disabled instantly
- **Audit Logging**: Complete trail of all automated actions


## 🧪 Testing

### Run All Tests
```bash
python -m pytest tests.py -v
```

### Quick Test Commands
See `test_commands.txt` for comprehensive testing commands.

## 🛡️ Safety & Security

### Protection Guarantees
- **Never automates** critical senders (family, banking, legal, medical)
- **Material Change Detection** prevents execution of recently modified threads
- **Rollback Support** for all actions within Gmail's 30-day trash limit
- **Complete Audit Trail** with operation IDs and timestamps
- **Immediate Disable** capability for all automation rules

### Data Privacy
- **Local Storage**: All data stored in local SQLite database
- **No Cloud Services**: No external data processing or storage
- **OAuth 2.0**: Secure Gmail API authentication
- **Read-First**: All operations start with read-only analysis

## 📊 System Requirements

- **Python 3.8+** (required)
- **Gmail Account** with API access
- **OAuth 2.0 Credentials** from Google Cloud Console
- **Local Storage**: ~50MB for database and logs

## 🔧 Development

### Integration Status
**This is a standalone Gmail Manager** with no external system integration.

See [INTEGRATION.md](INTEGRATION.md) for detailed documentation on:
- What this repository is and is not
- Module boundaries and interfaces
- Potential integration approaches
- Required changes for external system integration

### Project Structure
```
Email Clarity/
├── main.py              # CLI entry point
├── database.py           # SQLite database layer
├── auth.py              # Gmail OAuth authentication
├── connector.py         # Gmail API connector
├── normalizer.py        # Thread content normalization
├── policies.py          # Protection policies
├── classifier.py        # Thread classification
├── automation.py        # P3 automation engine
├── commands.py          # CLI command implementations
├── tests.py             # Comprehensive test suite
├── requirements.txt     # Python dependencies
├── test_commands.txt   # Quick test reference
└── README.md           # This file
```

### Database Schema
- **Version 1**: P1 + P2 tables (threads, triage, actions, feedback)
- **Version 2**: P3 tables (automation rules, logs, digests)
- **Automatic Migration**: Seamless upgrade between versions

## 🚀 Release Information

### Version: 0.1.0 - Development Prototype

**⚠️ Development Status**
- P1: Gmail Triage Copilot - Prototype stage
- P2: Gmail Action Queue - Experimental, needs fixes
- P3: Policy-Driven Automation - Experimental, in development

**🎯 Implementation Status**
- P1: Basic triage functionality implemented
- P2: Framework complete, execution needs validation
- P3: Automation engine implemented, requires extensive testing

**📊 Testing Status**
- Comprehensive test suite available
- Tests need validation and fixes
- Safety mechanisms require thorough testing

## 📄 License

This project is provided as-is for educational and personal use. Please review the Gmail API terms of service before deployment.

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Add tests for new functionality
4. Ensure all tests pass
5. Submit a pull request

---

**Email Clarity** - Transform Gmail from manual chaos to intelligent automation while maintaining complete safety and control.

### Fetch Defaults
- **Label**: INBOX
- **Date Range**: Last 14 days
- **Maximum Threads**: 100 (first run)
- **Rate Limiting**: Gmail API quotas respected

### Classification Categories
- **important** - Urgent, high-priority communications
- **newsletter** - Marketing and subscription content
- **cold_outreach** - Unsolicited business communications
- **receipt** - Purchase confirmations and invoices
- **notification** - System and service notifications
- **spam_like** - Low-confidence spam indicators
- **unknown** - Unclassified content


## Project Structure

```
Email Clarity/
├── main.py              # Main application entry point
├── database.py          # SQLite database and schema
├── auth.py              # OAuth authentication and token management
├── connector.py         # Gmail API with rate limiting
├── policies.py          # Protection policies and rules
├── normalizer.py        # Thread content normalization
├── classifier.py        # Thread classification and recommendations
├── commands.py          # CLI command implementations
├── requirements.txt     # Python dependencies
├── tests.py            # Test suite
├── SECURITY.md          # Security guidelines
└── README.md           # This documentation
```


## Security

### Token Storage
- **Encrypted File** (default) - Local encryption with generated keys
- **Keychain** - System keychain when available
- **Plaintext** - Fallback with clear warning

### API Scopes
- **P1**: Read-only Gmail access with user profile
- **P2**: Modify permissions for label changes and trash
- **P3**: Full Gmail access for automation

### Data Privacy
- All data stored locally in SQLite database
- No telemetry or data collection
- Full user control over email data

## Troubleshooting

### Authentication Issues
1. **Credentials file not found**: Ensure `gmail_credentials.json` is in `~/.email_clarity/` directory
2. **Invalid scopes**: Re-authenticate with correct scopes
3. **Token expired**: Run `python main.py health` to check token status

### Rate Limiting
1. **Quota exceeded**: Wait for quota reset (typically 100 seconds)
2. **Too many requests**: Built-in rate limiting prevents this
3. **Backoff failures**: Check network connectivity

### Classification Issues
1. **Low confidence**: Check thread content and attachments
2. **Wrong classification**: Review protection rules and keywords
3. **Missing recommendations**: Ensure policies are properly configured


### Development Guidelines
- Follow existing code style and patterns
- Add comprehensive tests for new features
- Update documentation for API changes
- Ensure all safety rules are maintained
- Test protection rules thoroughly

## License

This project is provided as-is for organizational use only.
