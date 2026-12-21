import os
import tempfile
import unittest

import local_paths


class PagesDirTest(unittest.TestCase):
    def test_env_wins_on_every_os(self):
        for windows in (True, False):
            self.assertEqual(local_paths.pages_dir({"TUBE_PAGES_DIR": "/x/pages"}, windows), "/x/pages")

    def test_windows_keeps_the_old_location(self):
        self.assertEqual(local_paths.pages_dir({}, True), r"C:\temp\html")

    def test_other_os_uses_home(self):
        self.assertEqual(local_paths.pages_dir({}, False), os.path.join(os.path.expanduser("~"), "tube_summary", "html"))


class PublishRepoTest(unittest.TestCase):
    def test_env_wins(self):
        self.assertEqual(local_paths.publish_repo({"TUBE_PAGES_REPO": "/x/tube_pages"}, True), "/x/tube_pages")

    def test_sibling_folder_is_used_when_it_exists(self):
        with tempfile.TemporaryDirectory() as d:
            here = os.path.join(d, "to_tube_summary")
            sibling = os.path.join(d, "tube_pages")
            os.makedirs(here)
            os.makedirs(sibling)
            for windows in (True, False):
                self.assertEqual(local_paths.publish_repo({}, windows, here), sibling)

    def test_without_sibling(self):
        with tempfile.TemporaryDirectory() as d:
            here = os.path.join(d, "to_tube_summary")
            os.makedirs(here)
            self.assertEqual(local_paths.publish_repo({}, True, here), r"C:\work\script\tube_pages")
            self.assertEqual(local_paths.publish_repo({}, False, here), os.path.join(d, "tube_pages"))


if __name__ == "__main__":
    unittest.main()
