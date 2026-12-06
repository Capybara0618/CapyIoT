import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from real_agent_evaluation import provider_override, validate_questions


class RealEvaluationContractTests(unittest.TestCase):
    def test_provider_override_limits_requests_and_does_not_inline_credential(self):
        value = provider_override(
            Path("private-key-file"), "configured-model", "https://provider.invalid"
        )
        env = value["services"]["agent-service"]["environment"]
        self.assertEqual(env["AGENT_MAX_MODEL_REQUESTS"], "6")
        self.assertEqual(env["AGENT_MAX_TOOL_CALLS"], "6")
        self.assertNotIn("DEEPSEEK_API_KEY", env)
        self.assertEqual(env["AGENT_ALLOW_INSECURE_MODEL_ENDPOINT"], "false")

    def test_credentials_in_urls_and_insecure_endpoints_rejected(self):
        for url in (
            "http://provider.invalid",
            "https://user:secret@provider.invalid",
            "https://provider.invalid?key=secret",
            "https://provider.invalid#fragment",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                provider_override(Path("unused"), "model", url)

    def test_question_batch_cannot_silently_repeat_or_expand(self):
        one = {
            "name": "recovery",
            "content": "Check recovery",
            "expectedStatus": "SUCCEEDED",
        }
        self.assertEqual(validate_questions([one]), [one])
        for invalid in (
            [],
            [one, one],
            [one] * 4,
            [{**one, "expectedStatus": "EXECUTED"}],
            [{**one, "name": "../escape"}],
        ):
            with self.assertRaises(ValueError):
                validate_questions(invalid)


if __name__ == "__main__":
    unittest.main()
