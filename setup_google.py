"""One-time Google login. Run on a machine with a browser:  python setup_google.py

1. console.cloud.google.com -> new project -> enable "Gmail API" and "Google Calendar API"
2. OAuth consent screen -> External -> add yourself as a Test user
3. Credentials -> Create OAuth client ID -> Desktop app -> download JSON
4. Save it as data/credentials.json, then run this script.
For a server: run this on your laptop, then copy data/token.json to the server's data/ folder.
"""
from google_auth_oauthlib.flow import InstalledAppFlow

from july.config import Config
from july.tools.google_tools import SCOPES

if not Config.GOOGLE_CREDENTIALS.exists():
    raise SystemExit(f"Put your OAuth client file at {Config.GOOGLE_CREDENTIALS} first (see top of this file).")
flow = InstalledAppFlow.from_client_secrets_file(str(Config.GOOGLE_CREDENTIALS), SCOPES)
creds = flow.run_local_server(port=0)
Config.GOOGLE_TOKEN.write_text(creds.to_json())
print(f"Google connected. Token saved to {Config.GOOGLE_TOKEN}")
