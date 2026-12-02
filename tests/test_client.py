"""Unit tests of the ServiceDesk Plus client. No network: the HTTP transport is mocked."""
import unittest
from urllib.parse import parse_qs

from _bootstrap import input_data, json_response, make_client  # must come before the server modules

import httpx

from sdp_client import SDPError, ServiceDeskPlusClient


class TransportTests(unittest.IsolatedAsyncioTestCase):

    async def test_get_sends_input_data_in_the_query_string(self):
        client = make_client(lambda request: json_response({"changes": []}))
        result = await client.get_changes(limit=5)

        self.assertEqual(result, {"changes": []})
        request = client.requests[0]
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url.path, "/api/v3/changes")
        self.assertEqual(input_data(request)["list_info"]["row_count"], 5)
        self.assertEqual(request.headers["Authtoken"], "test-key")
        self.assertEqual(request.headers["PORTALID"], "1")
        self.assertEqual(request.content, b"")

    async def test_write_sends_input_data_in_the_form_body(self):
        client = make_client(lambda request: json_response({"task": {"id": "7"}}, status=201))
        result = await client.create_change_task("42", {"title": "Deploy"})

        self.assertEqual(result["task"]["id"], "7")
        request = client.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.url.path, "/api/v3/changes/42/tasks")
        self.assertEqual(request.url.query, b"")
        self.assertEqual(request.headers["Content-Type"], "application/x-www-form-urlencoded")
        self.assertEqual(input_data(request), {"task": {"title": "Deploy"}})

    async def test_query_string_of_the_endpoint_is_kept(self):
        client = make_client(lambda request: json_response({}))
        await client.get_ci_relationships("9")

        self.assertEqual(client.requests[0].url.query, b"ci_id=9")

    async def test_no_extra_request_without_fallback_credentials(self):
        client = make_client(lambda request: json_response({"change": {"id": "1"}}))
        await client.get_change("1")
        await client.get_change("1")

        self.assertEqual([r.url.path for r in client.requests], ["/api/v3/changes/1", "/api/v3/changes/1"])

    async def test_missing_api_key_is_reported_without_any_request(self):
        client = make_client(lambda request: json_response({}), api_key="")
        with self.assertRaisesRegex(SDPError, "SDP_API_KEY is not configured"):
            await client.get_change("1")
        self.assertEqual(client.requests, [])

    async def test_api_error_carries_the_messages_of_the_api(self):
        body = {"response_status": {"status_code": 4000, "status": "failed", "messages": [
            {"status_code": 4001, "field": "roll_out_plan", "type": "failed", "message": "Extra key found in JSON"}]}}
        client = make_client(lambda request: json_response(body, status=400))

        with self.assertRaises(SDPError) as caught:
            await client.get_change("1")

        error = caught.exception
        self.assertEqual(str(error), "API request failed: 400 - Extra key found in JSON (field: roll_out_plan)")
        self.assertEqual(error.http_status, 400)
        self.assertEqual(error.messages[0]["status_code"], 4001)
        self.assertEqual(error.to_dict()["messages"][0]["field"], "roll_out_plan")

    async def test_api_error_without_json_body_shows_the_raw_text(self):
        client = make_client(lambda request: httpx.Response(502, text="<html>Bad Gateway</html>"))

        with self.assertRaises(SDPError) as caught:
            await client.get_change("1")

        self.assertEqual(str(caught.exception), "API request failed: 502 - <html>Bad Gateway</html>")
        self.assertEqual(caught.exception.to_dict(), {
            "error": "API request failed: 502 - <html>Bad Gateway</html>", "http_status": 502})

    async def test_success_with_non_json_body_is_an_error(self):
        client = make_client(lambda request: httpx.Response(200, text="<html>login page</html>"))
        with self.assertRaisesRegex(SDPError, "non-JSON response"):
            await client.get_change("1")


