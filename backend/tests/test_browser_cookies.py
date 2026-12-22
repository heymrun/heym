"""The cookies of a browser agent: every export is read, and only its own sites are kept."""

from unittest import TestCase

from fastapi import HTTPException

from app.api.credentials import (
    get_masked_value,
    get_public_credential_fields,
    merge_credential_config_for_update,
    validate_credential_config,
)
from app.db.models import CredentialType
from app.services.chat_browser.cookies import (
    MAX_COOKIES,
    BrowserSessionError,
    cookies_to_keep,
    parse_cookies,
    secret_values,
    session_address,
)
from app.services.chat_browser.scope import without_site

_ADDRESS = "https://app.shop.example/orders"
_TYPE = CredentialType.browser_session


class AddressTests(TestCase):
    def test_a_text_for_the_model_keeps_the_path_and_not_the_site(self) -> None:
        for given, wanted in (
            ("Opening https://app.shop.example/orders?p=2", "Opening /orders?p=2"),
            ("https://www.shop.example:8443/a and //cdn.shop.example/b", "/a and ///b"),
            ("APP.SHOP.EXAMPLE did not answer.", "the website did not answer."),
            ("https://shop.example", "the website"),
            ("See https://shop.example.evil.test/x", "See https://shop.example.evil.test/x"),
            ("See https://my-shop.example/x", "See https://my-shop.example/x"),
            ("Mail info@partner.test", "Mail info@partner.test"),
        ):
            with self.subTest(given):
                self.assertEqual(without_site(given, _ADDRESS), wanted)
        self.assertEqual(without_site("http://127.0.0.1:80/a", "http://127.0.0.1:80/b"), "/a")


class ParseTests(TestCase):
    def _one(self, **cookie: object) -> dict | None:
        found = parse_cookies([{"name": "sid", "value": "1", **cookie}], _ADDRESS)
        return found[0] if found else None

    def test_the_exports_people_have(self) -> None:
        for label, given, wanted in (
            (
                "extension",
                {
                    "domain": ".shop.example",
                    "expirationDate": 1893456000.5,
                    "hostOnly": False,
                    "httpOnly": True,
                    "path": "/",
                    "sameSite": "no_restriction",
                    "secure": True,
                    "session": False,
                    "storeId": "0",
                },
                {
                    "domain": ".shop.example",
                    "expires": 1893456000.5,
                    "httpOnly": True,
                    "sameSite": "None",
                    "secure": True,
                },
            ),
            (
                "extension, one host",
                {"domain": "app.shop.example", "hostOnly": True, "sameSite": "unspecified"},
                {"domain": "app.shop.example"},
            ),
            (
                "playwright",
                {"domain": "app.shop.example", "path": "/a", "expires": -1, "sameSite": "Lax"},
                {"domain": "app.shop.example", "path": "/a", "sameSite": "Lax"},
            ),
            ("selenium", {"expiry": 1893456000}, {"expires": 1893456000.0}),
            ("milliseconds", {"expires": 1893456000000}, {"expires": 1893456000.0}),
            ("a date", {"expires": "2030-01-01T00:00:00Z"}, {"expires": 1893456000.0}),
            ("name and value only", {}, {"domain": "app.shop.example"}),
            ("an address", {"url": "https://id.example/x"}, {"domain": "id.example"}),
            ("firefox", {"partitionKey": {"topLevelSite": "https://a.example"}}, None),
        ):
            with self.subTest(label):
                cookie = self._one(**given)
                assert cookie is not None
                if wanted is None:
                    self.assertEqual(cookie["partitionKey"], "https://a.example")
                    continue
                rest = {
                    "domain": "app.shop.example",
                    "path": "/",
                    "secure": False,
                    "httpOnly": False,
                    **wanted,
                }
                self.assertEqual(cookie, {"name": "sid", "value": "1", **rest})

    def test_an_array_a_saved_state_and_text_are_read_alike(self) -> None:
        cookies = [{"name": "sid", "value": "1"}]
        text = '[{"name": "sid", "value": "1"}]'
        for given in (cookies, {"cookies": cookies, "origins": []}, text, f'{{"cookies": {text}}}'):
            self.assertEqual(len(parse_cookies(given, _ADDRESS)), 1)
        for given in ("sid=1", "{", None, 5, {"sid": "1"}):
            with self.assertRaises(BrowserSessionError):
                parse_cookies(given, _ADDRESS)

    def test_cookies_without_a_value_and_ones_chromium_refuses_are_left_out(self) -> None:
        for cookie in (
            {"value": None},
            {"value": ""},
            {"value": "  "},
            {"value": True},
            {"value": "a;b"},
            {"value": "a\nb"},
            {"value": "x" * 5000},
            {"name": ""},
            {"name": "a b"},
            {"name": None},
            {"domain": "not a host"},
            {"path": "x"},
        ):
            with self.subTest(cookie):
                self.assertIsNone(self._one(**cookie))
        self.assertEqual(parse_cookies([None, "x", []], _ADDRESS), [])

    def test_a_cookie_chromium_would_drop_is_put_right(self) -> None:
        # Not secure and for every site: refused as it is.
        self.assertNotIn("sameSite", self._one(sameSite="None") or {})
        cookie = self._one(name="__Host-sid", domain=".app.shop.example", path="/a") or {}
        self.assertEqual(
            (cookie["domain"], cookie["path"], cookie["secure"]), ("app.shop.example", "/", True)
        )

    def test_the_same_cookie_twice_counts_once_and_there_is_a_limit(self) -> None:
        twice = [{"name": "sid", "value": "1"}, {"name": "sid", "value": "2"}]
        self.assertEqual([c["value"] for c in parse_cookies(twice, _ADDRESS)], ["2"])
        many = [{"name": f"c{n}", "value": "1"} for n in range(MAX_COOKIES + 1)]
        with self.assertRaises(BrowserSessionError):
            parse_cookies(many, _ADDRESS)

    def test_addresses(self) -> None:
        self.assertEqual(session_address(" shop.example/a "), "https://shop.example/a")
        for bad in ("", "ftp://a.example", "https://", "https://a:b@c.example", "https://[x", None):
            with self.subTest(bad), self.assertRaises(BrowserSessionError):
                session_address(bad)


