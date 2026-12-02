"""
Spike 2：验证 API Key 7 天过期 + 作废/重生成 + scope 校验的核心逻辑。
对应设计文档 §4.3 / §4.5。纯标准库，无外部依赖，可直接运行验证。
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

KEY_TTL_DAYS = 7
KEY_PREFIX_LEN = 8          # sk- 之后展示 8 位


def generate_key() -> str:
    """生成明文 key：sk- + 32 字节 base64url 随机"""
    return "sk-" + secrets.token_urlsafe(32)


def hash_key(raw: str) -> str:
    """完整 key 绝不落库，只存 SHA-256 哈希"""
    return hashlib.sha256(raw.encode()).hexdigest()


def key_prefix(raw: str) -> str:
    return raw[: len("sk-") + KEY_PREFIX_LEN]


class ApiKeyStore:
    """模拟 api_key 表（内存版），校验逻辑与设计文档一致"""

    def __init__(self):
        self.rows = {}

    def create(self, user_id, name, scopes, now):
        raw = generate_key()
        rec = {
            "user_id": user_id,
            "name": name,
            "key_prefix": key_prefix(raw),
            "key_hash": hash_key(raw),
            "scopes": set(scopes),
            "status": "active",
            "expires_at": now + timedelta(days=KEY_TTL_DAYS),
        }
        self.rows[rec["key_hash"]] = rec
        return raw, rec

    def introspect(self, raw, now, required_scopes):
        """校验：active → 未过期 → scope 覆盖。返回 (ok, reason, rec)"""
        rec = self.rows.get(hash_key(raw))
        if rec is None:
            return False, "invalid", None
        if rec["status"] != "active":
            return False, "revoked", rec
        if rec["expires_at"] <= now:
            return False, "api_key_expired", rec
        if not set(required_scopes) <= rec["scopes"]:
            return False, "insufficient_scope", rec
        return True, "ok", rec

    def revoke(self, raw):
        rec = self.rows.get(hash_key(raw))
        if rec:
            rec["status"] = "revoked"

    def rotate(self, user_id, name, scopes, now, old_raw):
        """重生成：签发新 key，旧 key 立即作废"""
        self.revoke(old_raw)
        return self.create(user_id, name, scopes, now)


def main():
    now = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)
    store = ApiKeyStore()

    raw, rec = store.create("u-1", "我的笔记本", ["sales:rw", "research:rw"], now)
    print("=== 生成 ===")
    print(f"明文(仅返回一次)  : {raw}")
    print(f"key_prefix(可展示) : {rec['key_prefix']}")
    print(f"key_hash(落库)     : {rec['key_hash'][:16]}...")
    print(f"expires_at         : {rec['expires_at'].isoformat()}")

    cases = [
        ("有效期内 + scope 匹配", store.introspect(raw, now, ["sales:rw"])),
        ("scope 不足(video:rw)", store.introspect(raw, now, ["video:rw"])),
        ("第 7 天整(到期边界)", store.introspect(raw, now + timedelta(days=7), ["sales:rw"])),
        ("7 天 + 1 秒(过期)", store.introspect(raw, now + timedelta(days=7, seconds=1), ["sales:rw"])),
    ]
    print("\n=== 校验场景 ===")
    for name, (ok, reason, _) in cases:
        print(f"[{name}] ok={ok} reason={reason}")

    store.revoke(raw)
    ok, reason, _ = store.introspect(raw, now, ["sales:rw"])
    print(f"[作废后]             ok={ok} reason={reason}")

    new_raw, new_rec = store.rotate("u-1", "我的笔记本", ["sales:rw"], now, raw)
    ok_old, _, _ = store.introspect(raw, now, ["sales:rw"])
    ok_new, r_new, _ = store.introspect(new_raw, now, ["sales:rw"])
    print(f"[重生成后] 旧 key 有效={ok_old}, 新 key 有效={ok_new}({r_new})")
    print(f"           新 prefix={new_rec['key_prefix']}, 新 expires_at={new_rec['expires_at'].isoformat()}")


if __name__ == "__main__":
    main()