class RetryTests(unittest.IsolatedAsyncioTestCase):

    @staticmethod
    def failing_first(error_type, answer=None):
        """A handler that fails its first call with 'error_type' and then answers normally"""
        state = {"calls": 0}

        def handler(request):
            state["calls"] += 1
            if state["calls"] == 1:
                raise error_type("boom", request=request)
            return json_response(answer or {"ok": True})

        return handler

    async def test_read_is_repeated_after_a_dropped_connection(self):
        client = make_client(self.failing_first(httpx.RemoteProtocolError))
        self.assertEqual(await client.get_change("1"), {"ok": True})
        self.assertEqual(len(client.requests), 2)

    async def test_write_is_not_repeated_after_a_dropped_connection(self):
        client = make_client(self.failing_first(httpx.ReadError))
        with self.assertRaisesRegex(SDPError, "Request failed: ReadError"):
            await client.create_change_task("1", {"title": "x"})
        self.assertEqual(len(client.requests), 1)

    async def test_write_is_repeated_when_the_connection_could_not_be_opened(self):
        client = make_client(self.failing_first(httpx.ConnectError))
        self.assertEqual(await client.create_change_task("1", {"title": "x"}), {"ok": True})
        self.assertEqual(len(client.requests), 2)

    async def test_read_timeout_is_not_repeated(self):
        client = make_client(self.failing_first(httpx.ReadTimeout))
        with self.assertRaisesRegex(SDPError, "Request failed: ReadTimeout"):
            await client.get_change("1")
        self.assertEqual(len(client.requests), 1)

    async def test_failure_is_reported_when_the_retry_fails_too(self):
        def always_failing(request):
            raise httpx.ConnectError("unreachable", request=request)

        client = make_client(always_failing)
        with self.assertRaisesRegex(SDPError, "Request failed: ConnectError: unreachable"):
            await client.get_change("1")
        self.assertEqual(len(client.requests), 2)


class SessionFallbackTests(unittest.IsolatedAsyncioTestCase):

    async def test_web_session_is_opened_once_when_the_authtoken_alone_is_refused(self):
        state = {"logged_in": False}

        def handler(request):
            if request.url.path == "/":
                return httpx.Response(200, text='<input name="sdplogincsrfparam" value="csrf-1">')
            if request.url.path == "/j_security_check":
                form = parse_qs(request.content.decode())
                self.assertEqual(form["j_username"], ["alice"])
                self.assertEqual(form["sdplogincsrfparam"], ["csrf-1"])
                state["logged_in"] = True
                return httpx.Response(200, text="ok")
            if not state["logged_in"]:
                return json_response({"response_status": {"status": "failed"}}, status=401)
            return json_response({"ok": True})

        client = make_client(handler, username="alice", password="secret")
        self.assertEqual(await client.get_change("1"), {"ok": True})
        self.assertEqual(await client.get_change("2"), {"ok": True})

        self.assertEqual(
            [r.url.path for r in client.requests],
            ["/api/v3/requests", "/", "/j_security_check", "/api/v3/requests",
             "/api/v3/changes/1", "/api/v3/changes/2"],
        )

    async def test_failed_authentication_stops_the_call(self):
        client = make_client(lambda request: httpx.Response(401, text="no"), username="alice", password="bad")
        with self.assertRaisesRegex(SDPError, "Authentication failed"):
            await client.get_change("1")


