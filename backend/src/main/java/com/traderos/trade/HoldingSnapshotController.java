package com.traderos.trade;

import com.fasterxml.jackson.databind.JsonNode;
import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.ByteArrayResource;
import org.springframework.http.*;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.support.GeneratedKeyHolder;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.util.MultiValueMap;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.security.MessageDigest;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.HexFormat;
import java.util.List;
import java.util.Objects;
import java.util.Optional;

/** 保存 OCR 识别的持仓快照；持仓数据与逐笔成交日志严格分离。 */
@RestController
@RequestMapping("/api/v1/holding-snapshots")
public class HoldingSnapshotController {
    private final RestClient quant;
    private final JdbcClient jdbc;

    public HoldingSnapshotController(RestClient.Builder builder, JdbcClient jdbc,
                                     @Value("${traderos.quant-base-url}") String baseUrl) {
        this.quant = builder.baseUrl(baseUrl).build();
        this.jdbc = jdbc;
    }

    /** 识别并保存一张持仓表；相同用户重复上传同一文件时直接返回已有快照。 */
    @PostMapping(value = "/imports", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    @Transactional
    public ApiResponse<SnapshotResult> upload(@AuthenticationPrincipal UserPrincipal user,
                                               @RequestPart("file") MultipartFile file) {
        validate(file);
        String fileHash = hash(file);
        Optional<Long> existing = jdbc.sql("select id from holding_snapshots where user_id=:userId and file_hash=:hash")
                .param("userId", user.id()).param("hash", fileHash).query(Long.class).optional();
        if (existing.isPresent()) {
            int count = itemCount(existing.get());
            return ApiResponse.ok(new SnapshotResult(existing.get(), "DUPLICATE", BigDecimal.ONE, count,
                    List.of("这张持仓截图已经导入过，不会重复保存")));
        }

        JsonNode recognized = recognize(file);
        if (!"HOLDING_SNAPSHOT".equals(recognized.path("documentType").asText()))
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "not a holding snapshot");
        JsonNode positions = recognized.path("fields").path("positions");
        if (!recognized.path("autoSaveEligible").asBoolean() || !positions.isArray() || positions.isEmpty())
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "holding fields need confirmation");

