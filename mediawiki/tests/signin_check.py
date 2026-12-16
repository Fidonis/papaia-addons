#!/usr/bin/env python3
"""Sign-in checks for the mediawiki add-on, in the browser's way.

Runs against a wiki started by run.sh with local login off and tools/oidc_provider.py as its
identity provider. The provider signs in one person without asking and refuses every callback
the add-on's Keycloak client (integration/infra/keycloak/mediawiki.json) does not name, so a
wiki that sends another address fails here as it does at Keycloak.

  --mode auto     the wiki sends the visitor to the provider by itself (MW_AUTO_LOGIN=true)
  --mode button   the visitor stays at the wiki and asks for the login page (MW_AUTO_LOGIN=false)
  --mcp           also signs in through the MCP server: registration, the wiki's consent page,
                  token, and a tool call as the signed-in person

Standard library only. Exit status 0 when every check passes.
"""

import argparse
import base64
import hashlib
import html
import html.parser
import http.cookiejar
import json
import re
import secrets
import socket
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

CALLBACK = "/index.php/Special:PluggableAuthLogin"
# Special:RecentChanges as the wiki itself names it.
RECENT_CHANGES = {"en": "Special:RecentChanges", "de": "Spezial:Letzte_Änderungen"}
MCP_CALLBACK = "http://localhost:3080/api/mcp/MediaWiki/oauth/callback"


class Forms(html.parser.HTMLParser):
    """The forms of a page: action, method, fields, and the submit buttons with a name."""

    def __init__(self, page: str):
        super().__init__()
        self.forms = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self.forms.append({"action": a.get("action", ""), "method": a.get("method", "get").lower(),
                               "fields": {}, "buttons": {}})
        elif self.forms and tag in ("input", "button") and a.get("name"):
            kind = a.get("type", "submit" if tag == "button" else "text")
            if kind == "submit":
                self.forms[-1]["buttons"][a["name"]] = a.get("value", "")
            elif kind not in ("checkbox", "radio") or "checked" in a:
                self.forms[-1]["fields"][a["name"]] = a.get("value", "")


class Browser:
    """Keeps cookies and follows redirects one by one, so every address on the way can be checked."""

    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        context = ssl.create_default_context()
        context.check_hostname = False  # the wiki and the provider have certificates of this run
        context.verify_mode = ssl.CERT_NONE

        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None

        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), urllib.request.HTTPSHandler(context=context), Stay)
        self.trail = []

    def once(self, url, data=None, headers=None):
        request = urllib.request.Request(url, data=data, headers=headers or {})
        try:
            with self.opener.open(request, timeout=60) as answer:
                return answer.status, answer.headers, answer.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read().decode("utf-8", "replace")

    def open(self, url, data=None, stop=None):
        """Returns (status, page, address) after the last redirect, or at an address starting with `stop`."""
        for _ in range(20):
            url = urllib.parse.quote(url, safe="%/:=&?~#+!$,;'@()*[]")
            self.trail.append(url)
            if stop and url.startswith(stop):
                return 0, "", url
            status, headers, page = self.once(url, data)
            if status not in (301, 302, 303, 307, 308):
                return status, page, url
            url, data = urllib.parse.urljoin(url, headers["Location"]), None if status != 307 else data
        raise SystemExit("too many redirects:\n" + "\n".join(u[:230] for u in self.trail[:9]))

    def submit(self, page, url, button=None, stop=None):
        """Sends the form that has the button; without one, the first form with a button."""
        for form in Forms(page).forms:
            names = [n for n in form["buttons"] if button is None or n.startswith(button)]
            if not names:
                continue
            fields = {**form["fields"], names[0]: form["buttons"][names[0]]}
            target = urllib.parse.urljoin(url, html.unescape(form["action"]))
            if form["method"] == "post":
                return self.open(target, urllib.parse.urlencode(fields).encode(), stop)
            return self.open(f"{target.partition('?')[0]}?{urllib.parse.urlencode(fields)}", None, stop)
        raise SystemExit(f"no form with the button {button} at {url}")

    def whoami(self):
        _, _, body = self.once(
            f"{self.base}/api.php?action=query&meta=userinfo&uiprop=groups&format=json&formatversion=2")
        return json.loads(body).get("query", {}).get("userinfo", {})

    def callbacks(self):
        """The callback of every request the wiki sent the browser to the provider with."""
        return [urllib.parse.parse_qs(urllib.parse.urlsplit(u).query).get("redirect_uri", [""])[0]
                for u in self.trail if "/protocol/openid-connect/auth?" in u]


