import json
import secrets

from fastapi import Header, HTTPException, Request


def load_keys(directory):
    path = directory / "role-keys.json"
    roles = ("PMO", "产品", "开发")
    if not path.exists():
        with path.open("x", encoding="utf-8") as file:
            json.dump({role: secrets.token_urlsafe(32) for role in roles}, file,
                      ensure_ascii=False, indent=2)
    keys = json.loads(path.read_text(encoding="utf-8-sig"))
    if (set(keys) != set(roles) or len(set(keys.values())) != len(roles)
            or not all(isinstance(k, str) and k.isascii() and k.strip() for k in keys.values())):
        raise ValueError("请检查 role-keys.json 中的角色和访问码")
    return keys


def current_role(request: Request, authorization: str = Header("")):
    for role, key in request.app.state.role_keys.items():
        if secrets.compare_digest(authorization.encode(), f"Bearer {key}".encode()):
            return role
    raise HTTPException(403, "请提供有效的访问码")
