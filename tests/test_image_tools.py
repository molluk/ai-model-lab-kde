from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import image_tools


class TestImageTools(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cli = self.root / "llama-mtmd-cli"
        self.cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.cli.chmod(0o755)
        self.model = self.root / "Unlimited-SVG-Q8_0.gguf"
        self.model.write_bytes(b"test")
        self.mmproj = self.root / "mmproj-Unlimited-SVG-F16.gguf"
        self.mmproj.write_bytes(b"test")
        self.image = self.root / "source.png"
        self.image.write_bytes(b"not a decoded image; command validation only")
        self.output = self.root / "result.svg"
        self.config = {
            "cli": str(self.cli),
            "model": str(self.model),
            "mmproj": str(self.mmproj),
            "context": 32768,
            "max_tokens": 30000,
            "gpu_layers": 99,
            "temperature": 0.0,
            "flash_attn": True,
            "keep_mmproj_on_cpu": True,
            "prompt": "SVG:",
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_build_command_uses_argv_and_supported_flags(self):
        command = image_tools.build_command(self.config, self.image)
        self.assertEqual(command[0], str(self.cli))
        self.assertEqual(command[command.index("--image") + 1], str(self.image))
        self.assertEqual(command[command.index("--mmproj") + 1], str(self.mmproj))
        self.assertEqual(command[command.index("--chat-template") + 1], "deepseek-ocr")
        self.assertIn("--no-mmproj-offload", command)
        self.assertEqual(command[command.index("--flash-attn") + 1], "on")
        self.assertNotIn("--simple-io", command)
        self.assertNotIn(";", command)

    def test_build_command_rejects_missing_input(self):
        with self.assertRaises(FileNotFoundError):
            image_tools.build_command(self.config, self.root / "missing.png")

    def test_build_command_rejects_invalid_limits(self):
        config = dict(self.config, context=1024)
        with self.assertRaises(ValueError):
            image_tools.build_command(config, self.image)

    def test_extract_svg_ignores_leading_cli_text_and_validates_xml(self):
        result = image_tools.extract_svg(
            'warning\n\n<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>\n'
        )
        self.assertTrue(result.startswith("<svg"))
        self.assertTrue(result.endswith("</svg>\n"))

    def test_extract_svg_rejects_non_svg_and_malformed_xml(self):
        with self.assertRaises(ValueError):
            image_tools.extract_svg("plain model output")
        with self.assertRaises(ValueError):
            image_tools.extract_svg("<svg><path></svg>")

    def test_extract_svg_rejects_active_or_remote_content(self):
        unsafe = (
            '<svg><script>alert(1)</script></svg>',
            '<svg><rect onload="alert(1)"/></svg>',
            '<svg><image href="https://example.invalid/image.png"/></svg>',
            '<svg><a href="javascript:alert(1)">x</a></svg>',
            '<svg><foreignObject><div>HTML</div></foreignObject></svg>',
            '<svg><style>@import "remote.css";</style></svg>',
            '<svg><rect style="fill:url(remote.svg)"/></svg>',
            '<svg xml:base="https://example.invalid/"><use href="#a"/></svg>',
        )
        for source in unsafe:
            with self.subTest(source=source), self.assertRaises(ValueError):
                image_tools.extract_svg(source)

    def test_local_fragment_gradient_is_allowed(self):
        text = '<svg><style>.a{fill:url(#paint)}</style><rect fill="url(#paint)"/></svg>'
        self.assertEqual(image_tools.extract_svg(text), text + "\n")

    def test_save_svg_writes_validated_file(self):
        path = image_tools.save_svg(
            self.output,
            '<svg xmlns="http://www.w3.org/2000/svg"><rect width="2" height="2"/></svg>',
        )
        self.assertEqual(path, self.output)
        self.assertTrue(path.is_file())
        self.assertIn("<svg", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
