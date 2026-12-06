"""Post-Quantum Cryptography (PQC) engine for MoneyPrinterTurbo.

Implements NIST standardized post-quantum primitives backed by ``cryptography`` + OpenSSL 3.5+:
- **FIPS 203 (ML-KEM-768)** hybrid key encapsulation combined with **X25519** + **HKDF-SHA512**
  + **AES-256-GCM** (NIST SP 800-227 hybrid combiner) for encrypting sensitive vaults/exports at rest.
- **FIPS 204 (ML-DSA-65)** digital signatures for quantum-safe webhook and artifact signing.
- **CNSA 2.0 symmetric / hashing helpers** (``SHA3-512``, ``HMAC-SHA512``).
- **TLS 1.3 PQC posture reporting** and strict TLS 1.3 HTTP adapter for OpenSSL 3.5+ ``X25519MLKEM768``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import ssl
import threading
from functools import lru_cache
from typing import Any

import requests
from requests.adapters import HTTPAdapter

from app.utils import utils

HYBRID_VAULT_ALG = "X25519+ML-KEM-768+HKDF-SHA512+AES-256-GCM"
PQC_SIGN_ALG = "ML-DSA-65"
_ENVELOPE_VERSION = 1


class PQCUnavailableError(RuntimeError):
    """Raised when PQC primitives are requested on an unsupported OpenSSL/cryptography runtime."""


def sha3_512_hex(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha3_512(raw).hexdigest()


def hmac_sha512_hex(secret: str | bytes, body: bytes) -> str:
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    return hmac.new(key, body, hashlib.sha512).hexdigest()


def _parse_openssl_version_tuple(version_str: str) -> tuple[int, int, int]:
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", version_str or "")
    if not match:
        return (0, 0, 0)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


@lru_cache(maxsize=1)
def get_pqc_status() -> dict[str, Any]:
    """Return a structured Post-Quantum readiness report for the live runtime."""
    openssl_ver = getattr(ssl, "OPENSSL_VERSION", "unknown")
    openssl_tuple = _parse_openssl_version_tuple(openssl_ver)
    tls13_ok = bool(getattr(ssl, "HAS_TLSv1_3", False))
    # OpenSSL 3.5+ includes native FIPS 203 X25519MLKEM768 hybrid TLS 1.3 key exchange.
    tls_mlkem_ready = tls13_ok and openssl_tuple >= (3, 5, 0)

    crypto_ver = "unavailable"
    mlkem768_ok = False
    mlkem1024_ok = False
    mldsa65_ok = False
    mldsa87_ok = False
    try:
        import cryptography
        from cryptography.hazmat.primitives.asymmetric import mldsa, mlkem

        crypto_ver = str(getattr(cryptography, "__version__", "unknown"))
        mlkem768_ok = hasattr(mlkem, "MLKEM768PrivateKey")
        mlkem1024_ok = hasattr(mlkem, "MLKEM1024PrivateKey")
        mldsa65_ok = hasattr(mldsa, "MLDSA65PrivateKey")
        mldsa87_ok = hasattr(mldsa, "MLDSA87PrivateKey")
    except Exception:
        pass

    sha3_512_ok = hasattr(hashlib, "sha3_512")
    ready = bool(tls_mlkem_ready and mlkem768_ok and mldsa65_ok and sha3_512_ok)
    return {
        "ready": ready,
        "standards": ["FIPS-203", "FIPS-204", "CNSA-2.0-Symmetric"] if ready else [],
        "openssl_version": openssl_ver,
        "tls13_supported": tls13_ok,
        "tls_hybrid_mlkem_ready": tls_mlkem_ready,
        "cryptography_version": crypto_ver,
        "algorithms": {
            "ml_kem_768": mlkem768_ok,
            "ml_kem_1024": mlkem1024_ok,
            "ml_dsa_65": mldsa65_ok,
            "ml_dsa_87": mldsa87_ok,
            "sha3_512": sha3_512_ok,
            "aes_256_gcm": True,
        },
        "vault_algorithm": HYBRID_VAULT_ALG,
        "signature_algorithm": PQC_SIGN_ALG,
    }


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text.encode("ascii"))


def _chmod_strict(path: str, mode: int) -> None:
    if os.name != "nt":
        try:
            os.chmod(path, mode)
        except OSError:
            pass


class PQCKeystore:
    """Persistent local PQC keystore storing ML-KEM-768, X25519, and ML-DSA-65 keys."""

    def __init__(self, keys_dir: str | None = None):
        self._keys_dir = os.path.abspath(
            keys_dir or os.path.join(utils.storage_dir(create=True), "pqc_keys")
        )
        os.makedirs(self._keys_dir, exist_ok=True)
        _chmod_strict(self._keys_dir, 0o700)
        self._lock = threading.RLock()
        self._mlkem_priv = None
        self._x25519_priv = None
        self._mldsa_priv = None

    @property
    def keys_dir(self) -> str:
        return self._keys_dir

    def _path(self, filename: str) -> str:
        return os.path.join(self._keys_dir, filename)

    def _write_pem(self, filename: str, pem_bytes: bytes, *, private: bool) -> str:
        target = self._path(filename)
        with open(target, "wb") as fh:
            fh.write(pem_bytes)
        _chmod_strict(target, 0o600 if private else 0o644)
        return target

    def _ensure_vault_keys(self):
        with self._lock:
            if self._mlkem_priv is not None and self._x25519_priv is not None:
                return self._mlkem_priv, self._x25519_priv

            try:
                from cryptography.hazmat.primitives import serialization
                from cryptography.hazmat.primitives.asymmetric import mlkem, x25519
            except Exception as exc:
                raise PQCUnavailableError("cryptography ML-KEM/X25519 unavailable") from exc

            kem_priv_path = self._path("vault_mlkem768.key.pem")
            x_priv_path = self._path("vault_x25519.key.pem")

            if os.path.isfile(kem_priv_path) and os.path.isfile(x_priv_path):
                with open(kem_priv_path, "rb") as fh:
                    self._mlkem_priv = serialization.load_pem_private_key(fh.read(), password=None)
                with open(x_priv_path, "rb") as fh:
                    self._x25519_priv = serialization.load_pem_private_key(fh.read(), password=None)
            else:
                self._mlkem_priv = mlkem.MLKEM768PrivateKey.generate()
                self._x25519_priv = x25519.X25519PrivateKey.generate()
                self._write_pem(
                    "vault_mlkem768.key.pem",
                    self._mlkem_priv.private_bytes(
                        serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    ),
                    private=True,
                )
                self._write_pem(
                    "vault_mlkem768.pub.pem",
                    self._mlkem_priv.public_key().public_bytes(
                        serialization.Encoding.PEM,
                        serialization.PublicFormat.SubjectPublicKeyInfo,
                    ),
                    private=False,
                )
                self._write_pem(
                    "vault_x25519.key.pem",
                    self._x25519_priv.private_bytes(
                        serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    ),
                    private=True,
                )
                self._write_pem(
                    "vault_x25519.pub.pem",
                    self._x25519_priv.public_key().public_bytes(
                        serialization.Encoding.PEM,
                        serialization.PublicFormat.SubjectPublicKeyInfo,
                    ),
                    private=False,
                )
            return self._mlkem_priv, self._x25519_priv

    def _ensure_signing_key(self):
        with self._lock:
            if self._mldsa_priv is not None:
                return self._mldsa_priv

            try:
                from cryptography.hazmat.primitives import serialization
                from cryptography.hazmat.primitives.asymmetric import mldsa
            except Exception as exc:
                raise PQCUnavailableError("cryptography ML-DSA-65 unavailable") from exc

            dsa_priv_path = self._path("signing_mldsa65.key.pem")
            if os.path.isfile(dsa_priv_path):
                with open(dsa_priv_path, "rb") as fh:
                    self._mldsa_priv = serialization.load_pem_private_key(fh.read(), password=None)
            else:
                self._mldsa_priv = mldsa.MLDSA65PrivateKey.generate()
                self._write_pem(
                    "signing_mldsa65.key.pem",
                    self._mldsa_priv.private_bytes(
                        serialization.Encoding.PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    ),
                    private=True,
                )
                self._write_pem(
                    "signing_mldsa65.pub.pem",
                    self._mldsa_priv.public_key().public_bytes(
                        serialization.Encoding.PEM,
                        serialization.PublicFormat.SubjectPublicKeyInfo,
                    ),
                    private=False,
                )
            return self._mldsa_priv

    def get_public_bundle(self) -> dict[str, Any]:
        """Export public keys & key IDs (safe to publish to clients / webhook receivers)."""
        from cryptography.hazmat.primitives import serialization

        mlkem_priv, x25519_priv = self._ensure_vault_keys()
        mldsa_priv = self._ensure_signing_key()

        mldsa_pub_pem = mldsa_priv.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        mlkem_pub_pem = mlkem_priv.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        x25519_pub_pem = x25519_priv.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        return {
            "signing": {
                "algorithm": PQC_SIGN_ALG,
                "key_id": sha3_512_hex(mldsa_pub_pem)[:16],
                "public_key_pem": mldsa_pub_pem.decode("ascii"),
            },
            "vault": {
                "algorithm": HYBRID_VAULT_ALG,
                "key_id": sha3_512_hex(mlkem_pub_pem + x25519_pub_pem)[:16],
                "mlkem768_public_key_pem": mlkem_pub_pem.decode("ascii"),
                "x25519_public_key_pem": x25519_pub_pem.decode("ascii"),
            },
        }

    def seal_bytes(self, plaintext: bytes, *, context: str = "mpt-vault") -> dict[str, Any]:
        """Encrypt bytes using Hybrid X25519 + ML-KEM-768 + HKDF-SHA512 + AES-256-GCM."""
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import x25519
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF

        mlkem_priv, x25519_priv = self._ensure_vault_keys()
        mlkem_pub = mlkem_priv.public_key()
        recipient_x_pub = x25519_priv.public_key()
        recipient_x_raw = recipient_x_pub.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

        # 1. Post-quantum KEM encapsulation (FIPS 203 ML-KEM-768)
        ss_mlkem, mlkem_ct = mlkem_pub.encapsulate()

        # 2. Classical ephemeral X25519 ECDH
        eph_x_priv = x25519.X25519PrivateKey.generate()
        eph_x_raw = eph_x_priv.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        ss_x25519 = eph_x_priv.exchange(recipient_x_pub)

        # 3. Hybrid combiner (NIST SP 800-227 style): bind shared secrets + public shares + context
        salt = os.urandom(32)
        ikm = ss_mlkem + ss_x25519 + mlkem_ct + eph_x_raw + recipient_x_raw
        info = f"{HYBRID_VAULT_ALG}|v{_ENVELOPE_VERSION}|{context}".encode("utf-8")
        aes_key = HKDF(
            algorithm=hashes.SHA512(),
            length=32,
            salt=salt,
            info=info,
        ).derive(ikm)

        # 4. Authenticated encryption (AES-256-GCM) binding envelope metadata as AAD
        nonce = os.urandom(12)
        aad = json.dumps(
            {
                "v": _ENVELOPE_VERSION,
                "alg": HYBRID_VAULT_ALG,
                "ctx": context,
                "salt": _b64e(salt),
                "x25519_epk": _b64e(eph_x_raw),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext, aad)

        key_id = sha3_512_hex(
            mlkem_pub.public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            + recipient_x_pub.public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )[:16]

        return {
            "version": _ENVELOPE_VERSION,
            "alg": HYBRID_VAULT_ALG,
            "key_id": key_id,
            "context": context,
            "salt": _b64e(salt),
            "nonce": _b64e(nonce),
            "mlkem_ct": _b64e(mlkem_ct),
            "x25519_epk": _b64e(eph_x_raw),
            "ciphertext": _b64e(ciphertext),
        }

    def open_bytes(self, envelope: dict[str, Any]) -> bytes:
        """Decrypt and authenticate a Hybrid X25519 + ML-KEM-768 + AES-256-GCM envelope."""
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import x25519
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF

        if not isinstance(envelope, dict):
            raise ValueError("invalid PQC envelope: expected JSON object")
        if envelope.get("alg") != HYBRID_VAULT_ALG:
            raise ValueError(f"unsupported PQC envelope algorithm: {envelope.get('alg')}")
        if int(envelope.get("version", 0)) != _ENVELOPE_VERSION:
            raise ValueError(f"unsupported PQC envelope version: {envelope.get('version')}")

        mlkem_priv, x25519_priv = self._ensure_vault_keys()
        recipient_x_raw = x25519_priv.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

        context = str(envelope.get("context", "mpt-vault"))
        salt = _b64d(str(envelope["salt"]))
        nonce = _b64d(str(envelope["nonce"]))
        mlkem_ct = _b64d(str(envelope["mlkem_ct"]))
        eph_x_raw = _b64d(str(envelope["x25519_epk"]))
        ciphertext = _b64d(str(envelope["ciphertext"]))

        ss_mlkem = mlkem_priv.decapsulate(mlkem_ct)
        eph_x_pub = x25519.X25519PublicKey.from_public_bytes(eph_x_raw)
        ss_x25519 = x25519_priv.exchange(eph_x_pub)

        ikm = ss_mlkem + ss_x25519 + mlkem_ct + eph_x_raw + recipient_x_raw
        info = f"{HYBRID_VAULT_ALG}|v{_ENVELOPE_VERSION}|{context}".encode("utf-8")
        aes_key = HKDF(
            algorithm=hashes.SHA512(),
            length=32,
            salt=salt,
            info=info,
        ).derive(ikm)

        aad = json.dumps(
            {
                "v": _ENVELOPE_VERSION,
                "alg": HYBRID_VAULT_ALG,
                "ctx": context,
                "salt": _b64e(salt),
                "x25519_epk": _b64e(eph_x_raw),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

        return AESGCM(aes_key).decrypt(nonce, ciphertext, aad)

    def sign_mldsa65(self, message: bytes) -> tuple[str, str]:
        """Sign ``message`` with FIPS 204 ML-DSA-65; returns ``(b64_signature, key_id)``."""
        from cryptography.hazmat.primitives import serialization

        dsa_priv = self._ensure_signing_key()
        signature = dsa_priv.sign(message)
        pub_pem = dsa_priv.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        key_id = sha3_512_hex(pub_pem)[:16]
        return _b64e(signature), key_id

    def verify_mldsa65(
        self,
        message: bytes,
        b64_signature: str,
        *,
        public_key_pem: str | bytes | None = None,
    ) -> bool:
        """Verify a FIPS 204 ML-DSA-65 signature (returns False on invalid/tampered data)."""
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import serialization

        try:
            sig_bytes = _b64d(b64_signature)
            if public_key_pem is not None:
                raw_pem = (
                    public_key_pem.encode("ascii")
                    if isinstance(public_key_pem, str)
                    else public_key_pem
                )
                pub_key = serialization.load_pem_public_key(raw_pem)
            else:
                pub_key = self._ensure_signing_key().public_key()
            pub_key.verify(sig_bytes, message)
            return True
        except (InvalidSignature, ValueError, TypeError):
            return False


class PQCTLSAdapter(HTTPAdapter):
    """Requests HTTPAdapter enforcing TLS 1.3 (leveraging OpenSSL 3.5+ X25519MLKEM768)."""

    def __init__(self, *, strict_tls13: bool = True, **kwargs: Any):
        self._strict_tls13 = strict_tls13
        super().__init__(**kwargs)

    def init_poolmanager(self, *args: Any, **kwargs: Any):
        ctx = create_pqc_tls_context(strict_tls13=self._strict_tls13)
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)


def create_pqc_tls_context(*, strict_tls13: bool = True) -> ssl.SSLContext:
    """Create a hardened SSLContext targeting TLS 1.3 (OpenSSL 3.5+ negotiates X25519MLKEM768)."""
    ctx = ssl.create_default_context()
    if strict_tls13 and hasattr(ssl, "TLSVersion") and getattr(ssl, "HAS_TLSv1_3", False):
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    elif hasattr(ssl, "TLSVersion"):
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def create_pqc_requests_session(*, strict_tls13: bool = False) -> requests.Session:
    """Return a ``requests.Session`` configured with the PQC TLS adapter."""
    session = requests.Session()
    adapter = PQCTLSAdapter(strict_tls13=strict_tls13)
    session.mount("https://", adapter)
    return session


_KEYSTORE_LOCK = threading.Lock()
_DEFAULT_KEYSTORE: PQCKeystore | None = None


def get_pqc_keystore() -> PQCKeystore:
    global _DEFAULT_KEYSTORE
    with _KEYSTORE_LOCK:
        if _DEFAULT_KEYSTORE is None:
            _DEFAULT_KEYSTORE = PQCKeystore()
        return _DEFAULT_KEYSTORE


def set_pqc_keystore(keystore: PQCKeystore | None) -> None:
    global _DEFAULT_KEYSTORE
    with _KEYSTORE_LOCK:
        _DEFAULT_KEYSTORE = keystore
