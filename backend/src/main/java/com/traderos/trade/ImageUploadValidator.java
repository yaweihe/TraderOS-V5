package com.traderos.trade;

import org.springframework.http.HttpStatus;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.io.IOException;
import java.util.List;

/** Validates both declared MIME type and binary signature before OCR processing. */
final class ImageUploadValidator {
    private static final long MAX_BYTES = 10L * 1024 * 1024;
    private static final List<String> ALLOWED_TYPES = List.of("image/png", "image/jpeg");

    private ImageUploadValidator() {}

    static void validate(MultipartFile file) {
        if (file == null || file.isEmpty() || file.getSize() > MAX_BYTES) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "invalid image size");
        }
        if (!ALLOWED_TYPES.contains(file.getContentType())) {
            throw new ResponseStatusException(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "unsupported image type");
        }
        try {
            byte[] signature = file.getInputStream().readNBytes(8);
            boolean png = "image/png".equals(file.getContentType()) && isPng(signature);
            boolean jpeg = "image/jpeg".equals(file.getContentType()) && isJpeg(signature);
            if (!png && !jpeg) {
                throw new ResponseStatusException(HttpStatus.UNSUPPORTED_MEDIA_TYPE,
                        "image content does not match declared type");
            }
        } catch (IOException exception) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "cannot read image", exception);
        }
    }

    private static boolean isPng(byte[] bytes) {
        byte[] expected = {(byte) 0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a};
        return bytes.length >= expected.length && java.util.Arrays.equals(bytes, expected);
    }

    private static boolean isJpeg(byte[] bytes) {
        return bytes.length >= 3 && bytes[0] == (byte) 0xff
                && bytes[1] == (byte) 0xd8 && bytes[2] == (byte) 0xff;
    }
}
