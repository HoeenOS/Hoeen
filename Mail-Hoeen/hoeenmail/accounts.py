"""Mail accounts: where their mail is (IMAP) and how it is sent (SMTP), and how they sign in.

Kept in ~/.config/hoeen-mail/accounts.json (no passwords); passwords go into the keyring (libsecret: Secret Service).
A Google account added in Settings → Internet Accounts (Hoeen's page, an Evolution Data Server collection) signs in
with that account's OAuth2 token (XOAUTH2), refreshed by EDS; other providers with a password (for Gmail, iCloud and
Yahoo an app password). Known providers fill in their servers; for others Thunderbird's provider database is asked,
else imap./smtp. of the address's domain is tried.
"""

import json
import os
import re
import tempfile
import urllib.request
import uuid
import xml.etree.ElementTree as ElementTree

import gi

from gi.repository import GLib

gi.require_version('Secret', '1')
from gi.repository import Secret  # noqa: E402

try:
    gi.require_version('EDataServer', '1.2')
    from gi.repository import EDataServer
except (ImportError, ValueError):
    EDataServer = None

CONFIG = os.path.join(GLib.get_user_config_dir(), 'hoeen-mail', 'accounts.json')
SCHEMA = Secret.Schema.new('io.github.rettungsreifen.Mail', Secret.SchemaFlags.NONE,
                           {'account': Secret.SchemaAttributeType.STRING})
ISPDB = 'https://autoconfig.thunderbird.net/v1.1/'

# domain → (IMAP host, port, security), (SMTP host, port, security), the user name: 'address' or 'local'
PROVIDERS = {
    ('gmail.com', 'googlemail.com'): (('imap.gmail.com', 993, 'ssl'), ('smtp.gmail.com', 465, 'ssl'), 'address'),
    ('gmx.de', 'gmx.net', 'gmx.at', 'gmx.ch'): (('imap.gmx.net', 993, 'ssl'), ('mail.gmx.net', 465, 'ssl'),
                                                'address'),
    ('web.de',): (('imap.web.de', 993, 'ssl'), ('smtp.web.de', 587, 'starttls'), 'address'),
    ('t-online.de', 'magenta.de'): (('secureimap.t-online.de', 993, 'ssl'), ('securesmtp.t-online.de', 465, 'ssl'),
                                    'address'),
    ('icloud.com', 'me.com', 'mac.com'): (('imap.mail.me.com', 993, 'ssl'), ('smtp.mail.me.com', 587, 'starttls'),
                                          'local'),
    ('yahoo.com', 'yahoo.de'): (('imap.mail.yahoo.com', 993, 'ssl'), ('smtp.mail.yahoo.com', 465, 'ssl'), 'address'),
    ('posteo.de', 'posteo.net'): (('posteo.de', 993, 'ssl'), ('posteo.de', 587, 'starttls'), 'address'),
    ('mailbox.org',): (('imap.mailbox.org', 993, 'ssl'), ('smtp.mailbox.org', 465, 'ssl'), 'address'),
    ('aol.com',): (('imap.aol.com', 993, 'ssl'), ('smtp.aol.com', 465, 'ssl'), 'address'),
}
# Microsoft lets mail programs in only with its own sign-in (OAuth2), which Hoeen's mail doesn't have yet
MICROSOFT = ('outlook.com', 'hotmail.com', 'hotmail.de', 'live.com', 'live.de', 'msn.com')
APP_PASSWORD = {'gmail.com': 'https://myaccount.google.com/apppasswords',
                'googlemail.com': 'https://myaccount.google.com/apppasswords',
                'icloud.com': 'https://account.apple.com', 'me.com': 'https://account.apple.com',
                'mac.com': 'https://account.apple.com', 'yahoo.com': 'https://login.yahoo.com/account/security'}


