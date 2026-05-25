import base64
import json
import unittest

from scripts.gen_jwt import build_jwt


def _decode_b64url(text: str) -> dict:
    padding = "=" * ((4 - len(text) % 4) % 4)
    raw = base64.urlsafe_b64decode((text + padding).encode("utf-8"))
    return json.loads(raw.decode("utf-8"))  # type: ignore[no-any-return]


class JwtGeneratorTests(unittest.TestCase):
    def test_build_jwt_claims(self):
        token = build_jwt(
            secret="secret",
            issuer="issuer",
            audience="aud",
            scopes=["decisions:write", "audit:read"],
            tenants=["bank-a"],
            subject="tester",
            expires_in=60,
        )
        parts = token.split(".")
        self.assertEqual(len(parts), 3)

        header = _decode_b64url(parts[0])
        payload = _decode_b64url(parts[1])

        self.assertEqual(header["alg"], "HS256")
        self.assertEqual(payload["iss"], "issuer")
        self.assertEqual(payload["aud"], "aud")
        self.assertEqual(payload["sub"], "tester")
        self.assertEqual(payload["scope"], "decisions:write audit:read")
        self.assertEqual(payload["tenants"], ["bank-a"])


if __name__ == "__main__":
    unittest.main()
