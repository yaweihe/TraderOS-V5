package com.traderos.trade;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import com.traderos.common.RequestTraceFilter;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import org.springframework.beans.factory.annotation.Qualifier;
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
import java.time.LocalDateTime;
import java.util.*;

/**
 * 导入交易截图并编排 OCR、股票匹配、置信度门控与成交保存。
 * 图片只在内存中处理，数据库仅保存 SHA-256 摘要和结构化识别结果。
 */
@RestController
@RequestMapping("/api/v1/trade-records/imports")
public class TradeImportController {
    private static final int OCR_PARSER_VERSION = 7;
    private final RestClient quant;
    private final JdbcClient jdbc;
    private final ObjectMapper mapper;

    public TradeImportController(@Qualifier("quantRestClient") RestClient quant,
                                 JdbcClient jdbc, ObjectMapper mapper) {
        this.quant = quant;
        this.jdbc = jdbc;
        this.mapper = mapper;
    }

    /** 高置信结果自动生成成交；其他结果保留为待确认导入草稿。 */
    @PostMapping(consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    @Transactional
    public ApiResponse<ImportResult> upload(@AuthenticationPrincipal UserPrincipal user,
                                            @RequestPart("files") List<MultipartFile> files) {
        validateFiles(files);
        String batchHash = batchHash(files);
        Optional<ExistingImport> existing = findExistingImport(user.id(), batchHash);
        List<Long> existingRecordIds = existing.map(row -> recordIds(row.id())).orElseGet(ArrayList::new);
        if (existing.filter(row -> row.parserVersion() >= OCR_PARSER_VERSION && row.completed())
                .isPresent() && !existingRecordIds.isEmpty())
            return ApiResponse.ok(existing.get().asDuplicate(existingRecordIds));
        JsonNode recognized = recognize(files);
        if (recognized instanceof com.fasterxml.jackson.databind.node.ObjectNode object)
            object.put("taskId", RequestTraceFilter.currentTaskId());
        JsonNode fields = recognized.path("fields");
        List<JsonNode> trades = recognizedTrades(recognized);
        List<Optional<Long>> stockIds = trades.stream().map(this::resolveStock).toList();
        for (int index = 0; index < trades.size(); index++) {
            int tradeIndex = index;
            stockIds.get(index).ifPresent(id -> normalizeStock(trades.get(tradeIndex), id));
        }
        if (!stockIds.isEmpty()) stockIds.get(0).ifPresent(id -> normalizeStock(fields, id));
        boolean eligible = recognized.path("autoSaveEligible").asBoolean()
                && !stockIds.isEmpty() && stockIds.stream().allMatch(Optional::isPresent);
        String status = eligible ? "AUTO_SAVED" : "NEEDS_CONFIRMATION";
        long importId = existing.map(ExistingImport::id)
                .orElseGet(() -> insertImport(user.id(), status, recognized, files, batchHash));
        if (existing.isPresent()) updateImport(importId, status, recognized);
        List<Long> recordIds = existingRecordIds;
        if (eligible) {
            for (int index = 0; index < trades.size(); index++) {
                JsonNode trade = trades.get(index);
                long stockId = stockIds.get(index).orElseThrow();
                if (index < recordIds.size()) {
                    updateRecord(recordIds.get(index), user.id(), stockId, trade);
                } else {
                    long recordId = findMatchingRecord(user.id(), stockId, trade)
                            .orElseGet(() -> insertRecord(user.id(), stockId, trade, "截图 OCR 自动导入"));
                    linkRecord(importId, recordId, index);
                    recordIds.add(recordId);
                }
            }
        }
        return ApiResponse.ok(new ImportResult(importId, status, recognized.path("confidence").decimalValue(),
                fields, recognized.path("trades"), recognized.path("fieldConfidence"), recognized.path("warnings"),
                recordIds.isEmpty() ? null : recordIds.get(0), recordIds));
    }

    /** 查询本人单次 OCR 导入的完整草稿和关联成交，不返回文件摘要。 */
    @GetMapping("/{importId}")
    public ApiResponse<ImportDetail> detail(@AuthenticationPrincipal UserPrincipal user,
                                           @PathVariable long importId) {
        ImportDetail detail = jdbc.sql("""
                        select id,status,confidence,fields_json,trades_json,warnings_json,parser_version,task_id,
                               created_at,confirmed_at
                        from trade_imports where id=:id and user_id=:userId
                        """).param("id", importId).param("userId", user.id())
                .query((rs, rowNum) -> new ImportDetail(
                        rs.getLong("id"), rs.getString("status"), rs.getBigDecimal("confidence"),
                        parseJson(rs.getString("fields_json")), detailTrades(importId, user.id(),
                                rs.getString("status"), rs.getString("trades_json")),
                        parseJson(rs.getString("warnings_json")), rs.getInt("parser_version"),
                        rs.getString("task_id"),
                        rs.getTimestamp("created_at").toLocalDateTime(),
                        rs.getTimestamp("confirmed_at") == null ? null : rs.getTimestamp("confirmed_at").toLocalDateTime(),
                        recordIds(importId)))
                .optional().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "import not found"));
        return ApiResponse.ok(detail);
    }

    /** 最近导入批次按时间倒序返回摘要，供交易日志恢复和追溯识别结果。 */
    @GetMapping
    public ApiResponse<List<ImportSummary>> history(@AuthenticationPrincipal UserPrincipal user) {
        List<StoredImportSummary> rows = jdbc.sql("""
                        select id,status,confidence,trades_json,warnings_json,task_id,created_at,confirmed_at
                        from trade_imports where user_id=:userId order by created_at desc,id desc limit 20
                        """).param("userId", user.id()).query(StoredImportSummary.class).list();
        return ApiResponse.ok(rows.stream().map(row -> {
            List<Long> linkedRecords = recordIds(row.id());
            int tradeCount = linkedRecords.isEmpty() ? parseJson(row.tradesJson()).size() : linkedRecords.size();
            return new ImportSummary(row.id(), row.status(), row.confidence(), tradeCount,
                    parseJson(row.warningsJson()).size(), row.taskId(), row.createdAt(), row.confirmedAt());
        }).toList());
    }

    /** 已入账旧导入从关联成交重建完整列表；待确认草稿保留原始 OCR 字段供用户修订。 */
    private JsonNode detailTrades(long importId, long userId, String status, String storedTrades) {
        if (!"AUTO_SAVED".equals(status) && !"CONFIRMED".equals(status)) return parseJson(storedTrades);
        var rows = jdbc.sql("""
                        select s.symbol,s.name,r.side,r.price,r.quantity,r.fee,r.traded_at
                        from trade_import_records ir
                        join trade_records r on r.id=ir.trade_record_id
                        join stocks s on s.id=r.stock_id
                        where ir.import_id=:importId and r.user_id=:userId order by ir.ordinal_index
                        """).param("importId", importId).param("userId", userId)
                .query(ImportedTrade.class).list();
        if (rows.isEmpty()) return parseJson(storedTrades);
        var result = mapper.createArrayNode();
        for (ImportedTrade row : rows) {
            var item = result.addObject();
            item.put("symbol", row.symbol()).put("name", row.name()).put("side", row.side());
            item.put("price", row.price()).put("quantity", row.quantity()).put("fee", row.fee());
            item.put("amount", row.price().multiply(row.quantity()).abs());
            item.put("tradedAt", row.tradedAt().toString());
        }
        return result;
    }

    /** 用户逐笔修订多标的草稿后整批入账；确认的合法证券身份可补入本地主数据。 */
    @PostMapping("/{importId}/confirm")
    @Transactional
    public ApiResponse<Map<String, Object>> confirm(@AuthenticationPrincipal UserPrincipal user,
                                                    @PathVariable long importId,
                                                    @Valid @RequestBody ConfirmBatchRequest request) {
        String status = jdbc.sql("select status from trade_imports where id=:id and user_id=:userId")
                .param("id", importId).param("userId", user.id()).query(String.class).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "import not found"));
        if (!"NEEDS_CONFIRMATION".equals(status))
            throw new ResponseStatusException(HttpStatus.CONFLICT, "import already processed");
        List<Long> recordIds = new ArrayList<>();
        int duplicateTradeCount = 0;
        for (int index = 0; index < request.trades().size(); index++) {
            ConfirmRequest trade = request.trades().get(index);
            long stockId;
            try {
                stockId = resolveOrCreateConfirmedStock(trade.symbol(), trade.name());
            } catch (ResponseStatusException exception) {
                if (exception.getStatusCode().value() == HttpStatus.UNPROCESSABLE_ENTITY.value())
                    throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY,
                            "invalid stock identity at row " + (index + 1), exception);
                throw exception;
            }
            JsonNode fields = mapper.valueToTree(trade);
            Optional<Long> existingRecord = findMatchingRecord(user.id(), stockId, fields);
            long recordId = existingRecord.orElseGet(() -> insertRecord(user.id(), stockId, fields, "截图 OCR 人工确认"));
            if (existingRecord.isPresent()) duplicateTradeCount++;
            linkRecord(importId, recordId, index);
            recordIds.add(recordId);
        }
        JsonNode fields = mapper.valueToTree(request.trades().get(0));
        jdbc.sql("update trade_imports set status='CONFIRMED',trade_record_id=:recordId,fields_json=:fields,confirmed_at=current_timestamp " +
                        "where id=:id and user_id=:userId")
                .param("recordId", recordIds.get(0)).param("fields", fields.toString()).param("id", importId)
                .param("userId", user.id()).update();
        return ApiResponse.ok(Map.of("ids", recordIds, "duplicateTradeCount", duplicateTradeCount));
    }

    private JsonNode recognize(List<MultipartFile> files) {
        MultiValueMap<String, Object> body = new LinkedMultiValueMap<>();
        try {
            for (MultipartFile file : files) {
                byte[] bytes = file.getBytes();
                var resource = new ByteArrayResource(bytes) {
                    @Override public String getFilename() { return "trade-screenshot" + extension(file.getContentType()); }
                };
                HttpHeaders headers = new HttpHeaders();
                headers.setContentType(MediaType.parseMediaType(Objects.requireNonNull(file.getContentType())));
                body.add("files", new HttpEntity<>(resource, headers));
            }
            return quant.post().uri("/internal/v1/ocr/trade-screenshots")
                    .contentType(MediaType.MULTIPART_FORM_DATA).body(body).retrieve().body(JsonNode.class);
        } catch (Exception exc) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "OCR unavailable", exc);
        }
    }

    private long insertImport(long userId, String status, JsonNode recognized, List<MultipartFile> files, String batchHash) {
        var keyHolder = new GeneratedKeyHolder();
        jdbc.sql("insert into trade_imports(user_id,status,confidence,fields_json,trades_json,warnings_json,file_hashes_json,batch_hash,parser_version,task_id) " +
                        "values (:userId,:status,:confidence,:fields,:trades,:warnings,:hashes,:batchHash,:parserVersion,:taskId)")
                .param("userId", userId).param("status", status)
                .param("confidence", recognized.path("confidence").decimalValue())
                .param("fields", recognized.path("fields").toString())
                .param("trades", mapper.valueToTree(recognizedTrades(recognized)).toString())
                .param("warnings", recognized.path("warnings").toString())
                .param("hashes", mapper.valueToTree(files.stream().map(this::hash).toList()).toString())
                .param("batchHash", batchHash)
                .param("parserVersion", OCR_PARSER_VERSION)
                .param("taskId", RequestTraceFilter.currentTaskId())
                .update(keyHolder, "id");
        return Objects.requireNonNull(keyHolder.getKey()).longValue();
    }

    /** 相同截图重复提交时返回原导入结果，避免重复 OCR 和重复记账。 */
    private Optional<ExistingImport> findExistingImport(long userId, String batchHash) {
        return jdbc.sql("select id,status,confidence,fields_json,trades_json,warnings_json,trade_record_id,parser_version from trade_imports " +
                        "where user_id=:userId and batch_hash=:batchHash")
                .param("userId", userId).param("batchHash", batchHash)
                .query((rs, rowNum) -> new ExistingImport(
                        rs.getLong("id"), rs.getString("status"), rs.getInt("parser_version"), rs.getBigDecimal("confidence"),
                        parseJson(rs.getString("fields_json")), parseJson(rs.getString("trades_json")), mapper.createObjectNode(),
                        parseJson(rs.getString("warnings_json")), (Long) rs.getObject("trade_record_id")))
                .optional();
    }

    /** 旧解析版本重新上传时更新原导入记录，避免保留错误方向或重复生成成交。 */
    private void updateImport(long importId, String status, JsonNode recognized) {
        jdbc.sql("update trade_imports set status=:status,confidence=:confidence,fields_json=:fields,trades_json=:trades," +
                        "warnings_json=:warnings,parser_version=:parserVersion,task_id=:taskId where id=:id")
                .param("status", status).param("confidence", recognized.path("confidence").decimalValue())
                .param("fields", recognized.path("fields").toString())
                .param("trades", mapper.valueToTree(recognizedTrades(recognized)).toString())
                .param("warnings", recognized.path("warnings").toString())
                .param("parserVersion", OCR_PARSER_VERSION).param("taskId", RequestTraceFilter.currentTaskId())
                .param("id", importId).update();
    }

    /** 数据库中的结构化 JSON 由本服务写入；若历史数据损坏则返回空对象而不暴露原文。 */
    private JsonNode parseJson(String value) {
        try {
            return mapper.readTree(value);
        } catch (Exception ignored) {
            return mapper.createObjectNode();
        }
    }

    private long insertRecord(long userId, long stockId, JsonNode fields, String note) {
        var keyHolder = new GeneratedKeyHolder();
        jdbc.sql("insert into trade_records(user_id,stock_id,side,price,quantity,fee,traded_at,note) " +
                        "values (:userId,:stockId,:side,:price,:quantity,:fee,:tradedAt,:note)")
                .param("userId", userId).param("stockId", stockId).param("side", fields.path("side").asText())
                .param("price", new BigDecimal(fields.path("price").asText()))
                .param("quantity", new BigDecimal(fields.path("quantity").asText()))
                .param("fee", new BigDecimal(fields.path("fee").asText("0")))
                .param("tradedAt", LocalDateTime.parse(fields.path("tradedAt").asText())).param("note", note)
                .update(keyHolder, "id");
        return Objects.requireNonNull(keyHolder.getKey()).longValue();
    }

    /** 同一成交可能同时出现在详情截图和历史汇总截图中，按稳定成交字段复用已有记录。 */
    private Optional<Long> findMatchingRecord(long userId, long stockId, JsonNode fields) {
        return jdbc.sql("select id from trade_records where user_id=:userId and stock_id=:stockId and side=:side " +
                        "and price=:price and quantity=:quantity and traded_at=:tradedAt order by id limit 1")
                .param("userId", userId).param("stockId", stockId).param("side", fields.path("side").asText())
                .param("price", new BigDecimal(fields.path("price").asText()))
                .param("quantity", new BigDecimal(fields.path("quantity").asText()))
                .param("tradedAt", LocalDateTime.parse(fields.path("tradedAt").asText()))
                .query(Long.class).optional();
    }

    /** 用新版 OCR 结果原地纠正此前自动保存的成交记录。 */
    private void updateRecord(long recordId, long userId, long stockId, JsonNode fields) {
        jdbc.sql("update trade_records set stock_id=:stockId,side=:side,price=:price,quantity=:quantity," +
                        "fee=:fee,traded_at=:tradedAt where id=:id and user_id=:userId")
                .param("stockId", stockId).param("side", fields.path("side").asText())
                .param("price", new BigDecimal(fields.path("price").asText()))
                .param("quantity", new BigDecimal(fields.path("quantity").asText()))
                .param("fee", new BigDecimal(fields.path("fee").asText("0")))
                .param("tradedAt", LocalDateTime.parse(fields.path("tradedAt").asText()))
                .param("id", recordId).param("userId", userId).update();
    }

    private void linkRecord(long importId, long recordId, int ordinal) {
        jdbc.sql("insert into trade_import_records(import_id,trade_record_id,ordinal_index) values (:importId,:recordId,:ordinal)")
                .param("importId", importId).param("recordId", recordId).param("ordinal", ordinal).update();
        if (ordinal != 0) return;
        jdbc.sql("update trade_imports set trade_record_id=:recordId,confirmed_at=current_timestamp where id=:id")
                .param("recordId", recordId).param("id", importId).update();
    }

    /** 返回某次截图导入关联的全部成交，顺序与截图从上到下保持一致。 */
    private List<Long> recordIds(long importId) {
        return new ArrayList<>(jdbc.sql("select trade_record_id from trade_import_records where import_id=:id order by ordinal_index")
                .param("id", importId).query(Long.class).list());
    }

    private Optional<Long> resolveStock(JsonNode fields) {
        return resolveStock(fields.path("symbol").asText(null), fields.path("name").asText(null));
    }

    /** 返回 OCR 原始树中的成交节点，确保主数据标准化同步反映到接口响应和导入存档。 */
    static List<JsonNode> recognizedTrades(JsonNode recognized) {
        JsonNode rows = recognized.path("trades");
        if (!rows.isArray()) return List.of(recognized.path("fields"));
        List<JsonNode> trades = new ArrayList<>();
        rows.forEach(trades::add);
        return trades;
    }

    private Optional<Long> resolveStock(String symbol, String name) {
        if (symbol != null) {
            Optional<Long> matched = jdbc.sql("select id from stocks where symbol=:symbol and status='ACTIVE'")
                    .param("symbol", symbol).query(Long.class).optional();
            if (matched.isPresent()) return matched;
        }
        if (name != null)
            return jdbc.sql("select id from stocks where name=:name and status='ACTIVE'").param("name", name).query(Long.class).optional();
        return Optional.empty();
    }

    /** 用户确认后的六位 A 股代码可作为临时主数据；后续全量同步会用权威名称覆盖。 */
    private long resolveOrCreateConfirmedStock(String symbol, String name) {
        Optional<Long> existing = resolveStock(symbol, name);
        if (existing.isPresent()) return existing.get();
        if (symbol == null || !symbol.matches("[0345689]\\d{5}") || name == null || name.isBlank())
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "invalid stock identity");
        String exchange = symbol.matches("[489].*") ? "BJ" : symbol.matches("[56].*") ? "SH" : "SZ";
        jdbc.sql("insert into stocks(market,symbol,name,exchange,status,data_source,source_updated_at) " +
                        "values ('CN',:symbol,:name,:exchange,'ACTIVE','OCR_CONFIRMED',current_timestamp) " +
                        "on duplicate key update name=values(name),status='ACTIVE',data_source='OCR_CONFIRMED'," +
                        "source_updated_at=current_timestamp")
                .param("symbol", symbol).param("name", name.trim()).param("exchange", exchange).update();
        return resolveStock(symbol, name).orElseThrow();
    }

    /** OCR 可只识别出名称；匹配股票主数据后统一回填标准证券代码和名称。 */
    private void normalizeStock(JsonNode fields, long stockId) {
        StockIdentity stock = jdbc.sql("select symbol,name from stocks where id=:id")
                .param("id", stockId).query(StockIdentity.class).single();
        if (fields instanceof com.fasterxml.jackson.databind.node.ObjectNode object) {
            object.put("symbol", stock.symbol());
            object.put("name", stock.name());
        }
    }

    private void validateFiles(List<MultipartFile> files) {
        if (files == null || files.isEmpty() || files.size() > 4)
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "upload 1 to 4 files");
        for (MultipartFile file : files) {
            ImageUploadValidator.validate(file);
        }
    }

    private String hash(MultipartFile file) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(file.getBytes()));
        } catch (Exception exc) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "cannot read image", exc);
        }
    }

    /** 同一用户上传相同图片集合时生成相同指纹，文件顺序不影响结果。 */
    private String batchHash(List<MultipartFile> files) {
        try {
            String canonical = files.stream().map(this::hash).sorted().reduce("", String::concat);
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(canonical.getBytes(java.nio.charset.StandardCharsets.UTF_8)));
        } catch (Exception exc) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "cannot fingerprint images", exc);
        }
    }

    private static String extension(String contentType) { return "image/png".equals(contentType) ? ".png" : ".jpg"; }

    public record ImportResult(long importId, String status, BigDecimal confidence, JsonNode fields, JsonNode trades,
                               JsonNode fieldConfidence, JsonNode warnings, Long tradeRecordId,
                               List<Long> tradeRecordIds) {}
    public record ImportDetail(long importId, String status, BigDecimal confidence, JsonNode fields, JsonNode trades,
                               JsonNode warnings, int parserVersion, String taskId, LocalDateTime createdAt,
                               LocalDateTime confirmedAt, List<Long> tradeRecordIds) {}
    public record ImportSummary(long importId, String status, BigDecimal confidence, int tradeCount,
                                int warningCount, String taskId, LocalDateTime createdAt, LocalDateTime confirmedAt) {}
    private record StoredImportSummary(long id, String status, BigDecimal confidence, String tradesJson,
                                       String warningsJson, String taskId, LocalDateTime createdAt, LocalDateTime confirmedAt) {}
    private record ExistingImport(long id, String status, int parserVersion, BigDecimal confidence, JsonNode fields,
                                  JsonNode trades, JsonNode fieldConfidence, JsonNode warnings, Long tradeRecordId) {
        boolean completed() { return "AUTO_SAVED".equals(status) || "CONFIRMED".equals(status); }

        ImportResult asDuplicate(List<Long> recordIds) {
            return new ImportResult(id, "DUPLICATE", confidence, fields, trades, fieldConfidence, warnings,
                    tradeRecordId, recordIds);
        }
    }
    private record StockIdentity(String symbol, String name) {}
    private record ImportedTrade(String symbol, String name, String side, BigDecimal price, BigDecimal quantity,
                                 BigDecimal fee, LocalDateTime tradedAt) {}
    public record ConfirmBatchRequest(@NotEmpty @Size(max=20) List<@Valid ConfirmRequest> trades) {}
    public record ConfirmRequest(String symbol, String name, @Pattern(regexp="BUY|SELL") String side,
                                 @NotNull @Positive BigDecimal price, @NotNull @Positive BigDecimal quantity,
                                 @NotNull @PositiveOrZero BigDecimal fee, @NotNull LocalDateTime tradedAt) {}
}
