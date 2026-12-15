from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

_REPO_ROOT = Path(__file__).resolve().parents[3]
_paths = [
    _REPO_ROOT / "Engine",
    _REPO_ROOT,
    _REPO_ROOT / "Vault",
]
for p in reversed(_paths):
    p_str = str(p)
    if p_str in sys.path:
        sys.path.remove(p_str)
    sys.path.insert(0, p_str)

from chat.workflow.decision_node import _fast_route_heuristic, _heuristic_fallback, decision_node
from chat.workflow.general_llm_node import general_llm_node
from chat.workflow.graph import TOOL_REGISTRY, build_workflow_graph, get_registered_tools, run_chat_workflow
from chat.workflow.location_tool import (
    calculate_distance,
    execute_location_tool,
    is_location_api_query,
    location_node,
    parse_location_action_from_query,
    reverse_geocode,
    search_locations,
)
from chat.workflow.personal_data_tool import (
    execute_personal_data_script,
    get_user_personal_data,
    infer_requested_personal_fields,
    is_personal_data_query,
    personal_data_node,
)
from chat.workflow.tool_calling import (
    execute_tool_call,
    get_langchain_tools,
    parse_tool_calls_from_llm,
    run_llm_with_tools,
)
from chat.mira_assistant.detection import detect_mira_query


SAMPLE_PROFILE = {
    "user_name": "Dhiraj Karangale",
    "email": "dhiraj@example.com",
    "phone_number": "+91 9876543210",
    "address": "Hinjawadi, Pune, Maharashtra, India",
    "city": "Pune",
    "state": "Maharashtra",
    "country": "India",
    "postal_code": "411057",
    "latitude": 18.5913,
    "longitude": 73.7389,
}


class TestPersonalDataTool(unittest.TestCase):
    def test_field_inference_and_detection(self):
        self.assertTrue(is_personal_data_query("What is my email?"))
        self.assertTrue(is_personal_data_query("What is my phone number?"))
        self.assertTrue(is_personal_data_query("What is my postal code?"))
        self.assertTrue(is_personal_data_query("What are my coordinates?"))
        self.assertTrue(is_personal_data_query("Where do I live?"))
        self.assertTrue(is_personal_data_query("What is my name?"))
        self.assertTrue(is_personal_data_query("Who am I?"))

        # Must NOT steal screen activity, weather, news, or MIRA admin config
        self.assertFalse(is_personal_data_query("What did I do today?"))
        self.assertFalse(is_personal_data_query("What is the weather in my city?"))
        self.assertFalse(is_personal_data_query("Show my user profile configuration"))
        self.assertFalse(is_personal_data_query("How far is Mumbai from my location?"))
        self.assertFalse(is_personal_data_query("Draft an email signature using my email and phone"))

        self.assertEqual(infer_requested_personal_fields("What is my email?"), ["email"])
        self.assertEqual(infer_requested_personal_fields("What is my PIN code?"), ["postal_code"])
        self.assertEqual(infer_requested_personal_fields("What are my coordinates?"), ["latitude", "longitude"])
        self.assertEqual(infer_requested_personal_fields("What is my name and city?"), ["user_name", "city"])

    def test_get_user_personal_data_scoped_and_missing(self):
        res = get_user_personal_data(fields=["email", "phone"], user_profile=SAMPLE_PROFILE)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["data"], {"email": "dhiraj@example.com", "phone_number": "+91 9876543210"})
        self.assertEqual(res["missing_fields"], [])

        partial_prof = {"user_name": "Alex", "city": "Pune"}
        res2 = get_user_personal_data(fields=["email", "city"], user_profile=partial_prof)
        self.assertEqual(res2["data"], {"city": "Pune"})
        self.assertEqual(res2["missing_fields"], ["email"])

    def test_personal_data_node_execution(self):
        state = {
            "user_query": "What is my email?",
            "user_profile": SAMPLE_PROFILE,
            "tool_parameters": {"personal_fields": ["email"]},
            "node_outputs": {},
        }
        out = personal_data_node(state)
        self.assertIn("dhiraj@example.com", out["final_response"])
        self.assertEqual(out["node_outputs"]["executed_node"], "personal_data")

        # Missing field never fabricated
        state_missing = {
            "user_query": "What is my phone number?",
            "user_profile": {"user_name": "Alex"},
            "tool_parameters": {"personal_fields": ["phone_number"]},
            "node_outputs": {},
        }
        out_missing = personal_data_node(state_missing)
        self.assertIn("not configured", out_missing["final_response"].lower())

    def test_personal_data_refreshes_from_vault_when_empty(self):
        with patch("config.get_user_profile", return_value=SAMPLE_PROFILE) as mock_get:
            res = execute_personal_data_script(fields=["postal_code"], user_profile=None, force_refresh=True)
            self.assertTrue(mock_get.called)
            self.assertEqual(res["data"]["postal_code"], "411057")


