#!/usr/bin/env python3
"""
pre-hd-keygen.py

Replicates the *style* of key/address generation used by the original
Bitcoin software (v0.1, 2009):

  * random 256-bit private key (OpenSSL RAND in the original; here the OS CSPRNG)
  * secp256k1 public key, UNCOMPRESSED (65 bytes, prefix 0x04)
  * address = Base58Check(0x00 || RIPEMD160(SHA256(pubkey)))
  * private key serialized the way OpenSSL's i2d_ECPrivateKey() does (DER),
    which is what v0.1 stored in wallet.dat
  * WIF (uncompressed, starts with '5') for use with modern tools

Usage:
    python3 pre-hd-keygen.py                  # generate a brand-new random keypair
    python3 pre-hd-keygen.py <64-hex-privkey> # show v0.1-style (uncompressed) form of a key
    python3 pre-hd-keygen.py --selftest       # verify against a known test vector

No third-party dependencies. NOT hardened for protecting real funds
(pure-Python EC math is not constant-time). Use for learning/recovery only.
"""

import hashlib
import json
import secrets
import sys

# ---------------------------------------------------------------------------
# secp256k1 parameters
# ---------------------------------------------------------------------------
P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
G = (GX, GY)


def point_add(p1, p2):
    """Add two affine points on secp256k1 (None = point at infinity)."""
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if p1 == p2:
        lam = (3 * x1 * x1) * pow(2 * y1, -1, P) % P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    y3 = (lam * (x1 - x3) - y1) % P
    return (x3, y3)


def scalar_mult(k, point=G):
    """Double-and-add scalar multiplication."""
    result = None
    addend = point
    while k:
        if k & 1:
            result = point_add(result, addend)
        addend = point_add(addend, addend)
        k >>= 1
    return result


# ---------------------------------------------------------------------------
# RIPEMD-160 (hashlib may lack it on OpenSSL 3, so fall back to pure Python)
# ---------------------------------------------------------------------------
def _rol(x, n):
    x &= 0xFFFFFFFF
    return ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF


_R1 = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
       7, 4, 13, 1, 10, 6, 15, 3, 12, 0, 9, 5, 2, 14, 11, 8,
       3, 10, 14, 4, 9, 15, 8, 1, 2, 7, 0, 6, 13, 11, 5, 12,
       1, 9, 11, 10, 0, 8, 12, 4, 13, 3, 7, 15, 14, 5, 6, 2,
       4, 0, 5, 9, 7, 12, 2, 10, 14, 1, 3, 8, 11, 6, 15, 13]
_R2 = [5, 14, 7, 0, 9, 2, 11, 4, 13, 6, 15, 8, 1, 10, 3, 12,
       6, 11, 3, 7, 0, 13, 5, 10, 14, 15, 8, 12, 4, 9, 1, 2,
       15, 5, 1, 3, 7, 14, 6, 9, 11, 8, 12, 2, 10, 0, 4, 13,
       8, 6, 4, 1, 3, 11, 15, 0, 5, 12, 2, 13, 9, 7, 10, 14,
       12, 15, 10, 4, 1, 5, 8, 7, 6, 2, 13, 14, 0, 3, 9, 11]
_S1 = [11, 14, 15, 12, 5, 8, 7, 9, 11, 13, 14, 15, 6, 7, 9, 8,
       7, 6, 8, 13, 11, 9, 7, 15, 7, 12, 15, 9, 11, 7, 13, 12,
       11, 13, 6, 7, 14, 9, 13, 15, 14, 8, 13, 6, 5, 12, 7, 5,
       11, 12, 14, 15, 14, 15, 9, 8, 9, 14, 5, 6, 8, 6, 5, 12,
       9, 15, 5, 11, 6, 8, 13, 12, 5, 12, 13, 14, 11, 8, 5, 6]
_S2 = [8, 9, 9, 11, 13, 15, 15, 5, 7, 7, 8, 11, 14, 14, 12, 6,
       9, 13, 15, 7, 12, 8, 9, 11, 7, 7, 12, 7, 6, 15, 13, 11,
       9, 7, 15, 11, 8, 6, 6, 14, 12, 13, 5, 14, 13, 13, 7, 5,
       15, 5, 8, 11, 14, 14, 6, 14, 6, 9, 12, 9, 12, 5, 15, 8,
       8, 5, 12, 9, 12, 5, 14, 6, 8, 13, 6, 5, 15, 13, 11, 11]
_K1 = [0x00000000, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xA953FD4E]
_K2 = [0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x7A6D76E9, 0x00000000]


def _f(j, x, y, z):
    if j < 16:
        return x ^ y ^ z
    if j < 32:
        return (x & y) | (~x & 0xFFFFFFFF & z)
    if j < 48:
        return (x | (~y & 0xFFFFFFFF)) ^ z
    if j < 64:
        return (x & z) | (y & (~z & 0xFFFFFFFF))
    return x ^ (y | (~z & 0xFFFFFFFF))


