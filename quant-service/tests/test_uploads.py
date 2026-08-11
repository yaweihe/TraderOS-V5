import unittest

from app.uploads import PNG_SIGNATURE, valid_image_content


class ImageContentValidationTest(unittest.TestCase):
    def test_matching_signatures_are_accepted(self):
        self.assertTrue(valid_image_content("image/png", PNG_SIGNATURE + b"payload"))
        self.assertTrue(valid_image_content("image/jpeg", b"\xff\xd8\xffpayload"))

    def test_disguised_and_mismatched_content_is_rejected(self):
        self.assertFalse(valid_image_content("image/png", b"not-an-image"))
        self.assertFalse(valid_image_content("image/png", b"\xff\xd8\xffpayload"))
        self.assertFalse(valid_image_content("text/plain", PNG_SIGNATURE))


if __name__ == "__main__":
    unittest.main()
