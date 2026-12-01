"""One local owner, or verified Cloudflare Access identities for invited users."""
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import jwt
from fastapi import HTTPException, Request


@dataclass(frozen=True)
class Identity:
    owner: str
    email: str


class Authenticator:
    def __init__(self, cfg):
        self.cfg = cfg
        self.keys = None
        if cfg.auth_mode not in {"local", "cloudflare"}:
            raise ValueError("LOOKUP_AUTH_MODE must be local or cloudflare")
        if cfg.auth_mode == "cloudflare":
            domain = cfg.cf_team_domain.removeprefix("https://").rstrip("/")
            if not re.fullmatch(r"[a-zA-Z0-9-]+\.cloudflareaccess\.com", domain):
                raise ValueError("Configure LOOKUP_CF_TEAM_DOMAIN as your team.cloudflareaccess.com hostname")
            if not cfg.cf_audience or not cfg.allowed_emails.strip():
                raise ValueError("Public mode requires LOOKUP_CF_AUDIENCE and LOOKUP_ALLOWED_EMAILS")
            self.issuer = "https://" + domain
            self.keys = jwt.PyJWKClient(self.issuer + "/cdn-cgi/access/certs", timeout=5)

    def identity(self, request: Request) -> Identity:
        if self.cfg.auth_mode == "local":
            if (request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
                    or request.headers.get("cf-access-jwt-assertion")
                    or request.headers.get("cf-connecting-ip")):
                raise HTTPException(403, "Public sharing requires Cloudflare Access mode.")
            return Identity("local-owner", "Local owner")
        token = request.headers.get("cf-access-jwt-assertion", "")
        if not token:
            raise HTTPException(401, "Sign in through the invited-user URL.")
        try:
            key = self.keys.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], audience=self.cfg.cf_audience,
                                issuer=self.issuer, options={"require": ["exp", "iat", "iss", "aud", "sub", "email"]})
            email = claims["email"].strip().casefold()
            allowed = {item.strip().casefold() for item in self.cfg.allowed_emails.split(",")}
            if email not in allowed:
                raise HTTPException(403, "This email address is not invited.")
            return Identity("access:" + claims["sub"], email)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(401, "Your sign-in could not be verified. Sign in again.") from exc


def same_origin(request: Request):
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    origin = request.headers.get("origin")
    if (request.headers.get("sec-fetch-site") == "cross-site"
            or (origin and urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower())):
        raise HTTPException(403, "Submit requests from this application.")
