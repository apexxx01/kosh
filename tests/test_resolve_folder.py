"""A folder dragged in from Finder arrives as a bare name or a file:// URL; both must become a real path."""
import os
import tempfile
import unittest
from unittest import mock

from kosh.server import resolve_folder


class ResolveFolderTests(unittest.TestCase):
    def test_full_and_home_paths_pass_through(self):
        self.assertEqual(resolve_folder("/tmp"), "/tmp")
        self.assertEqual(resolve_folder("  ~/Downloads "), "~/Downloads")
        self.assertEqual(resolve_folder(":demo"), ":demo")

    def test_file_url_is_decoded(self):
        self.assertEqual(resolve_folder("file:///Users/me/My%20Notes/"), "/Users/me/My Notes/")
        self.assertEqual(resolve_folder("file://localhost/tmp/x"), "/tmp/x")

    def test_bare_name_is_found_in_the_usual_places(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, "Documents", "thesis"))
            os.makedirs(os.path.join(home, "Downloads"))
            with mock.patch.dict(os.environ, {"HOME": home}):
                self.assertEqual(resolve_folder("Downloads"), os.path.join(home, "Downloads"))
                self.assertEqual(resolve_folder("thesis"), os.path.join(home, "Documents", "thesis"))
                self.assertEqual(resolve_folder("nowhere"), "nowhere")


if __name__ == "__main__":
    unittest.main()