class ChangePlanTests(unittest.IsolatedAsyncioTestCase):
    """The plans of a change are written through /changes/{id}/descriptive_fields/{field_id}"""

    FIELDS = [
        {"name": "back_out_plan", "id": "10", "description": None},
        {"name": "roll_out_plan", "id": "11", "description": None},
        {"name": "impact_details", "id": "12", "description": None},
    ]

    def api(self, request):
        path, method = request.url.path, request.method
        if path.endswith("/descriptive_fields") and method == "GET":
            return json_response({"descriptive_fields": self.FIELDS})
        if "/descriptive_fields/" in path and method == "PUT":
            field_id = path.rsplit("/", 1)[1]
            description = input_data(request)["descriptive_field"]["description"]
            return json_response({"descriptive_field": {"id": field_id, "description": description}})
        if path == "/api/v3/changes" and method == "POST":
            return json_response({"change": {"id": "77", **input_data(request)["change"]}}, status=201)
        if method == "PUT":
            return json_response({"change": {"id": path.rsplit("/", 1)[1], "updated": True}})
        return json_response({"change": {"id": path.rsplit("/", 1)[1], "fresh": True}})

    @staticmethod
    def calls(client):
        return [f"{r.method} {r.url.path}" for r in client.requests]

    async def test_update_change_sends_fields_and_plans_to_their_own_resources(self):
        client = make_client(self.api)
        result = await client.update_change("5", {"title": "New title", "roll_out_plan": "<div>Deploy</div>"})

        self.assertEqual(self.calls(client), [
            "PUT /api/v3/changes/5",
            "GET /api/v3/changes/5/descriptive_fields",
            "PUT /api/v3/changes/5/descriptive_fields/11",
            "GET /api/v3/changes/5",
        ])
        self.assertEqual(input_data(client.requests[0]), {"change": {"title": "New title"}})
        self.assertEqual(input_data(client.requests[2]), {"descriptive_field": {"description": "<div>Deploy</div>"}})
        self.assertEqual(result, {"change": {"id": "5", "fresh": True}})

    async def test_update_with_plans_only_does_not_write_the_change_itself(self):
        client = make_client(self.api)
        await client.update_change("5", {"impact_details": "<div>None</div>"})

        self.assertEqual(self.calls(client), [
            "GET /api/v3/changes/5/descriptive_fields",
            "PUT /api/v3/changes/5/descriptive_fields/12",
            "GET /api/v3/changes/5",
        ])

    async def test_update_without_plans_is_a_single_request(self):
        client = make_client(self.api)
        result = await client.update_change("5", {"title": "New title"})

        self.assertEqual(self.calls(client), ["PUT /api/v3/changes/5"])
        self.assertEqual(result, {"change": {"id": "5", "updated": True}})

    async def test_update_with_nothing_to_write_is_rejected(self):
        client = make_client(self.api)
        with self.assertRaisesRegex(ValueError, "Nothing to update"):
            await client.update_change("5", {"roll_out_plan": None})
        self.assertEqual(client.requests, [])

    async def test_create_change_writes_the_plans_on_the_new_change(self):
        client = make_client(self.api)
        result = await client.create_change({"title": "Release", "back_out_plan": "<div>Revert</div>"})

        self.assertEqual(self.calls(client), [
            "POST /api/v3/changes",
            "GET /api/v3/changes/77/descriptive_fields",
            "PUT /api/v3/changes/77/descriptive_fields/10",
            "GET /api/v3/changes/77",
        ])
        self.assertEqual(input_data(client.requests[0]), {"change": {"title": "Release"}})
        self.assertEqual(result["change"]["id"], "77")

    async def test_plain_text_becomes_one_div_per_line(self):
        client = make_client(self.api)
        await client.set_change_plans("5", {"back_out_plan": "uninstall <new> package\nredeploy R&D build"})

        self.assertEqual(
            input_data(client.requests[1])["descriptive_field"]["description"],
            "<div>uninstall &lt;new&gt; package<br /></div><div>redeploy R&amp;D build<br /></div>",
        )

    async def test_html_is_written_unchanged(self):
        client = make_client(self.api)
        html_plan = '<ul><li>step 1</li><li>step <b>2</b></li></ul>'
        await client.set_change_plans("5", {"roll_out_plan": html_plan})

        self.assertEqual(input_data(client.requests[1])["descriptive_field"]["description"], html_plan)

    async def test_plan_objects_returned_by_the_api_can_be_written_back(self):
        """Copying a change: filled plans are written, empty ones are skipped"""
        client = make_client(self.api)
        source = {
            "roll_out_plan": {"id": "900", "name": "roll_out_plan", "description": "<div>See tasks</div>"},
            "back_out_plan": {"id": "901", "name": "back_out_plan", "description": None},
        }
        result = await client.set_change_plans("5", source)

        self.assertEqual(self.calls(client), [
            "GET /api/v3/changes/5/descriptive_fields",
            "PUT /api/v3/changes/5/descriptive_fields/11",
        ])
        self.assertEqual(result, {"descriptive_fields": [{"id": "11", "description": "<div>See tasks</div>"}]})

    async def test_empty_string_clears_a_plan(self):
        client = make_client(self.api)
        await client.set_change_plans("5", {"roll_out_plan": ""})

        self.assertEqual(input_data(client.requests[1]), {"descriptive_field": {"description": ""}})

    async def test_unknown_plan_name_is_rejected_before_any_request(self):
        client = make_client(self.api)
        with self.assertRaisesRegex(ValueError, r"Unknown plan\(s\): rollout"):
            await client.set_change_plans("5", {"rollout": "x"})
        self.assertEqual(client.requests, [])

    async def test_plan_missing_on_the_change_is_reported_and_the_others_are_written(self):
        client = make_client(self.api)
        result = await client.set_change_plans("5", {"uat_description": "x", "roll_out_plan": "<div>y</div>"})

        self.assertEqual(result["descriptive_fields"], [{"id": "11", "description": "<div>y</div>"}])
        self.assertEqual([e["field"] for e in result["errors"]], ["uat_description"])

    async def test_failed_plan_is_reported_next_to_the_change(self):
        def api(request):
            if "/descriptive_fields/" in request.url.path:
                return json_response({"response_status": {"messages": [{"message": "Not allowed"}]}}, status=403)
            return self.api(request)

        client = make_client(api)
        result = await client.update_change("5", {"roll_out_plan": "<div>y</div>"})

        self.assertEqual(result["change"], {"id": "5", "fresh": True})
        self.assertEqual(result["plan_errors"], [
            {"field": "roll_out_plan", "error": "API request failed: 403 - Not allowed"}])