        LocalDateTime capturedAt = LocalDateTime.now();
        long snapshotId = insertSnapshot(user.id(), fileHash, capturedAt);
        positions.forEach(position -> insertItem(snapshotId, capturedAt.toLocalDate(), position));
        List<String> warnings = List.of("持仓快照已保存；逐笔成交时间和手续费仍需手工补充或上传成交明细");
        return ApiResponse.ok(new SnapshotResult(snapshotId, "SAVED",
                recognized.path("confidence").decimalValue(), positions.size(), warnings));
    }

    /** 按上传时间倒序返回当前用户的快照及持仓明细。 */
    @GetMapping
    public ApiResponse<List<SnapshotView>> snapshots(@AuthenticationPrincipal UserPrincipal user,
                                                      @RequestParam(defaultValue = "20") int limit) {
        int safeLimit = Math.max(1, Math.min(limit, 100));
        List<SnapshotHeader> headers = jdbc.sql("select id,captured_at from holding_snapshots " +
                        "where user_id=:userId order by captured_at desc limit :limit")
                .param("userId", user.id()).param("limit", safeLimit).query(SnapshotHeader.class).list();
        return ApiResponse.ok(headers.stream().map(header -> new SnapshotView(
                header.id(), header.capturedAt(), items(header.id()))).toList());
    }

    private JsonNode recognize(MultipartFile file) {
        try {
            byte[] bytes = file.getBytes();
            var resource = new ByteArrayResource(bytes) {
                @Override public String getFilename() { return "holding-snapshot.png"; }
            };
            HttpHeaders partHeaders = new HttpHeaders();
            partHeaders.setContentType(MediaType.parseMediaType(Objects.requireNonNull(file.getContentType())));
            MultiValueMap<String, Object> body = new LinkedMultiValueMap<>();
            body.add("files", new HttpEntity<>(resource, partHeaders));
            return quant.post().uri("/internal/v1/ocr/trade-screenshots")
                    .contentType(MediaType.MULTIPART_FORM_DATA).body(body).retrieve().body(JsonNode.class);
        } catch (ResponseStatusException exception) {
            throw exception;
        } catch (Exception exception) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "OCR unavailable", exception);
        }
    }

    private long insertSnapshot(long userId, String fileHash, LocalDateTime capturedAt) {
        var keyHolder = new GeneratedKeyHolder();
        jdbc.sql("insert into holding_snapshots(user_id,source,file_hash,captured_at) values (:userId,'SCREENSHOT_OCR',:hash,:capturedAt)")
                .param("userId", userId).param("hash", fileHash).param("capturedAt", capturedAt).update(keyHolder, "id");
        return Objects.requireNonNull(keyHolder.getKey()).longValue();
    }

    private void insertItem(long snapshotId, LocalDate capturedDate, JsonNode item) {
        Integer holdingDays = nullableInteger(item, "holdingDays");
        LocalDate estimatedEntryDate = holdingDays == null || holdingDays < 1
                ? null : capturedDate.minusDays(holdingDays - 1L);
        jdbc.sql("insert into holding_snapshot_items(snapshot_id,symbol,name,quantity,available_quantity,frozen_quantity," +
                        "cost_price,current_price,market_value,profit_loss,profit_loss_pct,position_pct,holding_days,estimated_entry_date) " +
                        "values (:snapshotId,:symbol,:name,:quantity,:available,:frozen,:cost,:current,:marketValue,:profitLoss,:profitLossPct,:positionPct,:holdingDays,:entryDate)")
                .param("snapshotId", snapshotId).param("symbol", item.path("symbol").asText())
                .param("name", item.path("name").asText()).param("quantity", decimal(item, "quantity"))
                .param("available", nullableDecimal(item, "availableQuantity"))
                .param("frozen", nullableDecimal(item, "frozenQuantity"))
                .param("cost", decimal(item, "costPrice")).param("current", decimal(item, "currentPrice"))
                .param("marketValue", decimal(item, "marketValue"))
                .param("profitLoss", nullableDecimal(item, "profitLoss"))
                .param("profitLossPct", nullableDecimal(item, "profitLossPct"))
                .param("positionPct", nullableDecimal(item, "positionPct"))
                .param("holdingDays", holdingDays).param("entryDate", estimatedEntryDate).update();
    }

    private List<HoldingItemView> items(long snapshotId) {
        return jdbc.sql("select symbol,name,quantity,available_quantity,cost_price,current_price,market_value," +
                        "profit_loss,profit_loss_pct,position_pct,holding_days,estimated_entry_date " +
                        "from holding_snapshot_items where snapshot_id=:id order by market_value desc")
                .param("id", snapshotId).query(HoldingItemView.class).list();
    }

    private int itemCount(long snapshotId) {
        return jdbc.sql("select count(*) from holding_snapshot_items where snapshot_id=:id")
                .param("id", snapshotId).query(Integer.class).single();
    }

    private static BigDecimal decimal(JsonNode item, String field) {
        return new BigDecimal(item.path(field).asText());
    }

    private static BigDecimal nullableDecimal(JsonNode item, String field) {
        String value = item.path(field).asText(null);
        return value == null ? null : new BigDecimal(value);
    }

    private static Integer nullableInteger(JsonNode item, String field) {
        String value = item.path(field).asText(null);
        return value == null ? null : Integer.valueOf(value);
    }

    private static void validate(MultipartFile file) {
        if (file == null || file.isEmpty() || file.getSize() > 10L * 1024 * 1024)
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "invalid image size");
        if (!List.of("image/png", "image/jpeg").contains(file.getContentType()))
            throw new ResponseStatusException(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "unsupported image type");
    }

    private static String hash(MultipartFile file) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(file.getBytes()));
        } catch (Exception exception) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "cannot read image", exception);
        }
    }

    public record SnapshotResult(long snapshotId, String status, BigDecimal confidence, int positionCount,
                                 List<String> warnings) {}
    private record SnapshotHeader(long id, LocalDateTime capturedAt) {}
    public record SnapshotView(long id, LocalDateTime capturedAt, List<HoldingItemView> positions) {}
    public record HoldingItemView(String symbol, String name, BigDecimal quantity, BigDecimal availableQuantity,
                                  BigDecimal costPrice, BigDecimal currentPrice, BigDecimal marketValue,
                                  BigDecimal profitLoss, BigDecimal profitLossPct, BigDecimal positionPct,
                                  Integer holdingDays, LocalDate estimatedEntryDate) {}
}