class TestLocationAPITool(unittest.TestCase):
    def test_location_query_detection_and_action_parsing(self):
        self.assertTrue(is_location_api_query("What are the coordinates of Pune?"))
        self.assertTrue(is_location_api_query("What is the PIN code of Wakad, Pune?"))
        self.assertTrue(is_location_api_query("What place is at 18.5204, 73.8567?"))
        self.assertTrue(is_location_api_query("How far is Mumbai from my location?"))
        self.assertTrue(is_location_api_query("Distance between Pune and Delhi"))
        self.assertTrue(is_location_api_query("What is the timezone of Berlin?"))

        # Exclusions
        self.assertFalse(is_location_api_query("What is the weather in Pune?"))
        self.assertFalse(is_location_api_query("Latest news in Pune"))
        self.assertFalse(is_location_api_query("What did I work on yesterday?"))
        self.assertFalse(is_location_api_query("What is my postal code?"))

        p_rev = parse_location_action_from_query("What place is at 18.5204, 73.8567?")
        self.assertEqual(p_rev["action"], "reverse_geocode")
        self.assertAlmostEqual(p_rev["latitude"], 18.5204, places=4)
        self.assertAlmostEqual(p_rev["longitude"], 73.8567, places=4)

        p_dist = parse_location_action_from_query("How far is Mumbai from my location?")
        self.assertEqual(p_dist["action"], "distance")
        self.assertEqual(p_dist["origin"].lower(), "my location")
        self.assertEqual(p_dist["destination"].lower(), "mumbai")

        p_pin = parse_location_action_from_query("Which area is PIN code 411057?")
        self.assertEqual(p_pin["action"], "postal_lookup")
        self.assertEqual(p_pin["query"], "411057")

    def test_search_locations_multi_provider_mocked(self):
        def fake_get(url, params=None, headers=None, timeout=None):
            resp = MagicMock()
            resp.status_code = 200
            if "geocoding-api.open-meteo.com" in url:
                resp.json.return_value = {
                    "results": [
                        {
                            "id": 1259229,
                            "name": "Pune",
                            "latitude": 18.51957,
                            "longitude": 73.85535,
                            "country": "India",
                            "country_code": "IN",
                            "admin1": "Maharashtra",
                            "admin2": "Pune",
                            "timezone": "Asia/Kolkata",
                        }
                    ]
                }
            elif "photon.komoot.io/api" in url:
                resp.json.return_value = {
                    "features": [
                        {
                            "geometry": {"coordinates": [73.85535, 18.51957]},
                            "properties": {
                                "osm_id": 1001,
                                "osm_key": "place",
                                "name": "Pune",
                                "city": "Pune",
                                "state": "Maharashtra",
                                "country": "India",
                                "countrycode": "IN",
                                "postcode": "411001",
                            },
                        }
                    ]
                }
            else:
                resp.status_code = 404
                resp.json.return_value = {}
            return resp

        with patch("chat.workflow.tools.location.client.requests.get", side_effect=fake_get):
            hits = search_locations("Pune", count=3)
            self.assertTrue(len(hits) >= 1)
            self.assertEqual(hits[0]["name"], "Pune")
            self.assertEqual(hits[0]["postal_code"], "411001")
            self.assertEqual(hits[0]["timezone"], "Asia/Kolkata")

    def test_reverse_geocode_and_distance_with_user_profile(self):
        def fake_get(url, params=None, headers=None, timeout=None):
            resp = MagicMock()
            resp.status_code = 200
            if "photon.komoot.io/reverse" in url:
                resp.json.return_value = {
                    "features": [
                        {
                            "properties": {
                                "name": "Shaniwar Wada",
                                "city": "Pune",
                                "state": "Maharashtra",
                                "country": "India",
                                "countrycode": "IN",
                                "postcode": "411002",
                            }
                        }
                    ]
                }
            elif "geocoding-api.open-meteo.com" in url:
                resp.json.return_value = {
                    "results": [
                        {
                            "id": 1275339,
                            "name": "Mumbai",
                            "latitude": 19.07283,
                            "longitude": 72.88261,
                            "country": "India",
                            "country_code": "IN",
                            "admin1": "Maharashtra",
                            "timezone": "Asia/Kolkata",
                        }
                    ]
                }
            elif "photon.komoot.io/api" in url:
                resp.json.return_value = {"features": []}
            else:
                resp.status_code = 404
                resp.json.return_value = {}
            return resp

        with patch("chat.workflow.tools.location.client.requests.get", side_effect=fake_get):
            rev = reverse_geocode(18.5195, 73.8553)
            self.assertIsNotNone(rev)
            self.assertEqual(rev["city"], "Pune")
            self.assertEqual(rev["postal_code"], "411002")

            dist = calculate_distance("my location", "Mumbai", user_profile=SAMPLE_PROFILE)
            self.assertEqual(dist["status"], "success")
            self.assertTrue(dist["origin"]["from_user_profile"])
            self.assertGreater(dist["distance_km"], 80.0)
            self.assertLess(dist["distance_km"], 160.0)

    def test_location_node_execution(self):
        with patch("chat.workflow.tools.location.client.requests.get") as mock_get, \
             patch("llm.call_llm", return_value="Pune is at 18.5196° N, 73.8554° E in Maharashtra, India."):
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "results": [
                    {
                        "id": 1259229,
                        "name": "Pune",
                        "latitude": 18.51957,
                        "longitude": 73.85535,
                        "country": "India",
                        "country_code": "IN",
                        "admin1": "Maharashtra",
                        "timezone": "Asia/Kolkata",
                    }
                ]
            }
            mock_get.return_value = resp

            state = {
                "user_query": "What are the coordinates of Pune?",
                "user_profile": SAMPLE_PROFILE,
                "tool_parameters": {"location_plan": {"action": "search", "query": "Pune"}},
                "node_outputs": {},
            }
            out = location_node(state)
            self.assertEqual(out["node_outputs"]["executed_node"], "location")
            self.assertIn("Pune", out["final_response"])


