import os
import json
import time
import webbrowser
from pathlib import Path
from typing import Optional, Dict, Any, Tuple
from datetime import datetime, timedelta

try:
    from google_auth_oauthlib.flow import Flow
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    GOOGLE_AVAILABLE = True
except ImportError:
    GOOGLE_AVAILABLE = False

from database import GmailDatabase

class GmailAuthError(Exception):
    pass

class GmailOAuth:

    READ_ONLY_SCOPES = [
        'https://www.googleapis.com/auth/gmail.readonly',
        'https://www.googleapis.com/auth/userinfo.email',
        'https://www.googleapis.com/auth/userinfo.profile',
        'openid'
    ]

    MODIFY_SCOPES = [
        'https://www.googleapis.com/auth/gmail.modify'
    ]

    def __init__(self, database: GmailDatabase, credentials_path: Optional[str] = None):
        if not GOOGLE_AVAILABLE:
            raise GmailAuthError(
                "Google libraries not installed. Install with: pip install google-api-python-client google-auth-oauthlib"
            )

        self.db = database
        self.credentials_path = credentials_path or self._get_default_credentials_path()
        self.client_config = self._get_client_config()

    def _get_app_dir(self) -> Path:
        """Get the application directory for Email Clarity."""
        app_dir = Path.home() / '.email_clarity'
        app_dir.mkdir(parents=True, exist_ok=True)
        return app_dir

    def _get_default_credentials_path(self) -> Path:
        return self._get_app_dir() / 'gmail_credentials.json'

    def _get_token_storage_path(self, account_email: str) -> Path:
        safe = account_email.replace('@', '_at_')
        return self._get_app_dir() / f'token_{safe}.json'

    def _get_client_config(self) -> Dict[str, Any]:
        config_path = Path(self.credentials_path)

        if not config_path.exists():
            raise GmailAuthError(
                f"Gmail credentials file not found at {config_path}. "
                f"Please download client configuration from Google Cloud Console and place it at this location. "
                f"Application directory: {config_path.parent}"
            )

        try:
            with open(config_path, 'r') as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            raise GmailAuthError(f"Invalid credentials file: {e}")

    def authenticate_user(self, scopes: Optional[list] = None) -> Dict[str, Any]:
        scopes = scopes or self.READ_ONLY_SCOPES

        try:
            flow = Flow.from_client_config(
                self.client_config,
                scopes=scopes,
                redirect_uri='http://localhost:8081/oauth/callback'
            )

            auth_url, state = flow.authorization_url(
                access_type='offline',
                include_granted_scopes='true',
                prompt='consent'
            )

            print(f"\n=== Gmail Authentication ===")
            print(f"Please visit this URL to authorize Gmail access:")
            print(f"\n{auth_url}\n")
            print(f"After authorization, you'll be redirected to localhost.")
            print(f"The application will capture the authorization code automatically.\n")

            try:
                webbrowser.open(auth_url)
                print("Browser opened automatically. If it doesn't open, please copy the URL above.")
            except:
                print("Could not open browser automatically. Please copy the URL above.")

            import http.server
            import socketserver
            import urllib.parse

            class CallbackHandler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    parsed_url = urllib.parse.urlparse(self.path)
                    query_params = urllib.parse.parse_qs(parsed_url.query)

                    if 'code' in query_params:
                        self.server.auth_code = query_params['code'][0]
                        self.server.state = query_params.get('state', [None])[0]

                        self.send_response(200)
                        self.send_header('Content-type', 'text/html')
                        self.end_headers()
                    else:
                        self.send_response(400)
                        self.send_header('Content-type', 'text/html')
                        self.end_headers()

                def log_message(self, format, *args):
                    pass

            with socketserver.TCPServer(("localhost", 8081), CallbackHandler) as httpd:
                httpd.auth_code = None
                httpd.state = None
                httpd.timeout = 300

                print("Waiting for authorization callback...")
                print("Press Ctrl+C to cancel.")

                while httpd.auth_code is None:
                    httpd.handle_request()

                flow.fetch_token(code=httpd.auth_code)

                credentials = flow.credentials

                service = build('gmail', 'v1', credentials=credentials)
                user_info = service.users().getProfile(userId='me').execute()

                account_email = user_info['emailAddress']

                token_data = {
                    'access_token': credentials.token,
                    'refresh_token': credentials.refresh_token,
                    'expires_at': (datetime.utcnow() + timedelta(seconds=3600)).isoformat(),
                    'scope': ' '.join(scopes)
                }

                storage_method = self._determine_storage_method()
                self.db.save_oauth_token(account_email, token_data, storage_method)

                self._save_token_to_file(account_email, credentials)

                return {
                    'success': True,
                    'account_email': account_email,
                    'storage_method': storage_method,
                    'scopes': scopes,
                    'expires_at': token_data['expires_at']
                }

        except Exception as e:
            raise GmailAuthError(f"Authentication failed: {e}")

    def _determine_storage_method(self) -> str:
        # Prioritize encrypted file storage (most reliable)
        try:
            from cryptography.fernet import Fernet
            return 'encrypted_file'
        except ImportError:
            pass

        # Fallback to keychain if available
        try:
            import keyring
            keyring.get_password('test', 'test')
            return 'keychain'
        except (ImportError, Exception):
            pass

        print("WARNING: Using plaintext token storage. Install 'cryptography' package for encrypted storage.")
        return 'plaintext'

    def _save_token_to_file(self, account_email: str, credentials: Credentials) -> None:
        token_path = self._get_token_storage_path(account_email)

        token_data = {
            'token': credentials.token,
            'refresh_token': credentials.refresh_token,
            'token_uri': credentials.token_uri,
            'client_id': credentials.client_id,
            'client_secret': credentials.client_secret,
            'scopes': credentials.scopes,
            'expiry': credentials.expiry.isoformat() if credentials.expiry else None
        }

        token_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Check if we should encrypt the token
        storage_method = self._determine_storage_method()
        if storage_method == 'encrypted_file':
            self._save_encrypted_token(token_path, token_data)
        else:
            # Plaintext fallback
            with open(token_path, 'w') as f:
                json.dump(token_data, f, indent=2)

    def _save_encrypted_token(self, token_path: Path, token_data: Dict[str, Any]) -> None:
        """Save token data with encryption"""
        try:
            from cryptography.fernet import Fernet
            import base64
            
            # Generate or load encryption key
            key_path = Path.home() / '.email_clarity' / '.encryption_key'
            key_path.parent.mkdir(parents=True, exist_ok=True)
            if key_path.exists():
                with open(key_path, 'rb') as f:
                    key = f.read()
            else:
                key = Fernet.generate_key()
                with open(key_path, 'wb') as f:
                    f.write(key)
                # Set file permissions (Windows compatible)
                try:
                    import os
                    os.chmod(key_path, 0o600)
                except:
                    pass
            
            # Encrypt and save
            fernet = Fernet(key)
            token_json = json.dumps(token_data)
            encrypted_data = fernet.encrypt(token_json.encode())
            
            with open(token_path, 'wb') as f:
                f.write(encrypted_data)
                
        except Exception as e:
            print(f"Warning: Failed to encrypt token, falling back to plaintext: {e}")
            with open(token_path, 'w') as f:
                json.dump(token_data, f, indent=2)

    def get_credentials(self, account_email: str) -> Optional[Credentials]:
        token_data = self.db.get_oauth_token(account_email)

        if token_data:
            client_config = self.client_config
            if 'web' in client_config:
                client_id = client_config['web']['client_id']
                client_secret = client_config['web']['client_secret']
            elif 'installed' in client_config:
                client_id = client_config['installed']['client_id']
                client_secret = client_config['installed']['client_secret']
            else:
                client_id = client_config.get('client_id')
                client_secret = client_config.get('client_secret')

            credentials = Credentials(
                token=token_data['access_token'],
                refresh_token=token_data['refresh_token'],
                token_uri='https://oauth2.googleapis.com/token',
                client_id=client_id,
                client_secret=client_secret,
                scopes=token_data['scope'].split()
            )

            if credentials.expired:
                if self._refresh_token(credentials):
                    self._update_stored_token(account_email, credentials)
                    return credentials
                else:
                    print(f"Token refresh failed for {account_email}. Please re-authenticate.")
                    return None

            return credentials

        return self._load_token_from_file(account_email)

    def _load_token_from_file(self, account_email: str) -> Optional[Credentials]:
        token_path = self._get_token_storage_path(account_email)

        if not token_path.exists():
            return None

        try:
            # Check if token is encrypted
            storage_method = self._determine_storage_method()
            if storage_method == 'encrypted_file':
                token_data = self._load_encrypted_token(token_path)
            else:
                # Load plaintext token
                with open(token_path, 'r') as f:
                    token_data = json.load(f)

            if not token_data:
                return None

            credentials = Credentials(
                token=token_data['token'],
                refresh_token=token_data['refresh_token'],
                token_uri=token_data['token_uri'],
                client_id=token_data['client_id'],
                client_secret=token_data['client_secret'],
                scopes=token_data['scopes']
            )

            if token_data.get('expiry'):
                credentials.expiry = datetime.fromisoformat(token_data['expiry'].replace('Z', '+00:00'))

            if credentials.expired:
                if self._refresh_token(credentials):
                    self._update_stored_token(account_email, credentials)
                    return credentials
                else:
                    print(f"Token refresh failed for {account_email}. Please re-authenticate.")
                    return None

            return credentials

        except Exception as e:
            print(f"Error loading token from file: {e}")
            return None

    def _load_encrypted_token(self, token_path: Path) -> Optional[Dict[str, Any]]:
        """Load and decrypt token data"""
        try:
            from cryptography.fernet import Fernet
            
            key_path = token_path.parent / '.encryption_key'
            if not key_path.exists():
                print("Warning: Encryption key not found, cannot decrypt token")
                return None
            
            with open(key_path, 'rb') as f:
                key = f.read()
            
            with open(token_path, 'rb') as f:
                encrypted_data = f.read()
            
            fernet = Fernet(key)
            decrypted_data = fernet.decrypt(encrypted_data)
            token_data = json.loads(decrypted_data.decode())
            
            return token_data
            
        except Exception as e:
            print(f"Warning: Failed to decrypt token, trying plaintext: {e}")
            # Fallback to plaintext
            try:
                with open(token_path, 'r') as f:
                    return json.load(f)
            except:
                return None

    def _refresh_token(self, credentials: Credentials) -> bool:
        try:
            credentials.refresh(Request())
            return True
        except Exception as e:
            print(f"Token refresh failed: {e}")
            return False

    def _update_stored_token(self, account_email: str, credentials: Credentials) -> None:
        token_data = {
            'access_token': credentials.token,
            'refresh_token': credentials.refresh_token,
            'expires_at': credentials.expiry.isoformat() if credentials.expiry else None,
            'scope': ' '.join(credentials.scopes)
        }

        self.db.save_oauth_token(account_email, token_data, self._determine_storage_method())

        self._save_token_to_file(account_email, credentials)

    def get_authenticated_accounts(self) -> list:
        accounts = []

        with self.db.get_connection() as conn:
            cursor = conn.execute("SELECT * FROM oauth_tokens")
            for row in cursor.fetchall():
                account = dict(row)
                credentials = self.get_credentials(account['account_email'])
                account['valid'] = credentials is not None
                accounts.append(account)

        return accounts

    def revoke_access(self, account_email: str) -> bool:
        try:
            credentials = self.get_credentials(account_email)
            if credentials:
                credentials.revoke(Request())

            with self.db.get_connection() as conn:
                conn.execute("DELETE FROM oauth_tokens WHERE account_email = ?", (account_email,))

            token_path = self._get_token_storage_path(account_email)
            if token_path.exists():
                token_path.unlink()

            return True

        except Exception as e:
            print(f"Error revoking access: {e}")
            return False

    def check_auth_health(self, account_email: str) -> Dict[str, Any]:
        credentials = self.get_credentials(account_email)

        if not credentials:
            return {
                'status': 'unauthenticated',
                'error': 'No valid credentials found'
            }

        try:
            service = build('gmail', 'v1', credentials=credentials)
            profile = service.users().getProfile(userId='me').execute()

            expires_in = None
            if credentials.expiry:
                if isinstance(credentials.expiry, datetime):
                    expires_in = (credentials.expiry - datetime.utcnow()).total_seconds()
                else:
                    expires_in = credentials.expiry

            return {
                'status': 'healthy',
                'account_email': profile['emailAddress'],
                'history_id': profile.get('historyId'),
                'messages_total': profile.get('messagesTotal'),
                'threads_total': profile.get('threadsTotal'),
                'token_expires_in_seconds': expires_in,
                'storage_method': self._determine_storage_method()
            }

        except HttpError as e:
            return {
                'status': 'error',
                'error': f'API error: {e}'
            }
        except Exception as e:
            return {
                'status': 'error',
                'error': f'Unexpected error: {e}'
            }