class Checks:
    def __init__(self):
        self.passed = self.failed = 0

    def ok(self, name, condition, detail=""):
        if condition:
            self.passed += 1
            print(f"  ok    {name}")
        else:
            self.failed += 1
            print(f"  FAIL  {name} {detail}")


def browser_sign_in(checks, args):
    browser = Browser(args.base)
    if args.mode == "auto":
        status, page, url = browser.open(args.base + "/")
    else:
        status, page, url = browser.open(args.base + "/")
        checks.ok("without auto login, the visitor stays at the wiki", not browser.callbacks(), str(browser.trail))
        login = (re.findall(r'id="mw-content-text".*?href="([^"]*)"', page, re.DOTALL) or [""])[0]
        checks.ok("that page links to the login page", bool(login), page[:300])
        status, page, url = browser.open(urllib.parse.urljoin(url, html.unescape(login)))
        if not browser.callbacks():  # a login page with the button; with one provider the wiki skips it
            status, page, url = browser.submit(page, url, "pluggableauthlogin")
    checks.ok("the provider is asked once, with the callback its client names",
              browser.callbacks() == [args.base + CALLBACK], str(browser.callbacks()))
    checks.ok("the sign-in ends at a page of the wiki", status == 200 and url.startswith(args.base),
              f"{status} {url} {page[:300]}")
    info = browser.whoami()
    checks.ok(f"the browser is signed in as {args.user}", info.get("name", "").lower() == args.user.lower(), str(info))
    checks.ok("the groups of the token are the person's groups in the wiki",
              set(args.groups.split(",")) <= set(info.get("groups", [])), str(info))
    _, page, _ = browser.open(args.base + "/index.php/Special:SpecialPages")
    name = urllib.parse.quote(RECENT_CHANGES[args.lang], safe=":")
    checks.ok(f"links to special pages keep the wiki's language ({RECENT_CHANGES[args.lang]})",
              f'href="/index.php/{name}"' in page)
    return browser


