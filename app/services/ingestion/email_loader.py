"""
Email archives (.eml, Outlook .msg, .mbox) -> one Document per message
(headers + body), plus the text of readable attachments (PDF, Word, text,
images - handwritten scans included) when `emails.process_attachments` is on.
"""
import email
import mailbox
import os
import tempfile
from dataclasses import dataclass, field
from email import policy
from html.parser import HTMLParser

from langchain_core.documents import Document

from .errors import IngestionError
from .file_types import category_of

DEFAULT_MAX_MESSAGES = 500
DEFAULT_MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
# Attachments worth reading; nested emails/media are listed but not opened.
_ATTACHMENT_CATEGORIES = {"documents", "images"}


@dataclass
class ParsedEmail:
    subject: str = ""
    sender: str = ""
    to: str = ""
    cc: str = ""
    date: str = ""
    body: str = ""
    attachments: list = field(default_factory=list)  # [(file_name, bytes)]


class _HTMLToText(HTMLParser):
    _BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table"}

    def __init__(self):
        super().__init__()
        self._parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self._parts.append(data)

    def text(self):
        lines = (line.strip() for line in "".join(self._parts).splitlines())
        return "\n".join(line for line in lines if line)


def html_to_text(html):
    parser = _HTMLToText()
    parser.feed(html or "")
    return parser.text()


def _from_mime(message):
    """email.message.EmailMessage (policy.default) -> ParsedEmail."""
    body_part = message.get_body(preferencelist=("plain", "html"))
    body = ""
    if body_part is not None:
        try:
            content = body_part.get_content()
        except (LookupError, ValueError):
            content = body_part.get_payload(decode=True).decode("utf-8", errors="replace")
        body = html_to_text(content) if body_part.get_content_type() == "text/html" else content

    attachments = []
    for part in message.iter_attachments():
        name = part.get_filename()
        payload = part.get_payload(decode=True)
        if name and payload:
            attachments.append((name, payload))

    return ParsedEmail(
        subject=str(message.get("subject", "") or ""), sender=str(message.get("from", "") or ""),
        to=str(message.get("to", "") or ""), cc=str(message.get("cc", "") or ""),
        date=str(message.get("date", "") or ""), body=body.strip(), attachments=attachments,
    )


def _parse_eml(file_path):
    with open(file_path, "rb") as fh:
        return [_from_mime(email.message_from_binary_file(fh, policy=policy.default))]


def _parse_mbox(file_path, max_messages):
    box = mailbox.mbox(file_path, create=False)
    try:
        parsed = []
        for index, raw in enumerate(box):
            if index >= max_messages:
                print(f"⚠️ [RAG] {file_path} has more than {max_messages} messages; the rest are skipped.")
                break
            parsed.append(_from_mime(email.message_from_bytes(raw.as_bytes(), policy=policy.default)))
        return parsed
    finally:
        box.close()


def _parse_msg(file_path):
    import extract_msg

    msg = extract_msg.openMsg(file_path)
    try:
        body = msg.body or ""
        if not body.strip() and msg.htmlBody:
            html = msg.htmlBody
            body = html_to_text(html.decode("utf-8", errors="replace") if isinstance(html, bytes) else html)
        attachments = []
        for att in msg.attachments:
            data = getattr(att, "data", None)
            name = getattr(att, "longFilename", None) or getattr(att, "shortFilename", None)
            if name and isinstance(data, bytes):
                attachments.append((name, data))
        return [ParsedEmail(
            subject=msg.subject or "", sender=msg.sender or "", to=msg.to or "", cc=msg.cc or "",
            date=str(msg.date or ""), body=body.strip(), attachments=attachments,
        )]
    finally:
        msg.close()


def _attachment_documents(parsed, config, max_bytes):
    # Imported here: the dispatcher imports this module.
    from . import load_file

    documents = []
    with tempfile.TemporaryDirectory(prefix="saarthi_mail_") as tmp:
        for index, (name, data) in enumerate(parsed.attachments):
            if category_of(name) not in _ATTACHMENT_CATEGORIES or len(data) > max_bytes:
                continue
            path = os.path.join(tmp, f"{index}_{os.path.basename(name)}")
            with open(path, "wb") as fh:
                fh.write(data)
            try:
                for doc in load_file(path, config):
                    doc.page_content = (
                        f"Attachment '{name}' of email '{parsed.subject}' from {parsed.sender}:\n"
                        f"{doc.page_content}"
                    )
                    doc.metadata.update({"chunk_type": "email_attachment", "attachment": name})
                    documents.append(doc)
            except IngestionError as e:
                print(f"⚠️ [RAG] Skipped attachment '{name}': {e}")
    return documents


def _message_document(parsed, source):
    header = [f"Subject: {parsed.subject}", f"From: {parsed.sender}", f"To: {parsed.to}"]
    if parsed.cc:
        header.append(f"Cc: {parsed.cc}")
    header.append(f"Date: {parsed.date}")
    if parsed.attachments:
        header.append("Attachments: " + ", ".join(name for name, _ in parsed.attachments))
    return Document(
        page_content="\n".join(header) + "\n\n" + (parsed.body or "(no message body)"),
        metadata={"source": source, "chunk_type": "email", "subject": parsed.subject, "date": parsed.date},
    )


def load_email(file_path, config):
    email_cfg = (config.get("ingestion", {}) or {}).get("emails", {}) or {}
    ext = os.path.splitext(file_path)[-1].lower()
    try:
        if ext == ".msg":
            messages = _parse_msg(file_path)
        elif ext == ".mbox":
            messages = _parse_mbox(file_path, int(email_cfg.get("max_messages", DEFAULT_MAX_MESSAGES)))
        else:
            messages = _parse_eml(file_path)
    except IngestionError:
        raise
    except Exception as e:
        raise IngestionError(f"Could not read this email file: {e}") from e

    if not messages:
        raise IngestionError("No email messages were found in this file.")

    source = os.path.basename(file_path)
    documents = []
    for parsed in messages:
        documents.append(_message_document(parsed, source))
        if email_cfg.get("process_attachments", True):
            documents.extend(_attachment_documents(
                parsed, config, int(email_cfg.get("max_attachment_bytes", DEFAULT_MAX_ATTACHMENT_BYTES))
            ))
    return documents
