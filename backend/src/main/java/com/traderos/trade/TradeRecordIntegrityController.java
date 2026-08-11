package com.traderos.trade;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.*;

/** 检测并人工合并完全一致的历史成交；近似成交不会进入可合并列表。 */
@RestController
@RequestMapping("/api/v1/trade-records/integrity")
public class TradeRecordIntegrityController {
    private final JdbcClient jdbc;
    private final ObjectMapper mapper;

    public TradeRecordIntegrityController(JdbcClient jdbc, ObjectMapper mapper) {
        this.jdbc = jdbc;
        this.mapper = mapper;
    }

    /** 返回当前用户字段完全一致的重复组，组内最小 ID 作为建议保留记录。 */
    @GetMapping("/duplicates")
    public ApiResponse<List<DuplicateGroup>> duplicates(@AuthenticationPrincipal UserPrincipal user) {
        Map<ExactKey, List<StoredRecord>> groups = new LinkedHashMap<>();
        for (StoredRecord row : records(user.id(), null)) {
            groups.computeIfAbsent(ExactKey.of(row), ignored -> new ArrayList<>()).add(row);
        }
        List<DuplicateGroup> result = groups.values().stream()
                .filter(rows -> rows.size() > 1)
                .map(this::toGroup)
                .sorted(Comparator.comparing(DuplicateGroup::tradedAt).reversed())
                .toList();
        return ApiResponse.ok(result);
    }

    /** 经用户明确确认后合并指定重复项，并在删除前保存记录及关联关系快照。 */
    @PostMapping("/merge")
    @Transactional
    public ApiResponse<MergeResult> merge(@AuthenticationPrincipal UserPrincipal user,
                                          @Valid @RequestBody MergeRequest request) {
        LinkedHashSet<Long> duplicateIds = new LinkedHashSet<>(request.duplicateIds());
        if (duplicateIds.contains(request.canonicalId()))
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "canonical record cannot be removed");
        List<Long> requestedIds = new ArrayList<>(duplicateIds);
        requestedIds.add(request.canonicalId());
        List<StoredRecord> rows = records(user.id(), requestedIds);
        if (rows.size() != requestedIds.size())
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "trade record not found");
        StoredRecord canonical = rows.stream().filter(row -> row.id() == request.canonicalId()).findFirst().orElseThrow();
        ExactKey expected = ExactKey.of(canonical);
        if (rows.stream().anyMatch(row -> !expected.equals(ExactKey.of(row))))
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "records are not exact duplicates");

        for (long duplicateId : duplicateIds) {
            StoredRecord duplicate = rows.stream().filter(row -> row.id() == duplicateId).findFirst().orElseThrow();
            String snapshot = snapshot(duplicate);
            jdbc.sql("insert into trade_record_repair_audits(user_id,canonical_record_id,removed_record_id,snapshot_json) " +
                            "values (:userId,:canonicalId,:removedId,:snapshot)")
                    .param("userId", user.id()).param("canonicalId", canonical.id())
                    .param("removedId", duplicateId).param("snapshot", snapshot).update();
            jdbc.sql("update trade_import_records set trade_record_id=:canonicalId where trade_record_id=:duplicateId")
                    .param("canonicalId", canonical.id()).param("duplicateId", duplicateId).update();
            jdbc.sql("update trade_imports set trade_record_id=:canonicalId where trade_record_id=:duplicateId")
                    .param("canonicalId", canonical.id()).param("duplicateId", duplicateId).update();
            jdbc.sql("update trade_attachments set trade_record_id=:canonicalId where trade_record_id=:duplicateId")
                    .param("canonicalId", canonical.id()).param("duplicateId", duplicateId).update();
            jdbc.sql("delete from trade_records where id=:duplicateId and user_id=:userId")
                    .param("duplicateId", duplicateId).param("userId", user.id()).update();
        }
        return ApiResponse.ok(new MergeResult(canonical.id(), duplicateIds.size()));
    }

    private List<StoredRecord> records(long userId, List<Long> ids) {
        String idFilter = ids == null ? "" : " and r.id in (:ids)";
        var query = jdbc.sql("select r.id,r.user_id,r.stock_id,s.symbol,s.name,r.trade_plan_id,r.side,r.price," +
                        "r.quantity,r.fee,r.traded_at,r.note,r.idempotency_key,r.request_hash,r.created_at " +
                        "from trade_records r join stocks s on s.id=r.stock_id " +
                        "where r.user_id=:userId" + idFilter + " order by r.traded_at desc,r.id")
                .param("userId", userId);
        if (ids != null) query = query.param("ids", ids);
        return query.query(StoredRecord.class).list();
    }

    private DuplicateGroup toGroup(List<StoredRecord> rows) {
        StoredRecord canonical = rows.stream().min(Comparator.comparingLong(StoredRecord::id)).orElseThrow();
        List<Long> duplicateIds = rows.stream().map(StoredRecord::id).filter(id -> id != canonical.id()).sorted().toList();
        return new DuplicateGroup(canonical.id(), duplicateIds, canonical.symbol(), canonical.name(), canonical.side(),
                canonical.price(), canonical.quantity(), canonical.fee(), canonical.tradedAt(), rows.size());
    }

    private String snapshot(StoredRecord record) {
        try {
            List<Map<String, Object>> importLinks = jdbc.sql("select import_id,ordinal_index from trade_import_records " +
                            "where trade_record_id=:id order by import_id,ordinal_index")
                    .param("id", record.id()).query().listOfRows();
            List<Long> primaryImports = jdbc.sql("select id from trade_imports where trade_record_id=:id order by id")
                    .param("id", record.id()).query(Long.class).list();
            List<Long> attachments = jdbc.sql("select id from trade_attachments where trade_record_id=:id order by id")
                    .param("id", record.id()).query(Long.class).list();
            return mapper.writeValueAsString(Map.of(
                    "record", record,
                    "tradeImportRecords", importLinks,
                    "primaryTradeImports", primaryImports,
                    "attachmentIds", attachments));
        } catch (Exception exception) {
            throw new IllegalStateException("failed to create repair audit snapshot", exception);
        }
    }

    private static String decimal(BigDecimal value) {
        return value.stripTrailingZeros().toPlainString();
    }

    public record MergeRequest(@Positive long canonicalId,
                               @NotEmpty @Size(max = 50) List<@Positive Long> duplicateIds) {}
    public record MergeResult(long canonicalId, int mergedCount) {}
    public record DuplicateGroup(long canonicalId, List<Long> duplicateIds, String symbol, String name, String side,
                                 BigDecimal price, BigDecimal quantity, BigDecimal fee,
                                 LocalDateTime tradedAt, int recordCount) {}
    private record StoredRecord(long id, long userId, long stockId, String symbol, String name, Long tradePlanId,
                                String side, BigDecimal price, BigDecimal quantity, BigDecimal fee,
                                LocalDateTime tradedAt, String note, String idempotencyKey, String requestHash,
                                LocalDateTime createdAt) {}
    private record ExactKey(long stockId, Long tradePlanId, String side, String price, String quantity,
                            String fee, LocalDateTime tradedAt, String note) {
        private static ExactKey of(StoredRecord row) {
            return new ExactKey(row.stockId(), row.tradePlanId(), row.side(), decimal(row.price()),
                    decimal(row.quantity()), decimal(row.fee()), row.tradedAt(), row.note());
        }
    }
}