class Account:
    FIELDS = ('id', 'name', 'address', 'user', 'imap_host', 'imap_port', 'imap_security', 'smtp_host', 'smtp_port',
              'smtp_security', 'auth', 'eds_uid', 'signature', 'folders')

    def __init__(self, **values):
        self.id = values.get('id') or uuid.uuid4().hex[:12]
        self.name = values.get('name', '')           # the sender's name
        self.address = values.get('address', '')
        self.user = values.get('user') or self.address
        self.imap_host = values.get('imap_host', '')
        self.imap_port = int(values.get('imap_port') or 993)
        self.imap_security = values.get('imap_security', 'ssl')
        self.smtp_host = values.get('smtp_host', '')
        self.smtp_port = int(values.get('smtp_port') or 465)
        self.smtp_security = values.get('smtp_security', 'ssl')
        self.auth = values.get('auth', 'password')    # 'password' or 'eds-oauth2'
        self.eds_uid = values.get('eds_uid')
        self.signature = values.get('signature', '')
        self.folders = values.get('folders') or {}    # role → folder name: sent, trash, archive, drafts, junk

    def to_json(self):
        return {field: getattr(self, field) for field in self.FIELDS}

    @property
    def title(self):
        return self.address

    def sender(self):
        from email.utils import formataddr
        return formataddr((self.name, self.address)) if self.name else self.address

    # ---------- signing in ----------

    def password(self):
        return Secret.password_lookup_sync(SCHEMA, {'account': self.id}, None)

    def set_password(self, password):
        Secret.password_store_sync(SCHEMA, {'account': self.id}, Secret.COLLECTION_DEFAULT,
                                   f'Mail: {self.address}', password, None)

    def forget_password(self):
        Secret.password_clear_sync(SCHEMA, {'account': self.id}, None)

    def oauth2_token(self):
        """the access token EDS keeps for the Internet Account (fresh: EDS refreshes it)"""
        source = eds_registry().ref_source(self.eds_uid) if EDataServer else None
        if source is None:
            raise AccountError('The Internet Account it signs in with is gone (Settings → Internet Accounts).')
        try:
            ok, token, _expires = source.get_oauth2_access_token_sync(None)
        except GLib.Error as error:
            raise AccountError(f'Signing in with the Internet Account failed: {error.message}') from error
        if not ok or not token:
            raise AccountError('Sign in again in Settings → Internet Accounts.')
        return token

    def secret(self):
        """('password', password) or ('oauth2', token)"""
        if self.auth == 'eds-oauth2':
            return 'oauth2', self.oauth2_token()
        password = self.password()
        if not password:
            raise AccountError('The password is missing: enter it in the account’s settings.')
        return 'password', password


class AccountError(Exception):
    pass


_registry = None


def eds_registry():
    global _registry
    if _registry is None:
        _registry = EDataServer.SourceRegistry.new_sync(None)
    return _registry


def internet_accounts():
    """the Google accounts of Settings → Internet Accounts: [(uid, address)]"""
    if EDataServer is None:
        return []
    found = []
    try:
        for source in eds_registry().list_sources(EDataServer.SOURCE_EXTENSION_COLLECTION):
            collection = source.get_extension(EDataServer.SOURCE_EXTENSION_COLLECTION)
            if collection.get_backend_name() == 'google' and source.get_enabled():
                address = collection.get_identity() or source.get_display_name()
                found.append((source.get_uid(), address))
    except GLib.Error:
        return []
    return found


def load():
    try:
        with open(CONFIG) as source:
            return [Account(**values) for values in json.load(source)]
    except (OSError, ValueError, TypeError):
        return []


def save(accounts):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(CONFIG), prefix='.', suffix='.tmp')
    with os.fdopen(handle, 'w') as out:
        json.dump([account.to_json() for account in accounts], out, indent=1)
    os.replace(temporary, CONFIG)


# ---------- finding the servers ----------

def domain_of(address):
    return address.rsplit('@', 1)[-1].strip().lower() if '@' in address else ''


def known_provider(address):
    domain = domain_of(address)
    for domains, (imap, smtp, user) in PROVIDERS.items():
        if domain in domains:
            return imap, smtp, (address.split('@')[0] if user == 'local' else address)
    return None


def ask_ispdb(address, timeout=6):
    """Thunderbird's provider database: ((imap host, port, security), (smtp …), user) or None"""
    domain = domain_of(address)
    if not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', domain or ''):
        return None
    try:
        with urllib.request.urlopen(ISPDB + domain, timeout=timeout) as response:
            tree = ElementTree.fromstring(response.read(256 * 1024))
    except (OSError, ElementTree.ParseError, ValueError):
        return None

    def server(kind):
        for element in tree.iter('incomingServer' if kind == 'imap' else 'outgoingServer'):
            if element.get('type') != kind:
                continue
            socket = (element.findtext('socketType') or '').upper()
            security = {'SSL': 'ssl', 'STARTTLS': 'starttls'}.get(socket)
            if not security:
                continue
            user = element.findtext('username') or '%EMAILADDRESS%'
            return (element.findtext('hostname'), int(element.findtext('port') or 0), security), user
        return None, None
    imap, user = server('imap')
    smtp, _ = server('smtp')
    if not imap or not smtp:
        return None
    local = address.split('@')[0]
    user = user.replace('%EMAILADDRESS%', address).replace('%EMAILLOCALPART%', local)
    return imap, smtp, user


def guess(address):
    domain = domain_of(address)
    return (f'imap.{domain}', 993, 'ssl'), (f'smtp.{domain}', 587, 'starttls'), address
