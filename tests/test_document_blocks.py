import unittest

from server import _markdown_to_blocks


class MarkdownToBlocksTests(unittest.TestCase):
    def test_basic_markdown_conversion(self):
        blocks = _markdown_to_blocks(
            "# 标题\n普通段落\n- 列表项\n1. 有序项\n> 引用"
        )
        self.assertEqual([b["block_type"] for b in blocks], [3, 2, 12, 13, 15])
        self.assertEqual(
            blocks[0]["heading1"]["elements"][0]["text_run"]["content"],
            "标题",
        )

    def test_empty_content(self):
        self.assertEqual(_markdown_to_blocks(" \n\n"), [])

    def test_code_fence(self):
        blocks = _markdown_to_blocks("```python\nprint('ok')\n```")
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["block_type"], 14)
        self.assertEqual(
            blocks[0]["code"]["elements"][0]["text_run"]["content"],
            "print('ok')",
        )


if __name__ == "__main__":
    unittest.main()
