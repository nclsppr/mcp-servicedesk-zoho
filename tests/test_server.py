"""Tests of the MCP server through a real client session, in memory. The HTTP transport is mocked."""
import json
import unittest

from _bootstrap import input_data, json_response, make_client  # must come before the server modules

from mcp.shared.memory import create_connected_server_and_client_session

import main

CHANGE = {
    "response_status": {"status_code": 2000, "status": "success"},
    "change": {
        "id": "5",
        "title": "Release",
        "impact": None,
        "change_owner": {"id": "7", "name": "Ada", "email_id": "ada@example.com", "phone": "+1 555",
                         "profile_pic": {"content-url": "/images/default-profile-pic2.svg"}},
        "description": '<div style="color: red">Deploy</div>',
    },
}


def api(request):
    """A tiny ServiceDesk Plus: one change, lists that are empty, a ticket that does not exist"""
    path = request.url.path
    if path == "/api/v3/changes/5":
        return json_response(CHANGE)
    if path == "/api/v3/requests/404":
        return json_response({"response_status": {"status_code": 4000, "status": "failed", "messages": [
            {"status_code": 4007, "type": "failed", "message": "Invalid URL"}]}}, status=404)
    if request.method == "GET":
        return json_response({"response_status": [{"status_code": 2000, "status": "success"}],
                              "list_info": {"has_more_rows": False, "start_index": 1, "row_count": 0}})
    return json_response({"response_status": {"status_code": 2000, "status": "success"}})


