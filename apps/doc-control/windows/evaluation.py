"""Evaluation workspace for the Windows installer: created on first start so whoever installs
Krov Document Control can use it at once, without creating an account.

It makes a company workspace with two people (the owner, who writes documents, and a QA
approver, because nobody may approve their own work), imports the example QMS that ships
with the installer and has the QA approver certify the import. The people and their
passwords are kept in config.json and shown on the sign-in page of this computer only.
"""

import json
import secrets
import urllib.error
import urllib.request
import uuid
from pathlib import Path

COMPANY = "Example Orthopedic Instruments (evaluation)"
OWNER = {"name": "Alex Morgan", "role": "Owner / document author", "email": "alex.morgan@example.com"}
APPROVER = {"name": "Quinn Rivera", "role": "QA approver", "email": "quinn.rivera@example.com"}


class Api:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, token: str | None = None, body: dict | None = None,
             files: list | None = None, fields: dict | None = None, sig: str | None = None):
        headers = {"Accept": "application/json"}
        data = None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if sig:
            headers["x-signature-token"] = sig
        if files is not None:
            b = uuid.uuid4().hex
            parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                     for k, v in (fields or {}).items()]
            for name, filename, content in files:
                parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                             f"Content-Type: application/octet-stream\r\n\r\n".encode() + content + b"\r\n")
            parts.append(f"--{b}--\r\n".encode())
            data = b"".join(parts)
            headers["Content-Type"] = f"multipart/form-data; boundary={b}"
        elif body is not None or method == "POST":
            data = json.dumps(body or {}).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=300) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")[:500]

    def must(self, expected: tuple, *args, **kwargs):
        status, result = self.call(*args, **kwargs)
        if status not in expected:
            raise RuntimeError(f"{args[0]} {args[1]} -> {status}: {result}")
        return result


def password() -> str:
    return "Eval-" + secrets.token_urlsafe(9)


def create(api_base: str, samples: Path) -> dict:
    """Create the evaluation workspace; returns what the sign-in page shows."""
    api = Api(api_base)
    owner = dict(OWNER, password=password())
    approver = dict(APPROVER, password=password())
    owner_token = api.must((201,), "POST", "/api/v1/auth/signup", body={
        "organization": COMPANY, "name": owner["name"], "email": owner["email"], "password": owner["password"]})["access_token"]
    # 21 CFR Part 11 mode on from the start: full record history, tamper seals, signatures
    api.must((200,), "PUT", "/api/v1/compliance", owner_token, {"part11_enabled": True, "password": owner["password"]})
    api.must((200, 201), "POST", "/api/v1/users", owner_token, {
        "email": approver["email"], "display_name": approver["name"], "password": approver["password"], "roles": ["Approver"]})
    approver_token = api.must((200,), "POST", "/api/v1/auth/login", body={
        "email": approver["email"], "password": approver["password"]})["access_token"]

    manifest_path = samples / "qms-import-manifest.csv"
    if manifest_path.exists():
        manifest = manifest_path.read_bytes()
        batch = api.must((201,), "POST", "/api/v1/doc-control/imports", owner_token,
                         files=[("manifest", manifest_path.name, manifest)],
                         fields={"source_name": "Example QMS shipped with the evaluation copy"})
        pdfs = sorted((samples / "documents").glob("*.pdf"))
        for i in range(0, len(pdfs), 10):
            api.must((200,), "POST", f"/api/v1/doc-control/imports/{batch['id']}/files", owner_token,
                     files=[("files", p.name, p.read_bytes()) for p in pdfs[i:i + 10]])
        sig = api.must((201,), "POST", "/api/v1/signatures", approver_token, {
            "record_type": "imports", "record_id": batch["id"], "action": "certify",
            "password": approver["password"], "reason": "Example QMS loaded for evaluation"})
        api.must((200,), "POST", f"/api/v1/doc-control/imports/{batch['id']}/certify", approver_token,
                 {"note": "Example documents shipped with the evaluation copy."}, sig=sig["token"])

    return {"company": COMPANY, "users": [owner, approver]}
