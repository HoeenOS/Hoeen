"""Messages taken apart (the sender, the date, the text or HTML to show, the attachments, a line of preview) and made
(a new one, a reply with its quote, a forward), with Python's email package."""

import email
import email.policy
import email.utils
import html
import mimetypes
import os
import re
import time
from email.message import EmailMessage

POLICY = email.policy.default
PREVIEW = 180


def parse(data):
    return email.message_from_bytes(data, policy=POLICY)


def text(value):
    """a header as text, whatever its encoding"""
    if value is None:
        return ''
    try:
        return re.sub(r'\s+', ' ', str(value)).strip()
    except (ValueError, LookupError):
        return ''


def sender(message):
    """(name, address) of From"""
    name, address = email.utils.parseaddr(text(message.get('From')))
    return name or address, address


def recipients(message, *headers):
    found = []
    for header in headers or ('To', 'Cc'):
        for name, address in email.utils.getaddresses([text(value) for value in message.get_all(header, [])]):
            if address:
                found.append((name, address))
    return found


def date_of(message, fallback=None):
    try:
        moment = email.utils.parsedate_to_datetime(text(message.get('Date')))
        return int(moment.timestamp())
    except (TypeError, ValueError, OverflowError):
        return int(fallback or time.time())


def html_to_text(markup):
    markup = re.sub(r'(?is)<(script|style|head)\b.*?</\1>', ' ', markup)
    markup = re.sub(r'(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>', '\n', markup)
    return html.unescape(re.sub(r'<[^>]+>', ' ', markup))


def body_of(message):
    """('html', markup) or ('text', text): what to show"""
    part = message.get_body(preferencelist=('html', 'plain'))
    if part is None:
        return 'text', ''
    try:
        content = part.get_content()
    except (LookupError, ValueError, KeyError):
        payload = part.get_payload(decode=True) or b''
        content = payload.decode('utf-8', 'replace')
    return ('html' if part.get_content_subtype() == 'html' else 'text'), content


def plain_of(message):
    kind, content = body_of(message)
    if kind == 'text':
        return content
    plain = message.get_body(preferencelist=('plain',))
    if plain is not None:
        try:
            return plain.get_content()
        except (LookupError, ValueError, KeyError):
            pass
    return html_to_text(content)


def attachments_of(message):
    """[(file name, content type, size, part)]"""
    found = []
    for part in message.iter_attachments():
        name = part.get_filename() or f'Attachment.{(mimetypes.guess_extension(part.get_content_type()) or ".bin")[1:]}'
        payload = part.get_payload(decode=True) or b''
        found.append((os.path.basename(name.replace('\\', '/')), part.get_content_type(), len(payload), part))
    return found


def preview_of(message):
    words = re.sub(r'\s+', ' ', plain_of(message)).strip()
    # quoted replies and signatures say little
    words = re.split(r'\s(?:On .{5,80} wrote:|Am .{5,80} schrieb .{0,60}:)', words)[0]
    return words[:PREVIEW]


def cid_images(message):
    """inline pictures an HTML message refers to (cid:…): {content id: (type, bytes)}"""
    found = {}
    for part in message.walk():
        cid = part.get('Content-ID')
        if cid and part.get_content_maintype() == 'image':
            found[cid.strip('<> ')] = (part.get_content_type(), part.get_payload(decode=True) or b'')
    return found


# ---------- making messages ----------

def reply_subject(subject, prefix):
    subject = subject or ''
    return subject if re.match(rf'(?i)^\s*{prefix}:', subject) else f'{prefix}: {subject}'.strip()


def quoted(message):
    name, address = sender(message)
    when = time.strftime('%-d %B %Y at %H:%M', time.localtime(date_of(message)))
    lines = plain_of(message).strip().splitlines()
    return f'\n\nOn {when}, {name or address} wrote:\n' + '\n'.join('> ' + line for line in lines)


def forwarded(message):
    name, address = sender(message)
    head = ['', '', '---------- Forwarded message ----------', f'From: {email.utils.formataddr((name, address))}',
            f'Date: {text(message.get("Date"))}', f'Subject: {text(message.get("Subject"))}',
            f'To: {", ".join(a for _n, a in recipients(message, "To"))}', '']
    return '\n'.join(head) + plain_of(message).strip()


def build(account, to, cc, bcc, subject, body, paths=(), parts=(), reply_to=None):
    """a message ready to send; paths: files to attach; parts: (name, type, data) to attach (a forward's)"""
    message = EmailMessage()
    message['From'] = account.sender()
    if to:
        message['To'] = to
    if cc:
        message['Cc'] = cc
    if bcc:
        message['Bcc'] = bcc
    message['Subject'] = subject
    message['Date'] = email.utils.formatdate(localtime=True)
    message['Message-ID'] = email.utils.make_msgid(domain=account.address.rsplit('@', 1)[-1] or None)
    if reply_to is not None:
        original = text(reply_to.get('Message-ID'))
        if original:
            message['In-Reply-To'] = original
            references = text(reply_to.get('References'))
            message['References'] = f'{references} {original}'.strip()
    message.set_content(body + (f'\n\n-- \n{account.signature}' if account.signature else ''))
    for path in paths:
        kind = mimetypes.guess_type(path)[0] or 'application/octet-stream'
        with open(path, 'rb') as source:
            message.add_attachment(source.read(), maintype=kind.split('/')[0], subtype=kind.split('/')[1],
                                   filename=os.path.basename(path))
    for name, kind, data in parts:
        message.add_attachment(data, maintype=kind.split('/')[0], subtype=kind.split('/')[1], filename=name)
    return message


def addresses_in(*fields):
    """every address of To/Cc/Bcc fields as typed"""
    return [address for _name, address in email.utils.getaddresses([field for field in fields if field]) if address]