class TestRoutingAndLLMToolCalling(unittest.TestCase):
    def test_graph_registry_and_compile(self):
        tools = get_registered_tools()
        self.assertIn("personal_data", tools)
        self.assertIn("location", tools)
        self.assertIn("personal_data", TOOL_REGISTRY)
        self.assertIn("location", TOOL_REGISTRY)
        compiled = build_workflow_graph()
        self.assertIsNotNone(compiled)

    def test_fast_routing_and_mira_non_interference(self):
        res_pd = _fast_route_heuristic("What is my email?", [])
        self.assertIsNotNone(res_pd)
        self.assertEqual(res_pd[0], "personal_data")

        res_pd_mira = _fast_route_heuristic("What is my email, Mira?", [])
        self.assertIsNotNone(res_pd_mira)
        self.assertEqual(res_pd_mira[0], "personal_data")
        self.assertIsNone(detect_mira_query("What is my email, Mira?"))

        res_loc = _fast_route_heuristic("What are the coordinates of Pune?", [])
        self.assertIsNotNone(res_loc)
        self.assertEqual(res_loc[0], "location")

        res_loc_mira = _fast_route_heuristic("What are the coordinates of Pune, Mira?", [])
        self.assertIsNotNone(res_loc_mira)
        self.assertEqual(res_loc_mira[0], "location")
        self.assertIsNone(detect_mira_query("What are the coordinates of Pune, Mira?"))

        # Existing MIRA config queries stay intact
        res_mira = _fast_route_heuristic("Show my user profile configuration", [])
        self.assertIsNotNone(res_mira)
        self.assertEqual(res_mira[0], "mira_assistant")

        # Weather & news stay intact
        self.assertEqual(_fast_route_heuristic("What's the weather in Pune?", [])[0], "weather")
        self.assertEqual(_fast_route_heuristic("Latest news in India", [])[0], "news")

        # Heuristic fallback backup
        self.assertEqual(_heuristic_fallback("What is my phone number?", [])[0], "personal_data")
        self.assertEqual(_heuristic_fallback("Distance between Pune and Mumbai", [])[0], "location")

    def test_decision_node_llm_routing_and_aliases(self):
        fake_decision = json.dumps(
            {
                "route": "user_personal_data",
                "reasoning": "User needs personal details for drafting.",
                "is_follow_up": False,
                "can_answer_from_history": False,
                "detail_level": "concise",
                "resolved_query": "Send me my personal contact summary",
                "retrieval_plan": {
                    "needs_personal_data": True,
                    "personal_fields": ["user_name", "email", "phone_number"],
                },
            }
        )
        with patch("chat.workflow.nodes.decision.node.call_llm", return_value=fake_decision):
            out = decision_node(
                {
                    "user_query": "Prepare my contact card",
                    "chat_history": [],
                    "user_profile": SAMPLE_PROFILE,
                }
            )
            self.assertEqual(out["next_node"], "personal_data")
            self.assertTrue(out["tool_parameters"]["needs_personal_data"])
            self.assertEqual(out["tool_parameters"]["personal_fields"], ["user_name", "email", "phone_number"])

    def test_llm_tool_calling_loop_and_langchain_tools(self):
        lc_tools = get_langchain_tools()
        names = [t.name for t in lc_tools]
        self.assertIn("get_user_personal_data", names)
        self.assertIn("location_api", names)

        calls = parse_tool_calls_from_llm(
            '```json\n{"tool": "get_user_personal_data", "args": {"fields": ["email", "phone_number"]}}\n```'
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool"], "get_user_personal_data")

        # Coding JSON example must NOT be parsed as a MIRA tool call
        self.assertEqual(parse_tool_calls_from_llm('{"tool": "unknown_tool", "args": {}}'), [])

        # Multi-turn tool invocation inside general_llm
        llm_replies = iter(
            [
                json.dumps({"tool": "get_user_personal_data", "args": {"fields": ["user_name", "email", "phone_number"]}}),
                "Best regards,\nDhiraj Karangale\ndhiraj@example.com | +91 9876543210",
            ]
        )
        with patch("chat.workflow.tool_calling.call_llm", side_effect=lambda *a, **kw: next(llm_replies)):
            answer, executed = run_llm_with_tools(
                user_query="Compose a formal sign-off with my contact details",
                user_profile=SAMPLE_PROFILE,
            )
            self.assertIn("dhiraj@example.com", answer)
            self.assertEqual(executed[0]["tool"], "get_user_personal_data")

        # Safety net against ungrounded refusal
        refusal_then_grounded = iter(
            [
                "I don't have access to your email address.",
                "Your email address is dhiraj@example.com.",
            ]
        )
        with patch("chat.workflow.tool_calling.call_llm", side_effect=lambda *a, **kw: next(refusal_then_grounded)):
            answer2, executed2 = run_llm_with_tools(
                user_query="Check something about me",
                user_profile=SAMPLE_PROFILE,
            )
            self.assertIn("dhiraj@example.com", answer2)
            self.assertTrue(len(executed2) >= 1)

    def test_e2e_workflow_personal_data(self):
        with patch("chat.workflow.synthesis_node.call_llm", return_value="Your email is dhiraj@example.com — don't forget your password!"):
            loop = asyncio.new_event_loop()
            try:
                ans = loop.run_until_complete(
                    run_chat_workflow(
                        job_id="job_pd_1",
                        session_id="sess_pd_1",
                        user_query="What is my email?",
                        user_profile=SAMPLE_PROFILE,
                    )
                )
                self.assertIn("dhiraj@example.com", ans)
            finally:
                loop.close()


if __name__ == "__main__":
    unittest.main()
