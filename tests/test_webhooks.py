import hashlib
import hmac
import json
import time
import unittest

from unforged import WebhookSignatureError, webhooks

SECRET = "whsec_test"
BODY = json.dumps({"id": "evt_1", "type": "job.completed", "created_at": "2026-10-12T12:00:00Z", "data": {"job_id": "inv-1"}}).encode()


def sign(body: bytes, t: int, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), str(t).encode() + b"." + body, hashlib.sha256).hexdigest()


class WebhookTest(unittest.TestCase):
    def test_a_good_signature_gives_the_event(self):
        t = int(time.time())
        event = webhooks.construct_event(BODY, f"t={t},v1={sign(BODY, t)}", SECRET)
        self.assertEqual((event.id, event.type, event.data["job_id"]), ("evt_1", "job.completed", "inv-1"))

    def test_any_v1_may_match(self):
        t = int(time.time())
        webhooks.verify_signature(BODY, f"t={t},v1={'0' * 64},v1={sign(BODY, t)}", SECRET)

    def test_refused(self):
        t = int(time.time())
        for header in [
            None,
            "",
            f"v1={sign(BODY, t)}",
            f"t={t}",
            f"t={t},v1={sign(BODY, t, 'whsec_other')}",
            f"t={t - 600},v1={sign(BODY, t - 600)}",
        ]:
            with self.assertRaises(WebhookSignatureError):
                webhooks.verify_signature(BODY, header, SECRET)
        with self.assertRaises(WebhookSignatureError):
            webhooks.verify_signature(BODY.replace(b"inv-1", b"inv-2"), f"t={t},v1={sign(BODY, t)}", SECRET)

    def test_a_malformed_signature_is_refused_not_a_type_error(self):
        t = int(time.time())
        for v1 in ["", "abc", "Z" * 64, sign(BODY, t).upper(), "é" * 64, sign(BODY, t) + "0"]:
            with self.assertRaises(WebhookSignatureError):
                webhooks.verify_signature(BODY, f"t={t},v1={v1}", SECRET)

    def test_the_receiver_example_refuses_to_start_without_a_secret(self):
        import os
        import subprocess
        import sys

        here = os.path.dirname(os.path.abspath(__file__))
        example = os.path.join(os.path.dirname(here), "examples", "online", "12_webhook_receiver.py")
        env = {k: v for k, v in os.environ.items() if k != "UNFORGED_WEBHOOK_SECRET"}
        env["PYTHONPATH"] = os.path.join(os.path.dirname(here), "src")
        run = subprocess.run([sys.executable, example, "8000"], env=env, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("UNFORGED_WEBHOOK_SECRET", run.stderr)


if __name__ == "__main__":
    unittest.main()
