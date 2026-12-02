"""Unit tests of the result compaction."""
import json
import unittest

import _bootstrap  # noqa: F401  (must come before the server modules)

from compact import clean_html, compact, to_text

USER = {
    "email_id": "ada@example.com", "phone": "+1 555", "name": "Ada", "mobile": None,
    "profile_pic": {"content-url": "/images/default-profile-pic2.svg"},
    "is_vipuser": False, "org_user_status": "ACTIVE", "id": "7",
    "department": {"department_head": {"id": "1"}, "site": {"name": "HQ", "id": "2"}, "name": "Dev", "id": "3"},
}


class CompactTests(unittest.TestCase):

    def test_empty_values_are_left_out_but_false_and_zero_are_kept(self):
        record = {"title": "x", "impact": None, "comment": "", "assets": [], "risk": {},
                  "emergency": False, "percentage_completion": 0}
        self.assertEqual(compact({"change": record}), {
            "change": {"title": "x", "emergency": False, "percentage_completion": 0}})

    def test_values_that_become_empty_are_left_out_too(self):
        self.assertEqual(compact({"change": {"id": "1", "udf_fields": {"udf_a": None, "udf_b": None}}}),
                         {"change": {"id": "1"}})

    def test_success_status_is_left_out_for_single_and_list_responses(self):
        single = {"response_status": {"status_code": 2000, "status": "success"}, "change": {"id": "1"}}
        listing = {"response_status": [{"status_code": 2000, "status": "success"}], "changes": [{"id": "1"}],
                   "list_info": {"has_more_rows": True, "row_count": 1}}
        self.assertEqual(compact(single), {"change": {"id": "1"}})
        self.assertEqual(compact(listing), {"changes": [{"id": "1"}], "list_info": {"has_more_rows": True, "row_count": 1}})

    def test_failure_status_is_kept(self):
        failed = {"response_status": {"status_code": 4000, "status": "failed", "messages": [{"message": "Invalid Input"}]}}
        self.assertEqual(compact(failed), failed)

    def test_user_referenced_by_a_record_is_reduced_to_its_identity(self):
        result = compact({"change": {"id": "1", "change_owner": USER}})
        self.assertEqual(result["change"]["change_owner"], {"id": "7", "name": "Ada", "email_id": "ada@example.com"})

    def test_user_nested_deeper_is_reduced_too(self):
        result = compact({"change": {"roles": [{"role": {"name": "Reviewer", "id": "8"}, "id": "9", "user": USER}]}})
        self.assertEqual(result["change"]["roles"], [
            {"role": {"name": "Reviewer", "id": "8"}, "id": "9",
             "user": {"id": "7", "name": "Ada", "email_id": "ada@example.com"}}])

    def test_user_that_is_the_record_itself_is_kept_whole(self):
        expected = {key: value for key, value in USER.items() if key not in ("mobile", "profile_pic")}
        self.assertEqual(compact({"user": USER}), {"user": expected})
        self.assertEqual(compact({"users": [USER]}), {"users": [expected]})

    def test_ui_only_attributes_are_left_out(self):
        record = {"status": {"color": "#0066ff", "name": "Open", "id": "1"},
                  "roll_out_plan": {"image_token": "abc", "description": "<div>x</div>", "id": "5"}}
        self.assertEqual(compact({"change": record}), {"change": {
            "status": {"name": "Open", "id": "1"},
            "roll_out_plan": {"description": "<div>x</div>", "id": "5"}}})

    def test_color_that_is_not_a_display_color_is_kept(self):
        self.assertEqual(compact({"asset": {"name": "Printer", "color": "Black", "toner": {"color": True}}}),
                         {"asset": {"name": "Printer", "color": "Black", "toner": {"color": True}}})

    def test_plan_keeps_its_content(self):
        """A plan has an id and a name like a mere reference, but its description is the point"""
        plan = {"name": "roll_out_plan", "id": "5", "description": "<div>See tasks</div>",
                "stage": {"name": "Planning", "id": "2"}}
        self.assertEqual(compact({"change": {"roll_out_plan": plan}})["change"]["roll_out_plan"], plan)

    def test_short_description_is_left_out_only_next_to_the_description(self):
        self.assertEqual(compact({"change": {"description": "<div>Long</div>", "short_description": "Long"}}),
                         {"change": {"description": "<div>Long</div>"}})
        self.assertEqual(compact({"changes": [{"id": "1", "short_description": "Long"}]}),
                         {"changes": [{"id": "1", "short_description": "Long"}]})

    def test_short_description_is_put_on_one_line(self):
        excerpt = "Order Information:\n        \n            Order Id: 42\n    \n  Name: Sample"
        self.assertEqual(compact({"requests": [{"id": "1", "short_description": excerpt}]}), {
            "requests": [{"id": "1", "short_description": "Order Information: Order Id: 42 Name: Sample"}]})

    def test_list_info_keeps_the_paging_state_without_the_echo_of_the_request(self):
        listing = {
            "changes": [{"id": "1"}],
            "list_info": {
                "has_more_rows": False, "start_index": 1, "page": 1, "row_count": 1, "total_count": 1,
                "get_total_count": "true", "sort_field": "created_time", "sort_order": "desc",
                "fields_required": ["id"],
                "search_criteria": [{"condition": "contains", "field": "title", "value": "release"}],
            },
        }
        self.assertEqual(compact(listing), {
            "changes": [{"id": "1"}],
            "list_info": {"has_more_rows": False, "start_index": 1, "page": 1, "row_count": 1, "total_count": 1},
        })

    def test_empty_list_of_results_is_kept(self):
        listing = {"response_status": [{"status": "success"}], "requests": [],
                   "list_info": {"has_more_rows": False, "start_index": 1, "row_count": 0}}
        self.assertEqual(compact(listing), {
            "requests": [], "list_info": {"has_more_rows": False, "start_index": 1, "row_count": 0}})

    def test_response_that_only_carries_a_success_status_keeps_it(self):
        deleted = {"response_status": {"status_code": 2000, "status": "success"}}
        self.assertEqual(compact(deleted), deleted)

    def test_dates_keep_the_value_needed_to_write_them_back(self):
        date = {"display_value": "Jan 1, 2026 12:00 AM", "value": "1767225600000"}
        self.assertEqual(compact({"change": {"scheduled_start_time": date}}), {"change": {"scheduled_start_time": date}})

    def test_input_is_not_modified(self):
        original = {"response_status": {"status": "success"}, "change": {"change_owner": dict(USER), "impact": None}}
        snapshot = json.dumps(original, sort_keys=True)
        compact(original)
        self.assertEqual(json.dumps(original, sort_keys=True), snapshot)

    def test_values_that_are_not_objects_pass_through(self):
        self.assertEqual(compact([{"id": "1", "x": None}]), [{"id": "1"}])
        self.assertEqual(compact("text"), "text")
        self.assertEqual(compact(None), None)


