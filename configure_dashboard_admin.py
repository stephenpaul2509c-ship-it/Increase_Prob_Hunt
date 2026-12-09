"""Configure local owner credentials without storing or echoing a password."""
import getpass
import json
from pathlib import Path
from dashboard_auth import hash_password


def main():
    username = input('Admin username [stephen]: ').strip() or 'stephen'
    password = getpass.getpass('New password: ')
    if not password or password != getpass.getpass('Confirm password: '):
        raise SystemExit('Passwords must be nonempty and match. Nothing changed.')
    if len(password) > 256:
        raise SystemExit('Maximum password length is 256 characters.')
    target = Path(__file__).with_name('.dashboard_auth.json')
    target.write_text(json.dumps({'username':username, 'password_hash':hash_password(password)}, indent=2), encoding='utf-8')
    print('Local password hash updated. Restart the dashboard to apply and revoke sessions.')


if __name__ == '__main__':
    main()
