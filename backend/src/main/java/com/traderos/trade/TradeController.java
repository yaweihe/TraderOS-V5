package com.traderos.trade;

import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import org.springframework.http.HttpStatus;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.support.GeneratedKeyHolder;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/v1")
/** 管理交易计划和手工成交记录；所有查询与关联校验都以当前用户为边界。 */
public class TradeController {
    private final JdbcClient jdbc;

    public TradeController(JdbcClient jdbc) { this.jdbc = jdbc; }

    @PostMapping("/trade-plans")
    public ApiResponse<Map<String, Long>> createPlan(@AuthenticationPrincipal UserPrincipal user,
                                                     @RequestHeader(value = "Idempotency-Key", required = false) String idempotencyKey,
                                                     @Valid @RequestBody PlanRequest request) {
        String key = validateIdempotencyKey(idempotencyKey);
        String requestHash = key == null ? null : requestHash(request);
        Long existingId = existingId("trade_plans", user.id(), key, requestHash);
        if (existingId != null) return ApiResponse.ok(Map.of("id", existingId));
        validateStock(request.stockId());
        var keyHolder = new GeneratedKeyHolder();
        try {
            jdbc.sql("insert into trade_plans(user_id,stock_id,analysis_result_id,trade_type,thesis,target_price,stop_price,planned_position_pct,status,idempotency_key,request_hash) " +
                            "values (:userId,:stockId,:analysisId,:type,:thesis,:target,:stop,:position,'ACTIVE',:key,:requestHash)")
                .param("userId", user.id()).param("stockId", request.stockId()).param("analysisId", request.analysisResultId())
                .param("type", request.tradeType()).param("thesis", request.thesis()).param("target", request.targetPrice())
                .param("stop", request.stopPrice()).param("position", request.plannedPositionPct())
                .param("key", key).param("requestHash", requestHash).update(keyHolder, "id");
        } catch (DuplicateKeyException exception) {
            return ApiResponse.ok(Map.of("id", requireExistingId("trade_plans", user.id(), key, requestHash)));
        }
        return ApiResponse.ok(Map.of("id", keyHolder.getKey().longValue()));
    }

    @GetMapping("/trade-plans")
    public ApiResponse<List<TradePlan>> plans(@AuthenticationPrincipal UserPrincipal user) {
        return ApiResponse.ok(jdbc.sql("select p.id,p.stock_id,s.symbol,s.name,p.trade_type,p.thesis,p.target_price,p.stop_price,p.planned_position_pct,p.status,p.created_at " +
                        "from trade_plans p join stocks s on s.id=p.stock_id where p.user_id=:userId order by p.created_at desc")
                .param("userId", user.id()).query(TradePlan.class).list());
    }