def _ripemd160_py(data: bytes) -> bytes:
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    msg = bytearray(data)
    bit_len = (len(data) * 8) & 0xFFFFFFFFFFFFFFFF
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    msg += bit_len.to_bytes(8, "little")

    for off in range(0, len(msg), 64):
        X = [int.from_bytes(msg[off + 4 * i: off + 4 * i + 4], "little") for i in range(16)]
        a1, b1, c1, d1, e1 = h
        a2, b2, c2, d2, e2 = h
        for j in range(80):
            t = (_rol(a1 + _f(j, b1, c1, d1) + X[_R1[j]] + _K1[j // 16], _S1[j]) + e1) & 0xFFFFFFFF
            a1, e1, d1, c1, b1 = e1, d1, _rol(c1, 10), b1, t
            t = (_rol(a2 + _f(79 - j, b2, c2, d2) + X[_R2[j]] + _K2[j // 16], _S2[j]) + e2) & 0xFFFFFFFF
            a2, e2, d2, c2, b2 = e2, d2, _rol(c2, 10), b2, t
        t = (h[1] + c1 + d2) & 0xFFFFFFFF
        h[1] = (h[2] + d1 + e2) & 0xFFFFFFFF
        h[2] = (h[3] + e1 + a2) & 0xFFFFFFFF
        h[3] = (h[4] + a1 + b2) & 0xFFFFFFFF
        h[4] = (h[0] + b1 + c2) & 0xFFFFFFFF
        h[0] = t
    return b"".join(x.to_bytes(4, "little") for x in h)


def ripemd160(data: bytes) -> bytes:
    try:
        return hashlib.new("ripemd160", data).digest()
    except (ValueError, TypeError):
        return _ripemd160_py(data)


# ---------------------------------------------------------------------------
# Hash / encoding helpers
# ---------------------------------------------------------------------------
B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def sha256(b: bytes) -> bytes:
    return hashlib.sha256(b).digest()


def hash160(b: bytes) -> bytes:
    return ripemd160(sha256(b))


def base58check(payload: bytes) -> str:
    data = payload + sha256(sha256(payload))[:4]
    num = int.from_bytes(data, "big")
    out = ""
    while num > 0:
        num, rem = divmod(num, 58)
        out = B58_ALPHABET[rem] + out
    leading_zeros = len(data) - len(data.lstrip(b"\x00"))
    return "1" * leading_zeros + out


# ---------------------------------------------------------------------------
# Bitcoin v0.1-style key material
# ---------------------------------------------------------------------------
def generate_private_key() -> int:
    """Random key in [1, N-1] (v0.1 used OpenSSL's EC_KEY_generate_key)."""
    return secrets.randbelow(N - 1) + 1


def uncompressed_pubkey(priv: int) -> bytes:
    x, y = scalar_mult(priv)
    return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def p2pkh_address(pubkey: bytes) -> str:
    return base58check(b"\x00" + hash160(pubkey))


def wif_uncompressed(priv: int) -> str:
    return base58check(b"\x80" + priv.to_bytes(32, "big"))


def openssl_der_privkey(priv: int, pubkey: bytes) -> bytes:
    """
    DER ECPrivateKey as produced by OpenSSL's i2d_ECPrivateKey() with the
    secp256k1 curve OID included (the CPrivKey blob stored in v0.1 wallet.dat).
    """
    return (
        bytes.fromhex("3074")                    # SEQUENCE, 116 bytes
        + bytes.fromhex("020101")                # version = 1
        + bytes.fromhex("0420") + priv.to_bytes(32, "big")  # OCTET STRING privkey
        + bytes.fromhex("a00706052b8104000a")    # [0] params: OID secp256k1
        + bytes.fromhex("a144034200") + pubkey   # [1] BIT STRING public key
    )


def build_record(priv: int) -> dict:
    pub = uncompressed_pubkey(priv)
    return {
        "style": "Bitcoin v0.1 (random key, uncompressed pubkey, P2PKH)",
        "private_key_hex": f"{priv:064x}",
        "wif_uncompressed": wif_uncompressed(priv),
        "public_key_uncompressed": pub.hex(),
        "hash160": hash160(pub).hex(),
        "address": p2pkh_address(pub),
        "openssl_der_privkey_hex": openssl_der_privkey(priv, pub).hex(),
    }


def selftest() -> bool:
    # Well-known vector: private key = 1, uncompressed pubkey
    rec = build_record(1)
    expected_addr = "1EHNa6Q4Jz2uvNExL497mE43ikXhwF6kZm"  # uncompressed, privkey 1
    expected_wif = "5HpHagT65TZzG1PH3CSu63k8DbpvD8s5ip4nEB3kEsreAnchuDf"
    ok = rec["address"] == expected_addr and rec["wif_uncompressed"] == expected_wif
    print(f"selftest address : {rec['address']} (expected {expected_addr})")
    print(f"selftest WIF     : {rec['wif_uncompressed']} (expected {expected_wif})")
    print("selftest result  :", "PASS" if ok else "FAIL")
    return ok


def main():
    args = sys.argv[1:]
    if args and args[0] == "--selftest":
        sys.exit(0 if selftest() else 1)

    if args:
        try:
            priv = int(args[0], 16)
        except ValueError:
            sys.exit("Private key must be 64 hex characters.")
        if not (1 <= priv < N):
            sys.exit("Private key out of range for secp256k1.")
    else:
        priv = generate_private_key()

    print(json.dumps(build_record(priv), indent=2))


if __name__ == "__main__":
    main()