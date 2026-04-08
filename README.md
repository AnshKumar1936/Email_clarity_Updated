# Email Clarity - Gmail Manager

A standalone Gmail management system with intelligent triage and safe recommendations.

## Overview

Email Clarity provides safe, intelligent Gmail triage and management with deterministic protection policies and explainable AI recommendations. It follows a phased approach:

- **P1**: Gmail Triage Copilot - Read-only analysis and recommendations
- **P2**: Gmail Action Queue - Safe execution of approved actions  
- **P3**: Policy-Driven Inbox Automation - Narrow, low-risk automation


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

## Configuration

### Protected Classes
Automatically seeded on first run:
- **VIP Senders** - Important contacts never auto-trashed
- **Protected Domains** - Financial, legal, government domains
- **Protected Labels** - Important label categories
- **Sensitive Keywords** - Terms requiring manual review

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
1. **Credentials file not found**: Ensure `gmail_credentials.json` is in project directory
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
