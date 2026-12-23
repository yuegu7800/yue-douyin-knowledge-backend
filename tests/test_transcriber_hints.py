import unittest

from script.transcriber import build_transcription_hints


class TranscriberHintTests(unittest.TestCase):
    def test_unrelated_titles_do_not_inherit_a_fixed_domain(self):
        _, words = build_transcription_hints("清晨的海面")
        self.assertEqual(words, "")

    def test_user_terms_are_prioritized_and_deduplicated(self):
        _, words = build_transcription_hints("角色 #留白 #创作", "", "林岸， 顾小满、留白,林岸")
        self.assertEqual(words, "林岸, 顾小满, 留白, 创作")

    def test_includes_metadata_and_domain_terms(self):
        prompt, hotwords = build_transcription_hints(
            "恋爱技巧 #高情商回复 #配音",
            "测试作者",
        )

        self.assertIn("恋爱技巧", prompt)
        self.assertIn("测试作者", prompt)
        self.assertIn("高情商回复", hotwords)
        self.assertIn("配音", hotwords)
        self.assertIn("顾虑", hotwords)

    def test_normalizes_metadata(self):
        prompt, hotwords = build_transcription_hints(
            "  标题\n\t内容  #情感  ",
            " 作者\n名 ",
        )

        self.assertIn("标题 内容 #情感", prompt)
        self.assertIn("作者 名", prompt)
        self.assertIn("情感", hotwords)