def mcp_sign_in(checks, args, browser):
    """An MCP client's sign-in (OAuth 2.1 with dynamic registration) and one call of a tool."""
    mcp = args.base + "/mcp"

    def call(url, data=None, token="", form=False):
        headers = {"Accept": "application/json, text/event-stream"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
            data = (urllib.parse.urlencode(data) if form else json.dumps(data)).encode()
        status, head, body = Browser(args.base).once(url, data, headers)
        if "text/event-stream" in head.get("Content-Type", ""):
            body = "".join(line[5:] for line in body.splitlines() if line.startswith("data:"))
        return status, head, json.loads(body) if body.strip().startswith("{") else body

    def rpc(method, params, token, number=1):
        return call(mcp, {"jsonrpc": "2.0", "id": number, "method": method, "params": params}, token)

    status, head, _ = rpc("tools/list", {}, "")
    checks.ok("the MCP server refuses a call without a sign-in", status == 401, str(status))
    challenge = head.get("WWW-Authenticate", "")
    resource = challenge.partition('resource_metadata="')[2].partition('"')[0]
    _, _, resource_data = call(resource)
    server = resource_data["authorization_servers"][0].rstrip("/")
    parts = urllib.parse.urlsplit(server)
    _, _, meta = call(f"{parts.scheme}://{parts.netloc}/.well-known/oauth-authorization-server{parts.path}")
    if not isinstance(meta, dict):
        _, _, meta = call(f"{server}/.well-known/oauth-authorization-server")
    status, _, client = call(meta["registration_endpoint"], {
        "client_name": "sign-in check", "redirect_uris": [MCP_CALLBACK], "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]})
    checks.ok("the MCP server registers the client", status == 201, f"{status} {client}")
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_hex(8)
    query = {
        "response_type": "code", "client_id": client["client_id"], "redirect_uri": MCP_CALLBACK, "state": state,
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
        "code_challenge_method": "S256", "resource": resource_data["resource"]}
    if resource_data.get("scopes_supported"):
        query["scope"] = " ".join(resource_data["scopes_supported"])
    browser.trail.clear()
    status, page, url = browser.open(
        f"{meta['authorization_endpoint']}?{urllib.parse.urlencode(query)}", None, MCP_CALLBACK)
    for _ in range(4):  # the MCP server's and the wiki's consent pages, the latter once per person
        if url.startswith(MCP_CALLBACK) or status >= 400:
            break
        names = [n for form in Forms(page).forms for n in form["buttons"]]
        button = next((n for n in names if n in ("accept", "approve", "decision", "action")), None)
        status, page, url = browser.submit(page, url, button, MCP_CALLBACK)
    answer = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    checks.ok("the sign-in returns to the MCP client", url.startswith(MCP_CALLBACK) and "code" in answer
              and answer.get("state") == [state], f"{status} {url} {page[:600]}")
    if "code" not in answer:
        print("\n".join(f"        {u[:200]}" for u in browser.trail))
        return
    status, _, tokens = call(meta["token_endpoint"], {
        "grant_type": "authorization_code", "code": answer["code"][0], "redirect_uri": MCP_CALLBACK,
        "client_id": client["client_id"], "code_verifier": verifier, "resource": resource_data["resource"]}, form=True)
    checks.ok("the MCP server hands out a token", status == 200, f"{status} {tokens}")
    token = tokens["access_token"]
    status, _, _ = rpc("initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "check", "version": "1"}}, token)
    checks.ok("the MCP server opens a session", status == 200, str(status))
    _, _, tools = rpc("tools/list", {}, token, 2)
    checks.ok("the signed-in person is offered tools", bool(tools.get("result", {}).get("tools")), str(tools)[:300])
    title = f"Page of the sign-in check {secrets.token_hex(4)}"
    _, _, made = rpc("tools/call", {
        "name": "create-page", "arguments": {"title": title, "source": "Text", "comment": "check"}}, token, 3)
    _, _, body = browser.once(
        f"{args.base}/api.php?action=query&prop=revisions&rvprop=user&format=json&formatversion=2&titles="
        + urllib.parse.quote(title))
    page = json.loads(body)["query"]["pages"][0]
    author = (page.get("revisions") or [{}])[0].get("user", "")
    checks.ok(f"a page made with a tool carries the name of {args.user}", author.lower() == args.user.lower(),
              f"{author} {str(made)[:400]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="the wiki's address (MW_SERVER)")
    parser.add_argument("--provider-host", required=True, help="the provider's name; it runs on this machine")
    parser.add_argument("--user", required=True)
    parser.add_argument("--groups", required=True)
    parser.add_argument("--lang", choices=sorted(RECENT_CHANGES), default="en")
    parser.add_argument("--mode", choices=("auto", "button"), required=True)
    parser.add_argument("--mcp", action="store_true")
    args = parser.parse_args()

    # The name exists inside the containers only.
    resolve = socket.getaddrinfo
    socket.getaddrinfo = lambda host, *rest, **more: resolve(
        "127.0.0.1" if host == args.provider_host else host, *rest, **more)

    checks = Checks()
    print(f"sign-in: MW_LANG={args.lang}, {args.mode}")
    browser = browser_sign_in(checks, args)
    if args.mcp:
        mcp_sign_in(checks, args, browser)
    print(f"{checks.passed}/{checks.passed + checks.failed} checks passed")
    return 1 if checks.failed else 0


if __name__ == "__main__":
    sys.exit(main())
