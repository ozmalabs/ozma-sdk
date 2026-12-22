"""One Linux application window for any Ozma delivery host. No app-specific UI."""

import argparse
import ipaddress
from urllib.parse import urlsplit

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gtk, WebKit


def origin(url):
    u = urlsplit(url)
    if not u.hostname or u.username is not None or u.password is not None:
        raise ValueError("Expected an Ozma host without credentials")
    if u.scheme != "https" and not (
        u.scheme == "http" and ipaddress.ip_address(u.hostname).is_loopback
    ):
        raise ValueError("HTTPS required outside loopback")
    return u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80)


def window(app, url):
    allowed = origin(url)
    win = Gtk.ApplicationWindow(
        application=app, title="Ozma", default_width=1100, default_height=720
    )
    view = WebKit.WebView(network_session=WebKit.NetworkSession.new_ephemeral())

    def policy(_, decision, kind):
        if kind == WebKit.PolicyDecisionType.RESPONSE:
            return False
        try:
            uri = decision.get_navigation_action().get_request().get_uri()
            if (
                kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION
                and origin(uri) == allowed
            ):
                return False
        except ValueError:
            pass
        decision.ignore()
        return True

    view.connect("decide-policy", policy)
    win.set_child(view)
    win.present()
    return view


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    url = parser.parse_args().url
    origin(url)
    app = Gtk.Application(application_id="org.ozma.Delivery")
    app.connect("activate", lambda app: window(app, url).load_uri(url))
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
