package com.traderos.review;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import com.traderos.common.RequestTraceFilter;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.support.GeneratedKeyHolder;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.DayOfWeek;
import java.time.YearMonth;
import java.time.temporal.TemporalAdjusters;
import java.util.HexFormat;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;

/** 汇总脱敏交易事实，生成并保存日、周、月三个独立周期的可追溯复盘。 */
@RestController
@RequestMapping("/api/v1/reviews")
public class DailyReviewController {
    private final RestClient quant;
    private final RestClient tdx;
    private final JdbcClient jdbc;
    private final ObjectMapper mapper;

    public DailyReviewController(@Qualifier("quantRestClient") RestClient quant,
                                 RestClient.Builder builder, JdbcClient jdbc, ObjectMapper mapper,
                                 @Value("${traderos.tdx-base-url}") String tdxBaseUrl) {
        this.quant = quant;
        this.tdx = builder.clone().baseUrl(tdxBaseUrl).build();
        this.jdbc = jdbc;
        this.mapper = mapper;
    }

    /** 同一周期重复生成时覆盖旧结果，输入事实和版本信息始终一同保存。 */
    @PostMapping("/{period}")
    @Transactional
    public ApiResponse<ReviewView> generate(@AuthenticationPrincipal UserPrincipal user,
                                             @PathVariable String period,
                                             @RequestParam LocalDate date) {
        ReviewRange range = range(period, date);
        ObjectNode facts = facts(user.id(), range);
        JsonNode result;
        try {
            result = quant.post().uri("/internal/v1/review-tasks").body(facts).retrieve().body(JsonNode.class);
        } catch (RuntimeException exception) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "review engine unavailable", exception);
        }
        if (result instanceof ObjectNode object) object.put("taskId", RequestTraceFilter.currentTaskId());
        long id = range.type() == ReviewType.DAILY
                ? saveDaily(user.id(), range.start(), facts, Objects.requireNonNull(result))
                : savePeriod(user.id(), range, facts, Objects.requireNonNull(result));
        return ApiResponse.ok(new ReviewView(id, range.type().name(), range.start(), range.end(), facts, result, LocalDateTime.now()));
    }

    /** 查询指定周期的本人复盘；不生成新结果。 */
    @GetMapping("/{period}")
    public ApiResponse<ReviewView> get(@AuthenticationPrincipal UserPrincipal user,
                                       @PathVariable String period,
                                       @RequestParam LocalDate date) {
        ReviewRange range = range(period, date);
        if (range.type() != ReviewType.DAILY) return ApiResponse.ok(getPeriod(user.id(), range));
        return ApiResponse.ok(jdbc.sql("select id,review_date,input_json,result_json,updated_at from daily_reviews " +
                        "where user_id=:userId and review_date=:date")
                .param("userId", user.id()).param("date", range.start())
                .query((rs, rowNum) -> new ReviewView(rs.getLong("id"), "DAILY", rs.getDate("review_date").toLocalDate(),
                        rs.getDate("review_date").toLocalDate(),
                        parse(rs.getString("input_json")), parse(rs.getString("result_json")),
                        rs.getTimestamp("updated_at").toLocalDateTime()))
                .optional().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "daily review not found")));
    }

    /** 返回最近复盘摘要，便于页面历史查询。 */
    @GetMapping("/{period}/history")
    public ApiResponse<List<ReviewSummary>> history(@AuthenticationPrincipal UserPrincipal user,
                                                     @PathVariable String period,
                                                     @RequestParam(defaultValue = "20") int limit) {
        ReviewType type = reviewType(period);
        if (type != ReviewType.DAILY)
            return ApiResponse.ok(jdbc.sql("select id,review_type,period_start,period_end,model,prompt_version,updated_at " +
                            "from period_reviews where user_id=:userId and review_type=:type order by period_start desc limit :limit")
                    .param("userId", user.id()).param("type", type.name())
                    .param("limit", Math.max(1, Math.min(limit, 100)))
                    .query((rs, rowNum) -> new ReviewSummary(rs.getLong("id"), rs.getString("review_type"),
                            rs.getDate("period_start").toLocalDate(), rs.getDate("period_end").toLocalDate(),
                            rs.getString("model"), rs.getString("prompt_version"),
                            rs.getTimestamp("updated_at").toLocalDateTime())).list());
        return ApiResponse.ok(jdbc.sql("select id,review_date,model,prompt_version,updated_at from daily_reviews " +
                        "where user_id=:userId order by review_date desc limit :limit")
                .param("userId", user.id()).param("limit", Math.max(1, Math.min(limit, 100)))
                .query((rs, rowNum) -> new ReviewSummary(rs.getLong("id"), "DAILY",
                        rs.getDate("review_date").toLocalDate(), rs.getDate("review_date").toLocalDate(),
                        rs.getString("model"), rs.getString("prompt_version"),
                        rs.getTimestamp("updated_at").toLocalDateTime())).list());
    }

    private ObjectNode facts(long userId, ReviewRange range) {
        LocalDateTime start = range.start().atStartOfDay();
        LocalDateTime end = range.end().plusDays(1).atStartOfDay();
        TradeFacts trades = jdbc.sql("select count(*) trade_count," +
                        "coalesce(sum(case when side='BUY' then price*quantity else 0 end),0) buy_amount," +
                        "coalesce(sum(case when side='SELL' then price*quantity else 0 end),0) sell_amount," +
                        "coalesce(sum(fee),0) total_fee from trade_records " +
                        "where user_id=:userId and traded_at>=:start and traded_at<:end")
                .param("userId", userId).param("start", start).param("end", end).query(TradeFacts.class).single();
        int planned = jdbc.sql("select count(*) from trade_plans where user_id=:userId and created_at>=:start and created_at<:end")
                .param("userId", userId).param("start", start).param("end", end).query(Integer.class).single();
        HoldingFacts holdings = latestHoldings(userId, end);
        ObjectNode result = mapper.createObjectNode().put("reviewDate", range.start().toString())
                .put("reviewEndDate", range.end().toString()).put("reviewType", range.type().name())
                .put("tradeCount", trades.tradeCount()).put("buyAmount", trades.buyAmount())
                .put("sellAmount", trades.sellAmount()).put("totalFee", trades.totalFee())
                .put("plannedTradeCount", planned).put("holdingCount", holdings.holdingCount())
                .put("holdingMarketValue", holdings.holdingMarketValue())
                .put("holdingProfitLoss", holdings.holdingProfitLoss());
        ArrayNode currentTrades = tradeDetails(userId, start, end);
        result.set("trades", currentTrades);
        result.set("priorTrades", priorTradeDetails(userId, start, end));
        result.set("marketBars", tdxMinuteBars(currentTrades));
        return result;
    }

    /** 按证券和成交日期去重拉取 TDX 分时；日期不一致或上游失败时不提供行情，防止错日评分。 */
    private ObjectNode tdxMinuteBars(ArrayNode trades) {
        ObjectNode barsBySymbol = mapper.createObjectNode();
        Set<String> requested = new HashSet<>();
        for (JsonNode trade : trades) {
            String symbol = trade.path("symbol").asText();
            LocalDate date = LocalDateTime.parse(trade.path("tradedAt").asText()).toLocalDate();
            String compactDate = date.toString().replace("-", "");
            if (!requested.add(symbol + ":" + compactDate)) continue;
            try {
                JsonNode response = tdx.get().uri(uri -> uri.path("/api/minute")
                                .queryParam("code", symbol).queryParam("date", compactDate).build())
                        .retrieve().body(JsonNode.class);
                JsonNode data = response == null ? mapper.createObjectNode() : response.path("data");
                String actualDate = data.path("date").asText().replace("-", "");
                JsonNode points = data.path("List");
                if (response == null || response.path("code").asInt(-1) != 0
                        || !compactDate.equals(actualDate) || !points.isArray()) continue;
                ArrayNode target = barsBySymbol.withArray(symbol);
                for (JsonNode point : points) {
                    String time = point.path("Time").asText();
                    if (!time.matches("\\d{2}:\\d{2}(:\\d{2})?")) continue;
                    BigDecimal price = point.path("Price").decimalValue().divide(new BigDecimal("1000"));
                    String timestamp = date + "T" + (time.length() == 5 ? time + ":00" : time);
                    target.add(mapper.createObjectNode().put("timestamp", timestamp)
                            .put("high", price).put("low", price).put("close", price));
                }
            } catch (RuntimeException ignored) {
                // TDX 是可选增强数据源；失败时由复盘引擎明确标记行情不足。
            }
        }
        return barsBySymbol;
    }

    /** 仅传递复盘计算必需的结构化成交字段，不包含用户身份、备注和截图信息。 */
    private ArrayNode tradeDetails(long userId, LocalDateTime start, LocalDateTime end) {
        ArrayNode rows = mapper.createArrayNode();
        jdbc.sql("select s.symbol,s.name,r.side,r.price,r.quantity,r.fee,r.traded_at,r.trade_plan_id,p.planned_position_pct " +
                        "from trade_records r join stocks s on s.id=r.stock_id " +
                        "left join trade_plans p on p.id=r.trade_plan_id " +
                        "where r.user_id=:userId and r.traded_at>=:start and r.traded_at<:end order by r.traded_at,r.id")
                .param("userId", userId).param("start", start).param("end", end)
                .query((rs, rowNum) -> {
                    ObjectNode row = mapper.createObjectNode()
                            .put("symbol", rs.getString("symbol")).put("name", rs.getString("name"))
                            .put("side", rs.getString("side")).put("price", rs.getBigDecimal("price"))
                            .put("quantity", rs.getBigDecimal("quantity")).put("fee", rs.getBigDecimal("fee"))
                            // MySQL DATETIME 表示无时区的中国本地成交时间；按文本读取，避免容器 UTC 时区平移 8 小时。
                            .put("tradedAt", rs.getString("traded_at").replace(' ', 'T'));
                    Long planId = rs.getObject("trade_plan_id", Long.class);
                    if (planId == null) row.putNull("tradePlanId"); else row.put("tradePlanId", planId);
                    BigDecimal plannedPct = rs.getBigDecimal("planned_position_pct");
                    if (plannedPct == null) row.putNull("plannedPositionPct"); else row.put("plannedPositionPct", plannedPct);
                    addPositionImpact(userId, row, LocalDateTime.parse(rs.getString("traded_at").replace(' ', 'T')));
                    rows.add(row);
                    return null;
                }).list();
        return rows;
    }

    /** 使用成交前最近快照；没有前置快照时，仅使用同一交易日的后置快照并标记估算。 */
    private void addPositionImpact(long userId, ObjectNode trade, LocalDateTime tradedAt) {
        AccountSnapshot snapshot = jdbc.sql("select h.total_assets,h.total_assets_estimated,h.captured_at,i.position_pct " +
                        "from holding_snapshots h left join holding_snapshot_items i on i.snapshot_id=h.id and i.symbol=:symbol " +
                        "where h.user_id=:userId and h.total_assets>0 " +
                        "and (h.captured_at<=:tradedAt or date(h.captured_at)=date(:tradedAt)) " +
                        "order by case when h.captured_at<=:tradedAt then 0 else 1 end," +
                        "case when h.captured_at<=:tradedAt then h.captured_at end desc," +
                        "case when h.captured_at>:tradedAt then h.captured_at end asc limit 1")
                .param("symbol", trade.path("symbol").asText()).param("userId", userId).param("tradedAt", tradedAt)
                .query(AccountSnapshot.class).optional().orElse(null);
        BigDecimal amount = trade.path("price").decimalValue().multiply(trade.path("quantity").decimalValue());
        trade.put("amount", amount);
        if (snapshot == null) {
            trade.putNull("accountTotalAssets").putNull("accountPositionPct").putNull("snapshotPositionPct")
                    .put("positionDataQuality", "UNAVAILABLE");
            return;
        }
        BigDecimal impact = amount.multiply(new BigDecimal("100"))
                .divide(snapshot.totalAssets(), 4, java.math.RoundingMode.HALF_UP);
        boolean estimated = snapshot.totalAssetsEstimated() || snapshot.capturedAt().isAfter(tradedAt);
        trade.put("accountTotalAssets", snapshot.totalAssets()).put("accountPositionPct", impact)
                .put("positionDataQuality", estimated ? "ESTIMATED" : "EXACT");
        if (snapshot.positionPct() == null) trade.putNull("snapshotPositionPct");
        else trade.put("snapshotPositionPct", snapshot.positionPct());
    }

    /** 为当日卖出补充同标的历史成交，用于还原跨日持仓成本；不包含与当日卖出无关的标的。 */
    private ArrayNode priorTradeDetails(long userId, LocalDateTime start, LocalDateTime end) {
        ArrayNode rows = mapper.createArrayNode();
        jdbc.sql("select s.symbol,s.name,r.side,r.price,r.quantity,r.fee,r.traded_at,r.trade_plan_id " +
                        "from trade_records r join stocks s on s.id=r.stock_id " +
                        "where r.user_id=:userId and r.traded_at<:start and r.stock_id in (" +
                        "select distinct c.stock_id from trade_records c where c.user_id=:userId " +
                        "and c.side='SELL' and c.traded_at>=:start and c.traded_at<:end) order by r.traded_at,r.id")
                .param("userId", userId).param("start", start).param("end", end)
                .query((rs, rowNum) -> {
                    ObjectNode row = mapper.createObjectNode()
                            .put("symbol", rs.getString("symbol")).put("name", rs.getString("name"))
                            .put("side", rs.getString("side")).put("price", rs.getBigDecimal("price"))
                            .put("quantity", rs.getBigDecimal("quantity")).put("fee", rs.getBigDecimal("fee"))
                            .put("tradedAt", rs.getString("traded_at").replace(' ', 'T'));
                    Long planId = rs.getObject("trade_plan_id", Long.class);
                    if (planId == null) row.putNull("tradePlanId"); else row.put("tradePlanId", planId);
                    rows.add(row);
                    return null;
                }).list();
        return rows;
    }

    private HoldingFacts latestHoldings(long userId, LocalDateTime before) {
        Long snapshotId = jdbc.sql("select id from holding_snapshots where user_id=:userId and captured_at<:before " +
                        "order by captured_at desc limit 1")
                .param("userId", userId).param("before", before).query(Long.class).optional().orElse(null);
        if (snapshotId == null) return new HoldingFacts(0, BigDecimal.ZERO, BigDecimal.ZERO);
        return jdbc.sql("select count(*) holding_count,coalesce(sum(market_value),0) holding_market_value," +
                        "coalesce(sum(profit_loss),0) holding_profit_loss from holding_snapshot_items where snapshot_id=:id")
                .param("id", snapshotId).query(HoldingFacts.class).single();
    }

    private long saveDaily(long userId, LocalDate date, JsonNode facts, JsonNode result) {
        String inputHash = sha256(facts.toString());
        Long existing = jdbc.sql("select id from daily_reviews where user_id=:userId and review_date=:date")
                .param("userId", userId).param("date", date).query(Long.class).optional().orElse(null);
        if (existing != null) {
            jdbc.sql("update daily_reviews set model=:model,prompt_version=:prompt,input_hash=:hash,input_json=:input," +
                            "result_json=:result where id=:id and user_id=:userId")
                    .param("model", result.path("model").asText()).param("prompt", result.path("promptVersion").asText())
                    .param("hash", inputHash).param("input", facts.toString()).param("result", result.toString())
                    .param("id", existing).param("userId", userId).update();
            return existing;
        }
        var keyHolder = new GeneratedKeyHolder();
        jdbc.sql("insert into daily_reviews(user_id,review_date,model,prompt_version,input_hash,input_json,result_json) " +
                        "values (:userId,:date,:model,:prompt,:hash,:input,:result)")
                .param("userId", userId).param("date", date).param("model", result.path("model").asText())
                .param("prompt", result.path("promptVersion").asText()).param("hash", inputHash)
                .param("input", facts.toString()).param("result", result.toString()).update(keyHolder, "id");
        return Objects.requireNonNull(keyHolder.getKey()).longValue();
    }

    private long savePeriod(long userId, ReviewRange range, JsonNode facts, JsonNode result) {
        String inputHash = sha256(facts.toString());
        Long existing = jdbc.sql("select id from period_reviews where user_id=:userId and review_type=:type and period_start=:start")
                .param("userId", userId).param("type", range.type().name()).param("start", range.start())
                .query(Long.class).optional().orElse(null);
        if (existing != null) {
            jdbc.sql("update period_reviews set period_end=:end,model=:model,prompt_version=:prompt,input_hash=:hash," +
                            "input_json=:input,result_json=:result where id=:id and user_id=:userId")
                    .param("end", range.end()).param("model", result.path("model").asText())
                    .param("prompt", result.path("promptVersion").asText()).param("hash", inputHash)
                    .param("input", facts.toString()).param("result", result.toString())
                    .param("id", existing).param("userId", userId).update();
            return existing;
        }
        var keyHolder = new GeneratedKeyHolder();
        jdbc.sql("insert into period_reviews(user_id,review_type,period_start,period_end,model,prompt_version,input_hash,input_json,result_json) " +
                        "values (:userId,:type,:start,:end,:model,:prompt,:hash,:input,:result)")
                .param("userId", userId).param("type", range.type().name()).param("start", range.start())
                .param("end", range.end()).param("model", result.path("model").asText())
                .param("prompt", result.path("promptVersion").asText()).param("hash", inputHash)
                .param("input", facts.toString()).param("result", result.toString()).update(keyHolder, "id");
        return Objects.requireNonNull(keyHolder.getKey()).longValue();
    }

    private ReviewView getPeriod(long userId, ReviewRange range) {
        return jdbc.sql("select id,review_type,period_start,period_end,input_json,result_json,updated_at from period_reviews " +
                        "where user_id=:userId and review_type=:type and period_start=:start")
                .param("userId", userId).param("type", range.type().name()).param("start", range.start())
                .query((rs, rowNum) -> new ReviewView(rs.getLong("id"), rs.getString("review_type"),
                        rs.getDate("period_start").toLocalDate(), rs.getDate("period_end").toLocalDate(),
                        parse(rs.getString("input_json")), parse(rs.getString("result_json")),
                        rs.getTimestamp("updated_at").toLocalDateTime()))
                .optional().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "period review not found"));
    }

    private ReviewRange range(String value, LocalDate anchor) {
        ReviewType type = reviewType(value);
        if (type == ReviewType.DAILY) return new ReviewRange(type, anchor, anchor);
        if (type == ReviewType.WEEKLY) {
            LocalDate start = anchor.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY));
            return new ReviewRange(type, start, start.plusDays(6));
        }
        YearMonth month = YearMonth.from(anchor);
        return new ReviewRange(type, month.atDay(1), month.atEndOfMonth());
    }

    private ReviewType reviewType(String value) {
        try { return ReviewType.valueOf(value.toUpperCase()); }
        catch (IllegalArgumentException exception) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "review period must be daily, weekly or monthly");
        }
    }

    private JsonNode parse(String value) {
        try { return mapper.readTree(value); }
        catch (Exception exception) { throw new ResponseStatusException(HttpStatus.INTERNAL_SERVER_ERROR, "invalid review data"); }
    }

    private static String sha256(String value) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8))); }
        catch (Exception exception) { throw new IllegalStateException("SHA-256 unavailable", exception); }
    }

    private record TradeFacts(long tradeCount, BigDecimal buyAmount, BigDecimal sellAmount, BigDecimal totalFee) {}
    private record HoldingFacts(long holdingCount, BigDecimal holdingMarketValue, BigDecimal holdingProfitLoss) {}
    private record AccountSnapshot(BigDecimal totalAssets, boolean totalAssetsEstimated,
                                   LocalDateTime capturedAt, BigDecimal positionPct) {}
    private enum ReviewType { DAILY, WEEKLY, MONTHLY }
    private record ReviewRange(ReviewType type, LocalDate start, LocalDate end) {}
    public record ReviewView(long id, String reviewType, LocalDate reviewDate, LocalDate reviewEndDate,
                             JsonNode inputFacts, JsonNode result, LocalDateTime updatedAt) {}
    public record ReviewSummary(long id, String reviewType, LocalDate reviewDate, LocalDate reviewEndDate,
                                String model, String promptVersion, LocalDateTime updatedAt) {}
}
