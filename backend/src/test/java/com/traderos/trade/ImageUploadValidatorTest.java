package com.traderos.trade;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.web.server.ResponseStatusException;

import static org.assertj.core.api.Assertions.assertThatThrownBy;

class ImageUploadValidatorTest {
    @Test
    void acceptsMatchingPngAndJpegSignatures() {
        ImageUploadValidator.validate(new MockMultipartFile(
                "file", "trade.png", "image/png",
                new byte[]{(byte) 0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a}));
        ImageUploadValidator.validate(new MockMultipartFile(
                "file", "trade.jpg", "image/jpeg",
                new byte[]{(byte) 0xff, (byte) 0xd8, (byte) 0xff, 0x01}));
    }

    @Test
    void rejectsTextDisguisedAsImageAndMismatchedSignature() {
        assertThatThrownBy(() -> ImageUploadValidator.validate(new MockMultipartFile(
                "file", "fake.png", "image/png", "not-an-image".getBytes())))
                .isInstanceOf(ResponseStatusException.class);
        assertThatThrownBy(() -> ImageUploadValidator.validate(new MockMultipartFile(
                "file", "wrong.png", "image/png",
                new byte[]{(byte) 0xff, (byte) 0xd8, (byte) 0xff})))
                .isInstanceOf(ResponseStatusException.class);
    }
}
