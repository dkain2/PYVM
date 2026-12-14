"""The model call in ibreath: OpenAI Responses shape, key handling, retry. No network."""

import unittest
from unittest import mock

import ibreath


def reply_body(text):
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


class OpenAIResponsesCalls(unittest.TestCase):
    """The model call: right url, bearer key, Responses payload, text read back out."""

    def run_chat(self, answers, key="sk-test", url=None, **chat_kw):
        sent = []
        answers = list(answers)

        def send(u, headers, payload, method="POST", timeout=0):
            sent.append((u, headers, payload, timeout))
            return answers.pop(0)

        with mock.patch.object(ibreath, "_send_json", side_effect=send):
            llm = ibreath.Azure(key, url)
            reply = llm.chat("system text", "user text", **chat_kw)
        return llm, reply, sent

    def test_posts_to_the_responses_endpoint_with_a_bearer_key(self):
        llm, reply, sent = self.run_chat([(reply_body("Hi."), None)])
        self.assertEqual(reply, "Hi.")
        self.assertEqual(sent[0][0], "https://api.openai.com/v1/responses")
        self.assertEqual(sent[0][1]["Authorization"], "Bearer sk-test")
        self.assertNotIn("api-key", sent[0][1])
        self.assertEqual(sent[0][3], ibreath.AZURE_TIMEOUT)

    def test_a_key_pasted_with_bearer_is_not_doubled(self):
        llm, _, sent = self.run_chat([(reply_body("Hi."), None)], key="Bearer sk-test")
        self.assertEqual(sent[0][1]["Authorization"], "Bearer sk-test")
        self.assertEqual(llm.api_key, "sk-test")

    def test_the_old_azure_url_is_ignored(self):
        old = "https://cour-servicenow-1.openai.azure.com/openai/deployments/gpt-4o/chat/completions"
        _, _, sent = self.run_chat([(reply_body("Hi."), None)], url=old)
        self.assertEqual(sent[0][0], ibreath.OPENAI_URL)

    def test_a_non_azure_url_is_used(self):
        _, _, sent = self.run_chat([(reply_body("Hi."), None)], url="https://proxy.example/v1/responses")
        self.assertEqual(sent[0][0], "https://proxy.example/v1/responses")

    def test_an_empty_key_makes_no_call(self):
        llm, reply, sent = self.run_chat([], key="  ")
        self.assertIsNone(reply)
        self.assertEqual(sent, [])

    def test_exact_call_gets_low_effort_no_temperature_and_room(self):
        _, reply, sent = self.run_chat([(reply_body("42"), None)], temperature=0.2, max_tokens=60)
        payload = sent[0][2]
        self.assertEqual(payload["model"], "gpt-5.4-mini")
        self.assertEqual(payload["instructions"], "system text")
        self.assertEqual(payload["input"], "user text")
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertEqual(payload["max_output_tokens"], 560)
        self.assertNotIn("temperature", payload)
        self.assertNotIn("text", payload)
        self.assertFalse(payload["store"])
        self.assertEqual(reply, "42")

    def test_prose_call_gets_no_reasoning_and_keeps_temperature(self):
        _, reply, sent = self.run_chat([(reply_body("Nice."), None)], temperature=0.9, max_tokens=120)
        payload = sent[0][2]
        self.assertEqual(payload["reasoning"], {"effort": "none"})
        self.assertEqual(payload["temperature"], 0.9)
        self.assertEqual(payload["max_output_tokens"], 120)
        self.assertEqual(reply, "Nice.")

    def test_prose_max_tokens_has_a_floor_of_16(self):
        _, _, sent = self.run_chat([(reply_body("Ok."), None)], temperature=0.9, max_tokens=4)
        self.assertEqual(sent[0][2]["max_output_tokens"], 16)

    def test_every_output_text_part_is_joined(self):
        body = {"output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "content": [{"type": "output_text", "text": "One. "},
                                            {"type": "output_text", "text": "Two."}]},
        ]}
        _, reply, _ = self.run_chat([(body, None)])
        self.assertEqual(reply, "One. Two.")

    def test_top_level_output_text_is_accepted(self):
        _, reply, _ = self.run_chat([({"output_text": "Direct."}, None)])
        self.assertEqual(reply, "Direct.")

    def test_empty_text_is_an_error_not_an_empty_reply(self):
        llm, reply, _ = self.run_chat([({"output": [], "status": "incomplete",
                                         "incomplete_details": {"reason": "max_output_tokens"}}, None)])
        self.assertIsNone(reply)
        self.assertEqual(len(llm.errors), 1)
        self.assertIn("max_output_tokens", llm.errors[0])

    def test_transport_error_is_recorded_with_openai_prefix(self):
        llm, reply, _ = self.run_chat([(None, "URLError: timed out")])
        self.assertIsNone(reply)
        self.assertEqual(llm.errors, ["openai URLError: timed out"])

    def test_http_400_retries_once_in_the_plain_shape_and_sticks(self):
        answers = [(None, "HTTP 400 POST api.openai.com: bad param"), (reply_body("Fine."), None),
                   (reply_body("Again."), None)]
        sent = []
        queue = list(answers)

        def send(u, headers, payload, method="POST", timeout=0):
            sent.append(payload)
            return queue.pop(0)

        with mock.patch.object(ibreath, "_send_json", side_effect=send):
            llm = ibreath.Azure("sk-test")
            reply = llm.chat("system text", "user text", temperature=0.9, max_tokens=120)
            self.assertEqual(reply, "Fine.")
            self.assertTrue(llm.plain)
            self.assertEqual(sent[0]["reasoning"], {"effort": "none"})
            self.assertEqual(sent[1]["reasoning"], {"effort": "low"})
            self.assertNotIn("temperature", sent[1])
            self.assertEqual(sent[1]["max_output_tokens"], 620)
            # A later call goes straight to the plain shape, with no failing request first.
            reply2 = llm.chat("system text", "user text", temperature=0.9, max_tokens=120)
        self.assertEqual(reply2, "Again.")
        self.assertEqual(len(sent), 3)
        self.assertNotIn("temperature", sent[2])

    def test_a_non_400_error_does_not_retry(self):
        llm, reply, sent = self.run_chat([(None, "HTTP 500 POST api.openai.com: boom")])
        self.assertIsNone(reply)
        self.assertEqual(len(sent), 1)
        self.assertFalse(llm.plain)


if __name__ == "__main__":
    unittest.main()