    @PostMapping("/trade-records")
    /** 创建成交记录；关联计划存在时必须验证计划归属于当前用户。 */
    public ApiResponse<Map<String, Long>> createRecord(@AuthenticationPrincipal UserPrincipal user,
                                                       @RequestHeader(value = "Idempotency-Key", required = false) String idempotencyKey,
                                                       @Valid @RequestBody RecordRequest request) {
        String key = validateIdempotencyKey(idempotencyKey);
        String requestHash = key == null ? null : requestHash(request);
        Long existingId = existingId("trade_records", user.id(), key, requestHash);
        if (existingId != null) return ApiResponse.ok(Map.of("id", existingId));
        validateStock(request.stockId());
        if (request.tradePlanId() != null) {
            boolean ownsPlan = jdbc.sql("select count(*) from trade_plans where id=:id and user_id=:userId")
                    .param("id", request.tradePlanId()).param("userId", user.id()).query(Integer.class).single() == 1;
            if (!ownsPlan) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "trade plan not found");
        }
        var keyHolder = new GeneratedKeyHolder();
        try {
            jdbc.sql("insert into trade_records(user_id,stock_id,trade_plan_id,side,price,quantity,fee,traded_at,note,idempotency_key,request_hash) " +
                            "values (:userId,:stockId,:planId,:side,:price,:quantity,:fee,:tradedAt,:note,:key,:requestHash)")
                .param("userId", user.id()).param("stockId", request.stockId()).param("planId", request.tradePlanId())
                .param("side", request.side()).param("price", request.price()).param("quantity", request.quantity())
                .param("fee", request.fee()).param("tradedAt", request.tradedAt()).param("note", request.note())
                .param("key", key).param("requestHash", requestHash)
                .update(keyHolder, "id");
        } catch (DuplicateKeyException exception) {
            return ApiResponse.ok(Map.of("id", requireExistingId("trade_records", user.id(), key, requestHash)));
        }
        return ApiResponse.ok(Map.of("id", keyHolder.getKey().longValue()));
    }

    @GetMapping("/trade-records")
    public ApiResponse<List<TradeRecord>> records(@AuthenticationPrincipal UserPrincipal user) {
        return ApiResponse.ok(jdbc.sql("select r.id,r.stock_id,s.symbol,s.name,r.trade_plan_id,r.side,r.price,r.quantity,r.fee,r.traded_at,r.note " +
                        "from trade_records r join stocks s on s.id=r.stock_id where r.user_id=:userId order by r.traded_at desc")
                .param("userId", user.id()).query(TradeRecord.class).list());
    }

    @GetMapping("/trade-records/stats")
    public ApiResponse<TradeStats> stats(@AuthenticationPrincipal UserPrincipal user) {
        return ApiResponse.ok(jdbc.sql("select count(*) trade_count,coalesce(sum(case when side='BUY' then price*quantity else 0 end),0) buy_amount," +
                        "coalesce(sum(case when side='SELL' then price*quantity else 0 end),0) sell_amount,coalesce(sum(fee),0) total_fee " +
                        "from trade_records where user_id=:userId")
                .param("userId", user.id()).query(TradeStats.class).single());
    }

    private void validateStock(long stockId) {
        if (jdbc.sql("select count(*) from stocks where id=:id and status='ACTIVE'").param("id", stockId).query(Integer.class).single() != 1)
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "stock not found");
    }

    /** 幂等键仅接受可安全记录和传输的短标识；业务内容本身只保存摘要。 */
    private String validateIdempotencyKey(String value) {
        if (value == null || value.isBlank()) return null;
        String key = value.trim();
        if (!key.matches("[A-Za-z0-9._:-]{8,64}"))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "invalid Idempotency-Key");
        return key;
    }

    private Long existingId(String table, long userId, String key, String requestHash) {
        if (key == null) return null;
        return jdbc.sql("select id,request_hash from " + table + " where user_id=:userId and idempotency_key=:key")
                .param("userId", userId).param("key", key).query(IdempotentWrite.class).optional()
                .map(row -> {
                    if (!requestHash.equals(row.requestHash()))
                        throw new ResponseStatusException(HttpStatus.CONFLICT, "Idempotency-Key reused with different payload");
                    return row.id();
                }).orElse(null);
    }

    private long requireExistingId(String table, long userId, String key, String requestHash) {
        Long id = existingId(table, userId, key, requestHash);
        if (id == null) throw new ResponseStatusException(HttpStatus.CONFLICT, "idempotent write conflict");
        return id;
    }

    private String requestHash(Object request) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(request.toString().getBytes(StandardCharsets.UTF_8)));
        } catch (Exception exception) {
            throw new IllegalStateException("SHA-256 unavailable", exception);
        }
    }

    public record PlanRequest(@Positive long stockId, Long analysisResultId, @NotBlank String tradeType,
                              @NotBlank @Size(max=1000) String thesis, BigDecimal targetPrice,
                              @NotNull @Positive BigDecimal stopPrice,
                              @NotNull @DecimalMin("0.01") @DecimalMax("100") BigDecimal plannedPositionPct) {}
    public record RecordRequest(@Positive long stockId, Long tradePlanId, @Pattern(regexp="BUY|SELL") String side,
                                @NotNull @Positive BigDecimal price, @NotNull @Positive BigDecimal quantity,
                                @NotNull @PositiveOrZero BigDecimal fee, @NotNull LocalDateTime tradedAt,
                                @Size(max=1000) String note) {}
    public record TradePlan(long id,long stockId,String symbol,String name,String tradeType,String thesis,BigDecimal targetPrice,
                            BigDecimal stopPrice,BigDecimal plannedPositionPct,String status,LocalDateTime createdAt) {}
    public record TradeRecord(long id,long stockId,String symbol,String name,Long tradePlanId,String side,BigDecimal price,
                              BigDecimal quantity,BigDecimal fee,LocalDateTime tradedAt,String note) {}
    public record TradeStats(long tradeCount,BigDecimal buyAmount,BigDecimal sellAmount,BigDecimal totalFee) {}
    private record IdempotentWrite(long id, String requestHash) {}
}
