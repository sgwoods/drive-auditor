"""Plans remember where the owner got to, and count what is left. Google Drive is always a stand-in."""

from app import plans, tasks
from app.deps import writer
from test_remediation import LEE, SAM, api, drive, finish, ready  # noqa: F401
from test_sync import ME, home, keychain, user  # noqa: F401

PAT = {**user("pat@school.example", "writer"), "id": "p-pat"}
KIM = user("kim@friend.example")


def start(api, template, kind, value):  # noqa: F811
    made = api.post("/api/plans", json={"template": template, "kind": kind, "value": str(value)})
    assert made.status_code == 201, made.text
    return made.json()["id"]


def show(api, plan_id):  # noqa: F811
    return next(plan for plan in api.get("/api/plans").json() if plan["id"] == plan_id)


def states(plan):
    return {step["key"]: step["state"] for step in plan["steps"]}


def test_every_step_is_known_and_every_plan_checks_copies_before_removing():
    for template in plans.TEMPLATES.values():
        keys = [step.key for step in template.steps]
        assert set(keys) <= set(plans.STEPS) and len(set(keys)) == len(keys)
        if "remove" in keys:
            assert keys.index("copy") < keys.index("check") < keys.index("remove")


def test_an_old_school_account_from_start_to_finish(api, drive):  # noqa: F811
    drive.add("album", PAT, parent=None, owner="docs@school.example", name="Album")
    drive.add("pats", parent=None, owner="pat@school.example", name="Pat's own")
    drive.add("notes", PAT, name="Notes")
    ready(api)
    tasks.run_sync("me", "full")
    plan_id = start(api, "old-account", "address", "PAT@school.example")
    assert start(api, "old-account", "address", "pat@school.example") == plan_id  # The same plan again.
    plan = show(api, plan_id)
    assert plan["facts"] == {"to_copy": 2, "copied": 0, "open": 1, "stuck": 0, "not_marked": 1}
    assert set(states(plan).values()) == {"open"} and not plan["finished"] and drive.changed == []

    for request, expected in (({"action": "copy", "reach": True}, 2), ({"action": "remove", "owned_only": True}, 1)):
        planned = api.post("/api/jobs/plan", json={**request, "emails": plan["addresses"]}).json()
        assert planned["total"] == expected  # The counts match the previews.
        finish(api, api.post(f"/api/jobs/{planned['id']}/execute", json={"total": expected}))
    plan = show(api, plan_id)
    assert plan["facts"] == {"to_copy": 0, "copied": 2, "open": 0, "stuck": 0, "not_marked": 1}
    assert states(plan) == {"see": "open", "copy": "done", "check": "open", "remove": "done", "retire": "open"}

    assert api.post(f"/api/plans/{plan_id}/retire").status_code == 204
    assert [row["email"] for row in api.get("/api/old-accounts").json()] == ["pat@school.example"]
    url = f"/api/plans/{plan_id}/steps"
    assert api.put(f"{url}/see", json={"state": "skipped"}).status_code == 204
    assert api.put(f"{url}/check", json={"state": "done"}).status_code == 204
    assert show(api, plan_id)["finished"]
    drive.add("later", PAT, name="Later")  # Shared with them again, so the step opens again.
    tasks.run_sync("me", "full")
    assert states(show(api, plan_id))["remove"] == "open"
    assert api.put(f"{url}/see", json={"state": "open"}).status_code == 204
    assert states(show(api, plan_id))["see"] == "open"
    assert api.put(f"{url}/remove", json={"state": "done"}).status_code == 422
    assert api.put(f"{url}/close", json={"state": "done"}).status_code == 404
    assert api.delete(f"/api/plans/{plan_id}").status_code == 204
    assert api.get("/api/plans").json() == [] and api.delete(f"/api/plans/{plan_id}").status_code == 404


def test_counts_match_the_previews_for_each_kind(api, drive):  # noqa: F811
    drive.add("album", PAT, parent=None, owner="docs@school.example", name="Album")
    drive.add("notes", PAT, name="Notes")
    ready(api)
    tasks.run_sync("me", "full")
    group = api.post("/api/groups", json={"name": "Past"}).json()["id"]
    for email in (LEE, SAM["emailAddress"]):
        api.put(f"/api/groups/{group}/members", json={"match_type": "email", "value": email})
    api.put(f"/api/groups/{group}/members", json={"match_type": "domain", "value": "club.example"})
    for template, kind, value in (("old-account", "domain", "school.example"), ("died", "group", group), ("former", "person", LEE), ("former", "domain", "partner.example")):
        plan = show(api, start(api, template, kind, value))
        who = {"domain": value} if kind == "domain" else {"emails": plan["addresses"]}
        for request, count in (({"action": "copy", "reach": plan["reach"]}, "to_copy"), ({"action": "remove", "owned_only": not plan["everywhere"]}, "open")):
            planned = api.post("/api/jobs/plan", json={**request, **who})
            shown = planned.json()["total"] if planned.status_code == 201 else 0
            assert (template, kind, count, shown) == (template, kind, count, plan["facts"][count])
    plan = show(api, start(api, "died", "group", group))
    assert (plan["name"], plan["whole_domains"], plan["address_count"]) == ("Past", ["club.example"], 2)


def test_a_plan_follows_linked_addresses_and_merged_groups(api, drive):  # noqa: F811
    drive.add("notes", PAT, KIM, name="Notes")
    tasks.run_sync("me", "full")
    person, address = start(api, "died", "person", "pat@school.example"), start(api, "died", "address", "pat@school.example")
    assert api.post("/api/people/links", json={"email": "pat@school.example", "other": "kim@friend.example"}).status_code == 204
    assert (show(api, person)["address_count"], show(api, address)["address_count"]) == (2, 1)
    old, new = (api.post("/api/groups", json={"name": name}).json()["id"] for name in ("Old", "New"))
    api.put(f"/api/groups/{old}/members", json={"match_type": "email", "value": LEE})
    plan_id = start(api, "family", "group", old)
    assert api.post(f"/api/groups/{old}/merge?into={new}").status_code == 204
    assert show(api, plan_id)["name"] == "New"
    assert api.put("/api/people/many", json={"match_type": "email", "values": [LEE], "level": "mostly"}).status_code == 204
    assert states(show(api, plan_id)) == {"trust": "done", "group": "open", "links": "open"}
    assert api.delete(f"/api/groups/{new}").status_code == 204
    assert (show(api, plan_id)["name"], show(api, plan_id)["address_count"]) == (None, 0)


def test_a_plan_never_covers_the_owner(api):  # noqa: F811
    def refused(status, **body):
        assert api.post("/api/plans", json={"template": "former", **body}).status_code == status, body
    refused(409, kind="person", value=ME)
    refused(422, kind="domain", value="gmail.com")
    refused(404, kind="group", value="99")
    refused(422, kind="person", value="nobody")
    refused(409, kind="domain", value="nobody.example")
    refused(422, template="unknown", kind="person", value=LEE)
    with writer("me") as conn:
        conn.execute("INSERT INTO permissions (file_id, permission_id, type, role, email_address, domain) SELECT id, 'x-me', 'user', 'reader', ?, ?"
                     " FROM files LIMIT 1", (ME, ME.split("@")[1]))
    refused(409, kind="domain", value=ME.split("@")[1])
