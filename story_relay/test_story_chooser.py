"""Tests for story_chooser.py's model call. Standard library only, no network.

    python3 test_story_chooser.py

Run before and after every change to the step. The call is faked at _send_json, so no request
leaves this machine.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import story_chooser as sc  # noqa: E402


def reply_body(text):
    """What POST /v1/responses returns: a reasoning item, then the message."""
    return {"status": "completed", "output": [
        {"type": "reasoning", "summary": []},
        {"type": "message", "role": "assistant",
         "content": [{"type": "output_text", "text": text}]}]}


class OpenAIResponsesCalls(unittest.TestCase):
    """The model call: right url, bearer key, Responses payload, text read back out."""

    def run_chat(self, answers, key="sk-test", url=None, **chat_kw):
        sent = []
        answers = list(answers)

        def send(u, headers, payload, method="POST", timeout=0):
            sent.append((u, headers, payload))
            return answers.pop(0)

        saved = sc._send_json
        sc._send_json = send
        try:
            llm = sc.Azure(key, url)
            reply = llm.chat("system text", "user text", **chat_kw)
        finally:
            sc._send_json = saved
        return llm, reply, sent

    def test_the_azure_name_is_the_openai_class(self):
        self.assertIs(sc.Azure, sc.OpenAIResponses)
        self.assertEqual(sc.AZURE_URL, sc.OPENAI_URL)

    def test_posts_to_the_responses_endpoint_with_a_bearer_key(self):
        llm, reply, sent = self.run_chat([(reply_body('{"a": 1}'), None)])
        self.assertEqual(reply, '{"a": 1}')
        self.assertEqual(sent[0][0], "https://api.openai.com/v1/responses")
        self.assertEqual(sent[0][1]["Authorization"], "Bearer sk-test")
        self.assertNotIn("api-key", sent[0][1])

    def test_a_key_pasted_with_bearer_is_not_doubled(self):
        llm, _, sent = self.run_chat([(reply_body("{}"), None)], key="Bearer sk-test")
        self.assertEqual(sent[0][1]["Authorization"], "Bearer sk-test")
        self.assertEqual(llm.api_key, "sk-test")

    def test_the_old_azure_url_is_ignored(self):
        old = ("https://cour-servicenow-1.openai.azure.com/openai/deployments/"
               "gpt-4o/chat/completions?api-version=2024-10-21")
        _, _, sent = self.run_chat([(reply_body("{}"), None)], url=old)
        self.assertEqual(sent[0][0], sc.OPENAI_URL)

    def test_a_non_azure_url_is_used(self):
        _, _, sent = self.run_chat([(reply_body("{}"), None)], url="https://proxy.example/v1/responses")
        self.assertEqual(sent[0][0], "https://proxy.example/v1/responses")

    def test_exact_call_gets_json_low_effort_and_room_to_think(self):
        _, reply, sent = self.run_chat([(reply_body('{"a": 1}'), None)], max_tokens=2600,
                                       temperature=0.3)
        payload = sent[0][2]
        self.assertEqual(payload["model"], sc.OPENAI_MODEL)
        self.assertEqual(payload["instructions"], "system text")
        self.assertIn("Return JSON only", payload["input"])      # the user text never said JSON
        self.assertEqual(payload["text"], {"format": {"type": "json_object"}})
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertEqual(payload["max_output_tokens"], 2600 + 500)
        self.assertNotIn("temperature", payload)
        self.assertNotIn("max_tokens", payload)
        self.assertNotIn("messages", payload)
        self.assertNotIn("response_format", payload)
        self.assertFalse(payload["store"])
        self.assertEqual(reply, '{"a": 1}')

    def test_user_text_that_says_json_is_not_appended_to(self):
        sent = []
        saved = sc._send_json
        sc._send_json = lambda u, h, p, *a, **k: (sent.append(p), (reply_body("{}"), None))[1]
        try:
            sc.Azure("sk-test").chat("system", "Reply in JSON.", temperature=0.3)
        finally:
            sc._send_json = saved
        self.assertEqual(sent[0]["input"], "Reply in JSON.")

    def test_warm_call_keeps_temperature_and_has_no_reasoning(self):
        _, _, sent = self.run_chat([(reply_body("{}"), None)], temperature=0.9, max_tokens=500)
        payload = sent[0][2]
        self.assertEqual(payload["reasoning"], {"effort": "none"})
        self.assertEqual(payload["temperature"], 0.9)
        self.assertEqual(payload["max_output_tokens"], 500)
        self.assertEqual(payload["text"], {"format": {"type": "json_object"}})

    def test_output_text_parts_are_joined_and_reasoning_is_skipped(self):
        body = {"status": "completed", "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "content": [{"type": "output_text", "text": '{"a": '},
                                            {"type": "output_text", "text": "1}"}]}]}
        _, reply, _ = self.run_chat([(body, None)])
        self.assertEqual(reply, '{"a": 1}')

    def test_top_level_output_text_is_accepted(self):
        _, reply, _ = self.run_chat([({"output_text": '{"b": 2}', "output": []}, None)])
        self.assertEqual(reply, '{"b": 2}')

    def test_empty_text_is_an_error_not_an_empty_reply(self):
        body = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                "output": [{"type": "reasoning", "summary": []}]}
        llm, reply, _ = self.run_chat([(body, None)])
        self.assertIsNone(reply)
        self.assertEqual(len(llm.errors), 1)
        self.assertTrue(llm.errors[0].startswith("openai: no text"))
        self.assertIn("max_output_tokens", llm.errors[0])

    def test_non_dict_answer_is_an_unexpected_shape(self):
        llm, reply, _ = self.run_chat([("not a dict", None)])
        self.assertIsNone(reply)
        self.assertEqual(llm.errors, ["openai: unexpected response shape"])

    def test_http_error_is_noted_with_the_openai_prefix(self):
        llm, reply, sent = self.run_chat([(None, "HTTP 500 POST api.openai.com: boom")])
        self.assertIsNone(reply)
        self.assertEqual(llm.errors, ["openai HTTP 500 POST api.openai.com: boom"])
        self.assertEqual(len(sent), 1)                 # a 500 is not retried
        self.assertFalse(llm.plain)

    def test_http_400_retries_once_with_the_plain_shape(self):
        llm, reply, sent = self.run_chat(
            [(None, "HTTP 400 POST api.openai.com: unsupported temperature"), (reply_body("{}"), None)],
            temperature=0.9, max_tokens=500)
        self.assertEqual(reply, "{}")
        self.assertEqual(len(sent), 2)
        self.assertTrue(llm.plain)
        self.assertEqual(llm.calls, 1)                 # the retry is one call
        plain = sent[1][2]
        self.assertEqual(plain["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", plain)
        self.assertEqual(plain["max_output_tokens"], 500 + 500)

    def test_after_a_400_every_later_call_uses_the_plain_shape(self):
        sent = []
        answers = [(None, "HTTP 400 POST x: nope"), (reply_body("{}"), None), (reply_body("{}"), None)]
        saved = sc._send_json

        def send(u, h, p, *a, **k):
            sent.append(p)
            return answers.pop(0)

        sc._send_json = send
        try:
            llm = sc.Azure("sk-test")
            llm.chat("s", "u", temperature=0.9, max_tokens=100)
            llm.chat("s", "u", temperature=0.9, max_tokens=100)
        finally:
            sc._send_json = saved
        self.assertEqual(len(sent), 3)                 # 400, retry, then one call, no new 400 first
        self.assertEqual(sent[2]["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", sent[2])
        self.assertEqual(llm.calls, 2)


if __name__ == "__main__":
    unittest.main()
