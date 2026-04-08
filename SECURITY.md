# Security Guidelines

## 🔒 Sensitive Files - NEVER COMMIT

The following files contain sensitive information and must NEVER be committed to version control:

### OAuth Credentials
- `gmail_credentials.json` - Contains OAuth client secrets
- `token_*.json` - Contains personal access tokens

### Database Files
- `*.db`, `*.sqlite`, `*.sqlite3` - Contains personal email data
- `gmail.db` - Production database with emails and metadata

### Configuration Files
- `.env*` - Environment variables with secrets
- `config.json` - Configuration with sensitive data

## 🛡️ Before Pushing to GitHub

1. **Delete sensitive files:**
   ```bash
   rm gmail_credentials.json
   rm gmail.db
   rm token_*.json
   ```

2. **Verify .gitignore is working:**
   ```bash
   git status --ignored
   ```

3. **Use environment variables for production:**
   ```python
   # Instead of hardcoded credentials
   import os
   client_id = os.getenv('GMAIL_CLIENT_ID')
   ```

4. **Consider GitHub Secrets for production:**
   - OAuth credentials
   - API keys
   - Database connection strings

## ✅ Safe Sharing Checklist

- [ ] All sensitive files deleted
- [ ] .gitignore contains all sensitive patterns
- [ ] No hardcoded credentials in source code
- [ ] Environment variables used for secrets
- [ ] Database cleared of personal data
- [ ] Only documentation and source code committed

## 🔐 Production Deployment

For production deployment:
1. Use GitHub Secrets or equivalent
2. Never commit `.env` or credential files
3. Generate OAuth credentials per deployment
4. Use read-only database credentials in production

## 🚨 Incident Response

If sensitive data is accidentally committed:
1. Immediately create new OAuth credentials
2. Revoke all exposed tokens
3. Rotate all secrets
4. Force-push to remove sensitive data from history
5. Notify all stakeholders
