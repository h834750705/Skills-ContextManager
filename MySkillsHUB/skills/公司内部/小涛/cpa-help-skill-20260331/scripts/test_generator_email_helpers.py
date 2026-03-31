import unittest
import base64
import json

import _core


class GeneratorEmailHelperTests(unittest.TestCase):
    def setUp(self):
        _core._LAST_OTP_CODE_BY_EMAIL.clear()

    def test_parse_generator_email_from_primary_span(self):
        html = '<span id="email_ch_text">foo.bar@example.com</span>'
        self.assertEqual(_core._parse_generator_email(html), "foo.bar@example.com")

    def test_parse_generator_email_from_user_and_domain_fields(self):
        html = '<input id="userName" value="Alice_1"><input id="domainName2" value="mail.tm">'
        self.assertEqual(_core._parse_generator_email(html), "Alice_1@mail.tm")

    def test_build_generator_surl_sanitizes_username(self):
        self.assertEqual(
            _core._build_generator_surl("Foo+Bar%1@Example.COM"),
            "example.com/foobar1",
        )

    def test_resolve_generator_surl_prefers_service_id(self):
        self.assertEqual(
            _core._resolve_generator_surl("a@b.com", "mail.tm/user_123"),
            "mail.tm/user_123/",
        )

    def test_extract_verification_code_prefers_openai_context(self):
        content = "Your ChatGPT code is 654321. Ignore random 123456 from footer."
        self.assertEqual(_core._extract_verification_code(content), "654321")

    def test_extract_verification_codes_returns_all_candidates_in_order(self):
        content = "Your ChatGPT code is 111111. Another line: Your ChatGPT code is 222222."
        self.assertEqual(
            _core._extract_verification_codes(content),
            ["111111", "222222"],
        )

    def test_mark_otp_code_as_seen_skips_duplicate_for_same_email(self):
        self.assertTrue(_core._mark_otp_code_as_seen("a@test.com", "111111"))
        self.assertFalse(_core._mark_otp_code_as_seen("a@test.com", "111111"))
        self.assertTrue(_core._mark_otp_code_as_seen("a@test.com", "222222"))

    def test_resolve_continue_url_prefers_first_payload_with_value(self):
        payload1 = {"continue_url": "/foo"}
        payload2 = {"continue_url": "/bar"}
        self.assertEqual(
            _core._resolve_continue_url(payload1, payload2),
            "https://auth.openai.com/foo",
        )

    def test_resolve_continue_url_uses_default_when_missing(self):
        self.assertEqual(
            _core._resolve_continue_url({}, None, default="https://auth.openai.com/about-you"),
            "https://auth.openai.com/about-you",
        )

    def test_resolve_continue_url_supports_nested_fields(self):
        payload = {
            "data": {
                "flow": {
                    "redirect_url": "/sign-in-with-chatgpt/codex/consent"
                }
            }
        }
        self.assertEqual(
            _core._resolve_continue_url(payload),
            "https://auth.openai.com/sign-in-with-chatgpt/codex/consent",
        )

    def test_extract_continue_url_from_html_prefers_consent_path(self):
        html = """
        <html><body>
        <script>
        window.__NEXT_DATA__={"props":{"pageProps":{"continue_url":"\\/sign-in-with-chatgpt\\/codex\\/consent"}}}
        </script>
        </body></html>
        """
        self.assertEqual(
            _core._extract_continue_url_from_html(html),
            "https://auth.openai.com/sign-in-with-chatgpt/codex/consent",
        )

    def test_extract_continue_url_from_html_ignores_static_assets(self):
        html = """
        <html><head>
        <link rel="icon" href="https://auth-cdn.oaistatic.com/assets/favicon-hQZ_bs-n.svg" />
        </head><body>
        <a href="/sign-in-with-chatgpt/codex/consent">continue</a>
        </body></html>
        """
        self.assertEqual(
            _core._extract_continue_url_from_html(html),
            "https://auth.openai.com/sign-in-with-chatgpt/codex/consent",
        )

    def test_extract_continue_url_from_html_ignores_static_url_fields(self):
        html = '{"url":"https:\\/\\/auth-cdn.oaistatic.com\\/assets\\/favicon-hQZ_bs-n.svg"}'
        self.assertEqual(_core._extract_continue_url_from_html(html), "")

    def test_extract_continue_url_from_html_supports_generic_phone_paths(self):
        html = '<script>window.x="/api/accounts/onboarding/phone/skip";</script>'
        self.assertEqual(
            _core._extract_continue_url_from_html(html),
            "https://auth.openai.com/api/accounts/onboarding/phone/skip",
        )

    def test_extract_flow_paths_from_html_finds_relevant_candidates(self):
        html = '<a href="/api/accounts/phone/skip">skip</a><a href="/sign-in-with-chatgpt/codex/consent">go</a>'
        paths = _core._extract_flow_paths_from_html(html)
        self.assertIn("/api/accounts/phone/skip", paths)
        self.assertIn("/sign-in-with-chatgpt/codex/consent", paths)

    def test_extract_workspace_id_from_auth_cookie_reads_workspaces(self):
        payload = {"workspaces": [{"id": "ws_from_list"}]}
        cookie = f"{self._b64url_json(payload)}.sig"
        self.assertEqual(
            _core._extract_workspace_id_from_auth_cookie(cookie),
            "ws_from_list",
        )

    def test_extract_workspace_id_from_auth_cookie_falls_back_to_auth_claims(self):
        seg0 = self._b64url_json({"foo": "bar"})
        seg1 = self._b64url_json(
            {"https://api.openai.com/auth": {"workspace_id": "ws_from_claims"}}
        )
        cookie = f"{seg0}.{seg1}.sig"
        self.assertEqual(
            _core._extract_workspace_id_from_auth_cookie(cookie),
            "ws_from_claims",
        )

    def test_extract_workspace_id_from_auth_cookie_returns_none_for_invalid_cookie(self):
        self.assertIsNone(_core._extract_workspace_id_from_auth_cookie("not-a-cookie"))

    @staticmethod
    def _b64url_json(obj: dict) -> str:
        raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


if __name__ == "__main__":
    unittest.main()
