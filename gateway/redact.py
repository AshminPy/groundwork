"""Redaction of Secret data and token-like strings in gateway output."""
import json
import re

REDACTED = "<redacted>"
LAST_APPLIED = "kubectl.kubernetes.io/last-applied-configuration"
# keys that name or point to a secret rather than hold one (secretName, secretKeyRef, tokenPath)
_REFERENCE_SUFFIXES = ("name", "ref", "path", "file", "type", "namespace", "expirationseconds", "audience")

_PATTERNS = [
    # PEM private key blocks
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----", re.S), REDACTED),
    # JSON Web Tokens (service account tokens, OIDC id tokens)
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), REDACTED),
    # Authorization: Bearer / Basic values
    (re.compile(r"(?i)\b(bearer|basic)(\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1\2" + REDACTED),
    # kubeconfig credential fields
    (re.compile(r"(?i)((?:client-key|client-certificate|certificate-authority)-data\"?\s*[:=]\s*\"?)[A-Za-z0-9+/=]{8,}"),
     r"\1" + REDACTED),
    # key = value / "key": "value" pairs with secret-like keys
    (re.compile(r"(?i)\b([A-Za-z0-9_.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key"
                r"|private[_-]?key|credentials?|pass(?=[\"\s:=]))[A-Za-z0-9_.-]*)(\"?\s*[:=]\s*\"?)([^\s\"',;}{]{3,})"),
     lambda m: m.group(0) if m.group(1).lower().endswith(_REFERENCE_SUFFIXES) else m.group(1) + m.group(2) + REDACTED),
    # passwords in URLs: scheme://user:password@host
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+@"), r"\1" + REDACTED + "@"),
    # well-known token formats
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"), REDACTED),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"), REDACTED),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"), REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), REDACTED),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"), REDACTED),
    (re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), REDACTED),
]


def redact_text(text: str) -> str:
    """Replace token-like strings and secret-like key/value pairs."""
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def _redact_secret_object(obj: dict) -> None:
    for field in ("data", "stringData"):
        if isinstance(obj.get(field), dict):
            obj[field] = {k: REDACTED for k in obj[field]}
    meta = obj.get("metadata")
    if isinstance(meta, dict) and isinstance(meta.get("annotations"), dict):
        if LAST_APPLIED in meta["annotations"]:
            meta["annotations"][LAST_APPLIED] = REDACTED


_SECRET_NAME_RE = re.compile(r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key"
                             r"|private[_-]?key|credential|(?:^|[_-])pass(?:$|[_-]))")


def _redact_embedded(text: str) -> str:
    """The last-applied annotation holds a whole object as JSON: redact it like the object itself."""
    try:
        doc = json.loads(text)
    except ValueError:
        return REDACTED
    _walk(doc)
    return json.dumps(doc, separators=(",", ":"))


def _walk(node) -> None:
    if isinstance(node, dict):
        if node.get("kind") == "Secret":
            _redact_secret_object(node)
        meta = node.get("metadata")
        if isinstance(meta, dict) and isinstance(meta.get("annotations"), dict) and \
                isinstance(meta["annotations"].get(LAST_APPLIED), str):
            meta["annotations"][LAST_APPLIED] = _redact_embedded(meta["annotations"][LAST_APPLIED])
        name = node.get("name")
        if isinstance(name, str) and isinstance(node.get("value"), str) and _SECRET_NAME_RE.search(name):
            node["value"] = REDACTED  # env entries: {"name": "DB_PASSWORD", "value": "..."}
        for value in node.values():
            _walk(value)
    elif isinstance(node, list):
        for value in node:
            _walk(value)


def redact_json_text(text: str, secrets: bool = False) -> str:
    """Redact Secret data in kubectl JSON output, then apply text redaction. Unparseable JSON is replaced
    entirely, because its Secret fields cannot be located."""
    try:
        doc = json.loads(text)
    except ValueError:
        return REDACTED + " (output was not valid JSON and was withheld)"
    if secrets and isinstance(doc, dict):  # Secret output: redact every item even without a `kind` field
        for item in (doc.get("items") if isinstance(doc.get("items"), list) else [doc]):
            if isinstance(item, dict):
                _redact_secret_object(item)
    _walk(doc)
    return redact_text(json.dumps(doc, indent=2))