class ListTests(unittest.IsolatedAsyncioTestCase):
    """What the list calls ask the API for"""

    @staticmethod
    def client():
        return make_client(lambda request: json_response({}))

    @staticmethod
    def list_info(client):
        return input_data(client.requests[-1])["list_info"]

    async def test_changes_are_listed_as_a_summary_newest_first(self):
        client = self.client()
        await client.get_changes(limit=10)

        self.assertEqual(self.list_info(client), {
            "row_count": 10, "start_index": 1, "sort_field": "created_time", "sort_order": "desc",
            "fields_required": list(ServiceDeskPlusClient.SUMMARY_FIELDS["changes"]),
        })

    async def test_caller_chooses_the_fields_and_the_page(self):
        client = self.client()
        await client.get_changes(limit=10, start_index=11, fields=["id", "udf_fields"])

        info = self.list_info(client)
        self.assertEqual(info["fields_required"], ["id", "udf_fields"])
        self.assertEqual(info["start_index"], 11)

    async def test_star_asks_for_every_field(self):
        client = self.client()
        await client.get_changes(fields=["*"])

        self.assertNotIn("fields_required", self.list_info(client))

    async def test_row_count_stays_within_what_the_api_returns(self):
        client = self.client()
        await client.get_changes(limit=500)
        self.assertEqual(self.list_info(client)["row_count"], 100)
        await client.get_changes(limit=0, start_index=0)
        self.assertEqual(self.list_info(client)["row_count"], 1)
        self.assertEqual(self.list_info(client)["start_index"], 1)

    async def test_change_filter_is_sent_as_search_criteria(self):
        client = self.client()
        criteria = [{"field": "title", "condition": "contains", "value": "release"}]
        await client.get_changes(search_criteria=criteria)

        self.assertEqual(self.list_info(client)["search_criteria"], criteria)

    async def test_change_tasks_are_listed_as_a_summary(self):
        client = self.client()
        await client.get_change_tasks("42")

        self.assertEqual(client.requests[0].url.path, "/api/v3/changes/42/tasks")
        self.assertEqual(self.list_info(client), {
            "row_count": 100, "start_index": 1,
            "fields_required": list(ServiceDeskPlusClient.SUMMARY_FIELDS["change_tasks"]),
        })

    async def test_tickets_without_filter_send_no_criteria(self):
        client = self.client()
        await client.get_tickets(limit=5)

        self.assertEqual(client.requests[0].url.path, "/api/v3/requests")
        self.assertEqual(self.list_info(client), {
            "row_count": 5, "start_index": 1, "sort_field": "created_time", "sort_order": "desc",
            "fields_required": list(ServiceDeskPlusClient.SUMMARY_FIELDS["requests"]),
        })

    async def test_ticket_filters_are_combined_with_and(self):
        client = self.client()
        await client.get_tickets(status="Open", priority="high", requester="ada@example.com")

        self.assertEqual(self.list_info(client)["search_criteria"], [
            {"field": "status.name", "condition": "is", "value": "Open"},
            {"field": "priority.name", "condition": "is", "value": "high", "logical_operator": "and"},
            {"field": "requester.email_id", "condition": "is", "value": "ada@example.com", "logical_operator": "and"},
        ])

    async def test_requester_is_matched_by_id_email_or_name(self):
        client = self.client()
        expected = {"4242": "requester.id", "ada@example.com": "requester.email_id", "Ada Lovelace": "requester.name"}
        for requester, field in expected.items():
            await client.get_tickets(requester=requester)
            self.assertEqual(self.list_info(client)["search_criteria"],
                             [{"field": field, "condition": "is", "value": requester}])

    async def test_former_on_hold_value_is_sent_as_the_name_used_by_sdp(self):
        client = self.client()
        await client.get_tickets(status="on_hold")

        self.assertEqual(self.list_info(client)["search_criteria"][0]["value"], "Onhold")

    async def test_ticket_search_looks_in_the_subject(self):
        client = self.client()
        await client.search_tickets("printer", limit=3, start_index=4)

        info = self.list_info(client)
        self.assertEqual(info["search_criteria"], [{"field": "subject", "condition": "contains", "value": "printer"}])
        self.assertEqual((info["row_count"], info["start_index"]), (3, 4))
        self.assertEqual(info["fields_required"], list(ServiceDeskPlusClient.SUMMARY_FIELDS["requests"]))


if __name__ == "__main__":
    unittest.main()
