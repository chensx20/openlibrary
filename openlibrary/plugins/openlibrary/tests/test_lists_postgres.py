"""PostgreSQL integration coverage for list creation routes.

Set OL_LISTS_TEST_DB to an isolated disposable PostgreSQL database to run.
The test never creates or drops a database.
"""

import json
import os
from urllib.parse import urlencode, urlparse

import pytest
import web

from infogami import config as app_config
from infogami.infobase import client, config as ib_config, dbstore, server
from infogami.utils import delegate
from openlibrary.core import models, schema
from openlibrary.plugins.openlibrary import lists  # noqa: F401


@pytest.mark.skipif(
    not os.environ.get("OL_LISTS_TEST_DB"),
    reason="requires an isolated disposable PostgreSQL database",
)
def test_add_list_ignores_conflicting_query_and_persists_body(isolated_process_config):
    web.ctx.ip = "127.0.0.1"
    models.register_models()

    site = client.Site(client.connect(type="local"), "openlibrary.org")
    site.create()
    site.login("admin", "admin123")
    if site.get("/type/list") is None:
        type_path = os.path.join(os.path.dirname(__file__), "..", "types", "list.type")
        with open(type_path) as type_file:
            site.save(json.load(type_file))

    cookie = f"session={site._conn.get_auth_token()}"
    created = []
    body = urlencode({"name": "body-name", "description": "body-description"})
    conflicting_query = "?" + urlencode(
        {"name": "query-name", "description": "query-description"}
    )
    for query in ("", conflicting_query):
        response = delegate.app.request(
            "/people/admin/lists/add" + query,
            method="POST",
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": cookie,
            },
        )
        assert response.status == "303 See Other"
        key = urlparse(response.headers["Location"]).path
        created.append(key)

        list_response = delegate.app.request(key + ".json", headers={"Cookie": cookie})
        assert list_response.status == "200 OK"
        saved_list = json.loads(list_response.data)
        assert saved_list["name"] == "body-name"
        assert saved_list["description"] == "body-description"

    assert created[0] != created[1]
    assert (
        int(created[1].rsplit("OL", 1)[1][:-1])
        == int(created[0].rsplit("OL", 1)[1][:-1]) + 1
    )

    lists_response = delegate.app.request(
        "/people/admin/lists.json", headers={"Cookie": cookie}
    )
    assert lists_response.status == "200 OK"
    listed_keys = {entry["url"] for entry in json.loads(lists_response.data)["entries"]}
    assert set(created).issubset(listed_keys)


@pytest.fixture()
def isolated_process_config(monkeypatch):
    original_web_context = web.ctx.__dict__.copy()

    monkeypatch.setattr(
        web.config,
        "db_parameters",
        {
            "dbn": "postgres",
            "db": os.environ["OL_LISTS_TEST_DB"],
            "user": os.environ.get("OL_LISTS_TEST_DB_USER", "olpgtest"),
            "host": os.environ.get("OL_LISTS_TEST_DB_HOST", "/tmp/ol-pgsock"),
            "port": int(os.environ.get("OL_LISTS_TEST_DB_PORT", "55432")),
        },
        raising=False,
    )
    monkeypatch.setattr(ib_config, "user_root", "/people/")
    monkeypatch.setattr(ib_config, "secret_key", "disposable-test-key")
    monkeypatch.setattr(dbstore, "default_schema", schema.get_schema())
    monkeypatch.setattr(server, "_infobase", None)
    monkeypatch.setattr(
        client, "_thing_class_registry", client._thing_class_registry.copy()
    )

    monkeypatch.setattr(app_config, "site", "openlibrary.org", raising=False)
    monkeypatch.setattr(
        app_config, "infobase_parameters", {"type": "local"}, raising=False
    )
    monkeypatch.setattr(app_config, "login_cookie_name", "session", raising=False)
    monkeypatch.setattr(app_config, "features", {"lists": "enabled"}, raising=False)
    monkeypatch.setattr(
        app_config, "infobase", {"user_root": "/people/"}, raising=False
    )

    yield

    web.ctx.__dict__.clear()
    web.ctx.__dict__.update(original_web_context)