class ServerTests(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.client = make_client(api)
        main._client = self.client

    async def asyncTearDown(self):
        await self.client.close()
        main._client = None

    async def call(self, name, arguments=None):
        """Call a tool through a client session; returns the result and its text"""
        async with create_connected_server_and_client_session(main.server) as session:
            result = await session.call_tool(name, arguments or {})
        return result, result.content[0].text

    async def list_tools(self):
        async with create_connected_server_and_client_session(main.server) as session:
            return (await session.list_tools()).tools

    async def test_server_introduces_itself_with_instructions(self):
        async with create_connected_server_and_client_session(main.server) as session:
            # The helper has already initialized the session: ask again to read the answer
            init = await session.initialize()
        self.assertEqual(init.serverInfo.name, "servicedesk-plus")
        self.assertEqual(init.instructions, main.INSTRUCTIONS)
        self.assertIn('"raw": true', init.instructions)

    async def test_every_tool_has_a_unique_name_and_an_object_schema(self):
        tools = await self.list_tools()
        names = [tool.name for tool in tools]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreater(len(names), 100)
        for tool in tools:
            self.assertEqual(tool.inputSchema.get("type"), "object", tool.name)
            for required in tool.inputSchema.get("required", []):
                self.assertIn(required, tool.inputSchema.get("properties", {}), tool.name)

    async def test_list_tools_declare_paging_fields_and_raw(self):
        tools = {tool.name: tool for tool in await self.list_tools()}
        for name in ("list_tickets", "search_tickets", "list_changes", "list_change_tasks"):
            properties = tools[name].inputSchema["properties"]
            for argument in ("limit", "start_index", "fields", "raw"):
                self.assertIn(argument, properties, name)
        for name in ("get_ticket", "get_change", "get_change_task", "get_change_plans"):
            self.assertIn("raw", tools[name].inputSchema["properties"], name)

    async def test_result_is_compacted_json(self):
        result, text = await self.call("get_change", {"change_id": "5"})

        self.assertFalse(result.isError)
        self.assertEqual(json.loads(text), {"change": {
            "id": "5", "title": "Release",
            "change_owner": {"id": "7", "name": "Ada", "email_id": "ada@example.com"},
            "description": "<div>Deploy</div>",
        }})
        self.assertNotIn("\n", text)
        self.assertNotIn(": ", text)

    async def test_raw_returns_the_api_response_unmodified(self):
        result, text = await self.call("get_change", {"change_id": "5", "raw": True})

        self.assertFalse(result.isError)
        self.assertEqual(json.loads(text), CHANGE)

    async def test_raw_is_accepted_by_tools_that_do_not_declare_it_and_is_not_sent_to_the_api(self):
        result, _ = await self.call("update_ticket", {"ticket_id": "9", "subject": "New subject", "raw": True})

        self.assertFalse(result.isError)
        request = self.client.requests[0]
        self.assertEqual((request.method, request.url.path), ("PUT", "/api/v3/requests/9"))
        self.assertEqual(input_data(request), {"request": {"subject": "New subject"}})

    async def test_list_changes_asks_for_a_page_of_summaries(self):
        result, text = await self.call("list_changes", {"title_contains": "release"})

        self.assertFalse(result.isError)
        info = input_data(self.client.requests[0])["list_info"]
        self.assertEqual(info["row_count"], 25)
        self.assertEqual(info["start_index"], 1)
        self.assertEqual((info["sort_field"], info["sort_order"]), ("created_time", "desc"))
        self.assertEqual(info["fields_required"], list(main.ServiceDeskPlusClient.SUMMARY_FIELDS["changes"]))
        self.assertEqual(info["search_criteria"], [{"field": "title", "condition": "contains", "value": "release"}])
        self.assertEqual(json.loads(text), {"list_info": {"has_more_rows": False, "start_index": 1, "row_count": 0}})

    async def test_list_arguments_reach_the_api(self):
        await self.call("list_change_tasks", {"change_id": "5", "limit": 2, "start_index": 3, "fields": ["id", "title"]})
        await self.call("list_tickets", {"status": "Open", "requester": "4242", "limit": 4})
        await self.call("search_tickets", {"query": "printer", "fields": ["*"]})

        tasks, tickets, search = (input_data(request)["list_info"] for request in self.client.requests)
        self.assertEqual(self.client.requests[0].url.path, "/api/v3/changes/5/tasks")
        self.assertEqual(tasks, {"row_count": 2, "start_index": 3, "fields_required": ["id", "title"]})
        self.assertEqual(tickets["row_count"], 4)
        self.assertEqual(tickets["search_criteria"], [
            {"field": "status.name", "condition": "is", "value": "Open"},
            {"field": "requester.id", "condition": "is", "value": "4242", "logical_operator": "and"},
        ])
        self.assertEqual(search["row_count"], 25)
        self.assertNotIn("fields_required", search)

    async def test_api_failure_is_a_tool_error_with_the_messages_of_the_api(self):
        result, text = await self.call("get_ticket", {"ticket_id": "404"})

        self.assertTrue(result.isError)
        error = json.loads(text)
        self.assertEqual(error["http_status"], 404)
        self.assertEqual(error["error"], "API request failed: 404 - Invalid URL")
        self.assertEqual(error["messages"][0]["status_code"], 4007)

    async def test_unknown_tool_is_a_tool_error(self):
        result, text = await self.call("no_such_tool")

        self.assertTrue(result.isError)
        self.assertIn("no_such_tool", text)
        self.assertEqual(self.client.requests, [])

    async def test_missing_required_argument_is_a_tool_error_without_any_request(self):
        result, _ = await self.call("get_change")

        self.assertTrue(result.isError)
        self.assertEqual(self.client.requests, [])


# Tools inherited from the original project that have never worked: their handler calls the client
# with arguments it does not take, or a method it does not have, and fails before any request.
BROKEN_HANDLERS = {
    "list_configuration_items", "get_configuration_item", "create_configuration_item",
    "update_configuration_item", "delete_configuration_item",
    "list_assets", "list_software_licenses", "list_contracts", "list_purchase_orders",
    "list_user_groups", "list_admin_users", "list_admin_technicians", "list_departments", "list_locations",
    "convert_user_to_technician", "reset_admin_user_password", "search_admin_users",
    "get_admin_user_login_history", "get_admin_user_activity_log",
}


def sample(schema, name=""):
    """A value accepted by a JSON schema, to call a tool with"""
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object":
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties")
        if not properties and isinstance(extra, dict):
            return {"module": sample(extra)}
        if not properties:
            # An API object without declared fields: give it the fields that the client checks
            return {"title": "x", "name": "x", "subject": "x", "email_id": "x@example.com"}
        required = schema.get("required") or list(properties)[:1]
        return {key: sample(properties[key], key) for key in required if key in properties}
    if kind == "array":
        return [sample(schema.get("items", {"type": "string"}), name)]
    if kind == "string":
        return __file__ if name == "file_path" else "1"
    return {"integer": 1, "number": 1.0, "boolean": True}.get(kind, "1")


class DispatchTests(unittest.IsolatedAsyncioTestCase):
    """Every tool is called once against an API that accepts everything"""

    async def test_every_handler_reaches_the_api_except_the_known_broken_ones(self):
        def accept(request):
            record = {"id": "1", "name": "x", "title": "x"}
            return json_response({
                "response_status": {"status_code": 2000, "status": "success"},
                "change": record, "request": record, "task": record, "user": record,
                "descriptive_fields": [{"id": "11", "name": "roll_out_plan"}],
            })

        client = make_client(accept)
        main._client = client
        failed, silent = {}, []
        try:
            async with create_connected_server_and_client_session(main.server) as session:
                for tool in (await session.list_tools()).tools:
                    arguments = sample(tool.inputSchema) if tool.inputSchema.get("required") else {}
                    sent_before = len(client.requests)
                    result = await session.call_tool(tool.name, arguments)
                    if result.isError:
                        failed[tool.name] = result.content[0].text
                    elif len(client.requests) == sent_before:
                        silent.append(tool.name)
        finally:
            await client.close()
            main._client = None

        unexpected = {name: text for name, text in failed.items() if name not in BROKEN_HANDLERS}
        self.assertEqual(unexpected, {})
        self.assertEqual(sorted(BROKEN_HANDLERS - set(failed)), [], "these tools work now: remove them from the list")
        self.assertEqual(silent, [], "these tools answered without calling the API")


if __name__ == "__main__":
    unittest.main()
