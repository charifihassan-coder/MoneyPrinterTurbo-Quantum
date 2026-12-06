"""Local multi-user account & auto-provisioning service backed by SQLite WAL.

Security design:
- Passwords are hashed using memory-hard ``hashlib.scrypt`` with a per-account 16-byte random salt.
- Dedicated per-account API keys (``mpt_<random>``) are stored ONLY as SHA-256 digests; the plaintext
  key and auto-generated password are returned once at creation/rotation and never stored in plaintext.
- Account workspaces are isolated under ``storage/workspaces/<account_id>`` with path containment.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import string
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any
from uuid import uuid4

from app.utils import file_security, utils

VALID_ROLES = frozenset({"admin", "creator", "viewer"})
_USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 64
_PASSWORD_ALPHABET = (
    string.ascii_lowercase
    + string.ascii_uppercase
    + string.digits
    + "!@#$%^&*-_=+"
)
_MAX_AUTO_CREATE_BATCH = 100


@dataclass(frozen=True)
class AccountRecord:
    """Safe public representation of a local MoneyPrinterTurbo account (no secrets)."""

    account_id: str
    username: str
    email: str
    display_name: str
    role: str
    api_key_prefix: str
    workspace_dir: str
    is_active: bool
    created_at: float
    updated_at: float
    last_login_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_username(raw: str) -> str:
    cleaned = str(raw or "").strip().lower()
    if not _USERNAME_PATTERN.fullmatch(cleaned):
        raise ValueError(
            "username must be 3-32 lowercase chars starting with a-z/0-9 "
            "(allowed: a-z, 0-9, '.', '_', '-')"
        )
    return cleaned


def normalize_email(raw: str | None) -> str:
    cleaned = str(raw or "").strip().lower()
    if not cleaned:
        return ""
    if len(cleaned) > 254 or not _EMAIL_PATTERN.fullmatch(cleaned):
        raise ValueError("invalid email format")
    return cleaned


def normalize_role(raw: str | None) -> str:
    cleaned = str(raw or "creator").strip().lower()
    if cleaned not in VALID_ROLES:
        raise ValueError(
            f"invalid role '{raw}'; expected one of: {', '.join(sorted(VALID_ROLES))}"
        )
    return cleaned


def generate_secure_password(length: int = 16) -> str:
    """Generate a high-entropy password containing lower, upper, digit, and symbol chars."""
    target_len = max(12, min(64, int(length)))
    required = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.digits),
        secrets.choice("!@#$%^&*-_=+"),
    ]
    rest = [secrets.choice(_PASSWORD_ALPHABET) for _ in range(target_len - len(required))]
    chars = required + rest
    # Cryptographic Fisher-Yates shuffle
    for i in range(len(chars) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        chars[i], chars[j] = chars[j], chars[i]
    return "".join(chars)


def generate_api_key() -> str:
    """Generate a 384-bit high-entropy local API key prefixed with ``mpt_`` (192-bit PQ margin)."""
    return f"mpt_{secrets.token_urlsafe(48)}"


def hash_api_key(api_key: str) -> str:
    """Hash API keys with CNSA 2.0 512-bit SHA3-512."""
    return f"sha3-512:{hashlib.sha3_512(api_key.encode('utf-8')).hexdigest()}"


def _legacy_sha256_api_key_hash(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("password must be at least 8 characters long")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not isinstance(password, str) or not isinstance(stored_hash, str):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    computed = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=len(expected),
    )
    return secrets.compare_digest(computed, expected)


class AccountStore:
    """Thread-safe SQLite WAL store for local MoneyPrinterTurbo user accounts."""

    def __init__(self, db_path: str | None = None, workspaces_root: str | None = None):
        storage_root = utils.storage_dir(create=True)
        self._db_path = db_path or os.path.join(storage_root, "accounts.db")
        self._workspaces_root = os.path.abspath(
            workspaces_root or os.path.join(storage_root, "workspaces")
        )
        parent = os.path.dirname(os.path.abspath(self._db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        os.makedirs(self._workspaces_root, exist_ok=True)

        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            self._db_path,
            timeout=10.0,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    email TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'creator',
                    password_hash TEXT NOT NULL,
                    api_key_hash TEXT UNIQUE NOT NULL,
                    api_key_prefix TEXT NOT NULL,
                    workspace_dir TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    last_login_at REAL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_accounts_username ON accounts(username)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_accounts_api_key_hash ON accounts(api_key_hash)"
            )
            self._conn.commit()
        if os.name != "nt":
            try:
                os.chmod(self._db_path, 0o600)
            except OSError:
                pass

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> AccountRecord:
        return AccountRecord(
            account_id=str(row["account_id"]),
            username=str(row["username"]),
            email=str(row["email"] or ""),
            display_name=str(row["display_name"] or ""),
            role=str(row["role"]),
            api_key_prefix=str(row["api_key_prefix"]),
            workspace_dir=str(row["workspace_dir"]),
            is_active=bool(row["is_active"]),
            created_at=float(row["created_at"]),
            updated_at=float(row["updated_at"]),
            last_login_at=(
                float(row["last_login_at"])
                if row["last_login_at"] is not None
                else None
            ),
        )

    def _ensure_workspace(self, account_id: str) -> str:
        workspace = file_security.resolve_path_within_directory(
            self._workspaces_root, account_id, require_file=False
        )
        os.makedirs(workspace, exist_ok=True)
        return workspace

    def create_account(
        self,
        username: str,
        *,
        password: str | None = None,
        email: str = "",
        display_name: str = "",
        role: str = "creator",
        password_length: int = 16,
    ) -> tuple[AccountRecord, dict[str, str]]:
        """Create a single local account and return ``(AccountRecord, one_time_secrets)``."""
        norm_username = normalize_username(username)
        norm_email = normalize_email(email)
        norm_role = normalize_role(role)
        clean_display = str(display_name or norm_username).strip()[:80]
        plain_password = (
            password
            if password is not None and str(password) != ""
            else generate_secure_password(password_length)
        )
        pw_hash = hash_password(plain_password)
        plain_api_key = generate_api_key()
        key_hash = hash_api_key(plain_api_key)
        key_prefix = plain_api_key[:12]

        account_id = str(uuid4())
        workspace = self._ensure_workspace(account_id)
        now = time.time()

        with self._lock:
            if norm_email:
                dup_email = self._conn.execute(
                    "SELECT account_id FROM accounts WHERE email = ?",
                    (norm_email,),
                ).fetchone()
                if dup_email is not None:
                    raise ValueError(f"email already in use: {norm_email}")
            try:
                self._conn.execute(
                    """
                    INSERT INTO accounts (
                        account_id, username, email, display_name, role,
                        password_hash, api_key_hash, api_key_prefix,
                        workspace_dir, is_active, created_at, updated_at, last_login_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, NULL)
                    """,
                    (
                        account_id,
                        norm_username,
                        norm_email,
                        clean_display,
                        norm_role,
                        pw_hash,
                        key_hash,
                        key_prefix,
                        workspace,
                        now,
                        now,
                    ),
                )
                self._conn.commit()
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"username already exists: {norm_username}") from exc

            row = self._conn.execute(
                "SELECT * FROM accounts WHERE account_id = ?",
                (account_id,),
            ).fetchone()

        record = self._row_to_record(row)
        return record, {"password": plain_password, "api_key": plain_api_key}

    def auto_create_accounts(
        self,
        count: int = 1,
        *,
        prefix: str = "creator",
        role: str = "creator",
        email_domain: str = "",
        password_length: int = 16,
    ) -> list[dict[str, Any]]:
        """Automatically provision ``count`` unique local accounts with generated credentials."""
        batch_count = int(count)
        if batch_count < 1 or batch_count > _MAX_AUTO_CREATE_BATCH:
            raise ValueError(f"count must be between 1 and {_MAX_AUTO_CREATE_BATCH}")

        raw_prefix = re.sub(r"[^a-z0-9._-]+", "-", str(prefix or "creator").strip().lower()).strip("._-")
        if not raw_prefix or not raw_prefix[0].isalnum():
            raw_prefix = "creator"
        raw_prefix = raw_prefix[:22]

        clean_domain = str(email_domain or "").strip().lower().lstrip("@")
        if clean_domain and not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", clean_domain):
            raise ValueError("invalid email_domain")

        norm_role = normalize_role(role)
        created: list[dict[str, Any]] = []

        with self._lock:
            existing_rows = self._conn.execute(
                "SELECT username FROM accounts WHERE username LIKE ?",
                (f"{raw_prefix}%",),
            ).fetchall()
            existing_names = {str(r["username"]) for r in existing_rows}

            seq = 1
            while len(created) < batch_count:
                candidate = f"{raw_prefix}-{seq:02d}"
                if len(candidate) > 32:
                    candidate = f"{raw_prefix[:24]}-{seq:04d}"
                seq += 1
                if candidate in existing_names:
                    continue
                email = f"{candidate}@{clean_domain}" if clean_domain else ""
                display = f"{raw_prefix.capitalize()} {seq - 1:02d}"
                record, creds = self.create_account(
                    candidate,
                    password=None,
                    email=email,
                    display_name=display,
                    role=norm_role,
                    password_length=password_length,
                )
                existing_names.add(candidate)
                created.append(
                    {
                        **record.to_dict(),
                        "password": creds["password"],
                        "api_key": creds["api_key"],
                    }
                )
        return created

    def authenticate(self, username_or_email: str, password: str) -> AccountRecord | None:
        """Verify username/email + password and update ``last_login_at`` on success."""
        ident = str(username_or_email or "").strip().lower()
        if not ident or not password:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM accounts
                WHERE username = ? OR (email != '' AND email = ?)
                LIMIT 1
                """,
                (ident, ident),
            ).fetchone()
            if row is None or not bool(row["is_active"]):
                return None
            if not verify_password(password, str(row["password_hash"])):
                return None
            now = time.time()
            self._conn.execute(
                "UPDATE accounts SET last_login_at = ?, updated_at = ? WHERE account_id = ?",
                (now, now, row["account_id"]),
            )
            self._conn.commit()
            refreshed = self._conn.execute(
                "SELECT * FROM accounts WHERE account_id = ?",
                (row["account_id"],),
            ).fetchone()
        return self._row_to_record(refreshed)

    def verify_api_key(self, api_key: str) -> AccountRecord | None:
        """Verify a dedicated ``mpt_...`` API key (SHA3-512 with seamless legacy SHA-256 fallback)."""
        token = str(api_key or "").strip()
        if not token.startswith("mpt_") or len(token) < 20:
            return None
        digest_pqc = hash_api_key(token)
        digest_legacy = _legacy_sha256_api_key_hash(token)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM accounts WHERE api_key_hash IN (?, ?) LIMIT 1",
                (digest_pqc, digest_legacy),
            ).fetchone()
        if row is None or not bool(row["is_active"]):
            return None
        stored = str(row["api_key_hash"])
        if not (
            secrets.compare_digest(stored, digest_pqc)
            or secrets.compare_digest(stored, digest_legacy)
        ):
            return None
        return self._row_to_record(row)

    def list_accounts(
        self,
        *,
        include_inactive: bool = True,
        role: str | None = None,
    ) -> list[AccountRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_inactive:
            clauses.append("is_active = 1")
        if role:
            clauses.append("role = ?")
            params.append(normalize_role(role))
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM accounts {where_sql} ORDER BY created_at DESC, username ASC",
                params,
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def count_accounts(self, *, active_only: bool = True) -> int:
        sql = (
            "SELECT COUNT(*) FROM accounts WHERE is_active = 1"
            if active_only
            else "SELECT COUNT(*) FROM accounts"
        )
        with self._lock:
            row = self._conn.execute(sql).fetchone()
        return int(row[0]) if row else 0

    def get_account(self, account_id_or_username: str) -> AccountRecord | None:
        ident = str(account_id_or_username or "").strip()
        if not ident:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM accounts WHERE account_id = ? OR username = ? LIMIT 1",
                (ident, ident.lower()),
            ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def rotate_api_key(self, account_id_or_username: str) -> tuple[AccountRecord, str]:
        record = self.get_account(account_id_or_username)
        if record is None:
            raise KeyError(f"account not found: {account_id_or_username}")
        new_key = generate_api_key()
        new_hash = hash_api_key(new_key)
        new_prefix = new_key[:12]
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                UPDATE accounts
                SET api_key_hash = ?, api_key_prefix = ?, updated_at = ?
                WHERE account_id = ?
                """,
                (new_hash, new_prefix, now, record.account_id),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM accounts WHERE account_id = ?",
                (record.account_id,),
            ).fetchone()
        return self._row_to_record(row), new_key

    def reset_password(
        self,
        account_id_or_username: str,
        new_password: str | None = None,
        *,
        password_length: int = 16,
    ) -> tuple[AccountRecord, str]:
        record = self.get_account(account_id_or_username)
        if record is None:
            raise KeyError(f"account not found: {account_id_or_username}")
        plain_password = (
            new_password
            if new_password is not None and str(new_password) != ""
            else generate_secure_password(password_length)
        )
        pw_hash = hash_password(plain_password)
        now = time.time()
        with self._lock:
            self._conn.execute(
                "UPDATE accounts SET password_hash = ?, updated_at = ? WHERE account_id = ?",
                (pw_hash, now, record.account_id),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM accounts WHERE account_id = ?",
                (record.account_id,),
            ).fetchone()
        return self._row_to_record(row), plain_password

    def set_active(self, account_id_or_username: str, is_active: bool) -> AccountRecord:
        record = self.get_account(account_id_or_username)
        if record is None:
            raise KeyError(f"account not found: {account_id_or_username}")
        now = time.time()
        with self._lock:
            self._conn.execute(
                "UPDATE accounts SET is_active = ?, updated_at = ? WHERE account_id = ?",
                (1 if is_active else 0, now, record.account_id),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM accounts WHERE account_id = ?",
                (record.account_id,),
            ).fetchone()
        return self._row_to_record(row)

    def delete_account(self, account_id_or_username: str) -> bool:
        record = self.get_account(account_id_or_username)
        if record is None:
            return False
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM accounts WHERE account_id = ?",
                (record.account_id,),
            )
            self._conn.commit()
        return cur.rowcount > 0


_STORE_LOCK = threading.Lock()
_DEFAULT_STORE: AccountStore | None = None


def get_account_store() -> AccountStore:
    """Return the process-wide SQLite AccountStore singleton."""
    global _DEFAULT_STORE
    with _STORE_LOCK:
        if _DEFAULT_STORE is None:
            _DEFAULT_STORE = AccountStore()
        return _DEFAULT_STORE


def set_account_store(store: AccountStore | None) -> None:
    """Override or reset the default AccountStore (useful for tests)."""
    global _DEFAULT_STORE
    with _STORE_LOCK:
        _DEFAULT_STORE = store