class KeepTests(TestCase):
    def test_only_the_agents_own_sites_and_only_real_values_are_kept(self) -> None:
        saved = parse_cookies(
            [{"name": "sid", "value": "1"}, {"name": "sso", "value": "1", "domain": "id.example"}],
            _ADDRESS,
        )
        jar = [
            {"name": "sid", "value": "2", "domain": ".shop.example", "path": "/", "expires": -1},
            {"name": "gone", "value": "", "domain": "shop.example", "path": "/"},
            {"name": "sso", "value": "2", "domain": "login.id.example", "path": "/"},
            {"name": "track", "value": "2", "domain": ".ads.example", "path": "/"},
            "nonsense",
        ]
        kept = cookies_to_keep(jar, _ADDRESS, saved)
        self.assertEqual([(c["name"], c["value"]) for c in kept], [("sid", "2"), ("sso", "2")])

    def test_what_is_not_a_list_of_cookies_keeps_nothing(self) -> None:
        for jar in (None, [], {}, "x", [{"name": "a"}]):
            self.assertEqual(cookies_to_keep(jar, _ADDRESS, []), [])

    def test_only_long_hidden_values_are_secrets(self) -> None:
        token = "a1b2c3d4e5f6a7b8"
        jar = [
            {"name": "a", "value": token, "httpOnly": True},
            {"name": "b", "value": token + "x", "httpOnly": False},
            {"name": "c", "value": "dark", "httpOnly": True},
            {"name": "d", "value": None, "httpOnly": True},
            5,
        ]
        self.assertEqual(secret_values(jar), {token})
        self.assertEqual(secret_values(None), set())


class CredentialTests(TestCase):
    def _config(self) -> dict:
        config = {
            "base_url": "app.shop.example/orders",
            "cookies": '[{"name": "sid", "value": "s3cret-value", "storeId": "0"}, {"name": "x"}]',
            "extra": "x",
        }
        validate_credential_config(_TYPE, config)
        return config

    def test_it_is_stored_in_one_spelling(self) -> None:
        config = self._config()
        self.assertEqual(set(config), {"base_url", "cookies"})
        self.assertEqual(config["base_url"], _ADDRESS)
        self.assertEqual([cookie["name"] for cookie in config["cookies"]], ["sid"])

    def test_both_values_are_needed(self) -> None:
        cookies = [{"name": "sid", "value": "1"}]
        for config in (
            {"base_url": _ADDRESS},
            {"base_url": _ADDRESS, "cookies": []},
            {"base_url": _ADDRESS, "cookies": [{"name": "sid", "value": ""}]},
            {"cookies": cookies},
            {"base_url": "https://a:b@c.example", "cookies": cookies},
        ):
            with self.subTest(config), self.assertRaises(HTTPException) as refused:
                validate_credential_config(_TYPE, config)
            self.assertEqual(refused.exception.status_code, 400)

    def test_nothing_that_describes_it_holds_a_cookie(self) -> None:
        config = self._config()
        shown = f"{get_masked_value(_TYPE, config)} {get_public_credential_fields(_TYPE, config)}"
        self.assertIn("app.shop.example (1 cookie)", shown)
        self.assertNotIn("s3cret", shown)
        self.assertNotIn("sid", shown)

    def test_a_blank_field_keeps_what_is_stored(self) -> None:
        stored = self._config()
        moved = merge_credential_config_for_update(
            _TYPE, stored, {"base_url": "https://shop.example", "cookies": ""}
        )
        self.assertEqual(moved, {"base_url": "https://shop.example", "cookies": stored["cookies"]})
        fresh = [{"name": "sid", "value": "2"}]
        renewed = merge_credential_config_for_update(_TYPE, stored, {"cookies": fresh})
        self.assertEqual(renewed, {"base_url": _ADDRESS, "cookies": fresh})