class CleanHtmlTests(unittest.TestCase):

    def test_inline_styling_is_removed_and_structure_is_kept(self):
        styled = ('<div style="box-sizing: border-box; color: rgb(81, 81, 81)">uninstall new package<br /></div>'
                  '<div class="x"><span class="colour" style="color: red"><span class="size">2 to 5 minutes'
                  '</span></span> <b>max</b></div>')
        self.assertEqual(clean_html(styled),
                         '<div>uninstall new package<br /></div><div>2 to 5 minutes <b>max</b></div>')

    def test_links_keep_their_target(self):
        link = '<a target="_blank" class="link" href="https://example.com/a?b=1&amp;c=2" style=\'x: y\'>MR 167</a>'
        self.assertEqual(clean_html(link), '<a target="_blank" href="https://example.com/a?b=1&amp;c=2">MR 167</a>')

    def test_attribute_values_containing_angle_brackets_do_not_break_tags(self):
        self.assertEqual(clean_html('<span title="a > b" style="x">kept</span>'), "kept")
        self.assertEqual(clean_html('<div title="a > b" style="x">kept</div>'), '<div title="a > b">kept</div>')

    def test_attribute_value_that_mentions_style_is_left_alone(self):
        link = '<a title="use style=bold or class=x" href="https://example.com">link</a>'
        self.assertEqual(clean_html(link), link)

    def test_unquoted_and_upper_case_attributes_are_removed_too(self):
        self.assertEqual(clean_html('<TD CLASS=cell width=10 STYLE=color:red>x</TD>'), '<TD width=10>x</TD>')

    def test_self_closing_tags_are_kept(self):
        self.assertEqual(clean_html('<div class="a">line<br /><img class="b" src="x.png" /></div>'),
                         '<div>line<br /><img src="x.png" /></div>')

    def test_plain_text_is_left_alone(self):
        for text in ("no markup at all", "if a < b and c > d", 'set class="x" on the <new> element', ""):
            self.assertEqual(clean_html(text), text)

    def test_text_between_tags_is_left_alone(self):
        self.assertEqual(clean_html('<div>use style="bold" here</div>'), '<div>use style="bold" here</div>')


class ToTextTests(unittest.TestCase):

    def test_compact_json_without_whitespace_and_with_readable_characters(self):
        self.assertEqual(to_text({"change": {"title": "Café", "impact": None}}), '{"change":{"title":"Café"}}')

    def test_raw_keeps_the_response_unmodified(self):
        response = {"response_status": {"status": "success"}, "change": {"impact": None, "change_owner": USER}}
        self.assertEqual(json.loads(to_text(response, raw=True)), response)


if __name__ == "__main__":
    unittest.main()
