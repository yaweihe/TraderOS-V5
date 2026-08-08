package com.traderos.stock;

import com.fasterxml.jackson.databind.JsonNode;
import com.traderos.common.ApiResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.regex.Pattern;

/** 从可配置的通达信适配器同步全量 A 股代码表，并保留每次同步审计结果。 */
@RestController
@RequestMapping("/api/v1/stocks/sync")
public class StockMasterSyncController {
    private static final Pattern SYMBOL = Pattern.compile("\\d{6}");
    private static final Set<String> EXCHANGES = Set.of("sh", "sz", "bj");
    private final RestClient tdx;
    private final JdbcClient jdbc;
    private final JdbcTemplate jdbcTemplate;
    private final TransactionTemplate transactions;

    public StockMasterSyncController(RestClient.Builder builder, JdbcClient jdbc, JdbcTemplate jdbcTemplate,
                                     TransactionTemplate transactions,
                                     @Value("${traderos.tdx-base-url}") String baseUrl) {
        this.tdx = builder.baseUrl(baseUrl).build();
        this.jdbc = jdbc;
        this.jdbcTemplate = jdbcTemplate;
        this.transactions = transactions;
    }

    /** 拉取完整代码表后再开启数据库事务；上游失败或数据量异常时绝不清空旧主数据。 */
    @PostMapping
    public ApiResponse<SyncResult> synchronize() {
        LocalDateTime startedAt = LocalDateTime.now();
        try {
            JsonNode response = tdx.get().uri("/api/codes?exchange=all").retrieve().body(JsonNode.class);
            if (response == null || response.path("code").asInt(-1) != 0)
                throw new IllegalStateException("TDX response is not successful");
            List<StockRow> rows = validate(response.path("data").path("codes"));
            if (rows.size() < 1000)
                throw new IllegalStateException("TDX stock list is unexpectedly small");
            SyncResult result = transactions.execute(status -> persist(rows, startedAt));
            return ApiResponse.ok(result);
        } catch (Exception exception) {
            String message = safeMessage(exception);
            recordRun("FAILED", 0, 0, message, startedAt, LocalDateTime.now());
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "stock master sync unavailable");
        }
    }

    /** 查询最近一次同步状态，不触发外部网络请求。 */
    @GetMapping("/latest")
    public ApiResponse<SyncRun> latest() {
        return ApiResponse.ok(jdbc.sql("select id,source,status,fetched_count,upserted_count,error_message,started_at,finished_at " +
                        "from stock_sync_runs order by finished_at desc limit 1")
                .query(SyncRun.class).optional().orElse(new SyncRun(0, "TDX", "NEVER", 0, 0, null, null, null)));
    }

    private List<StockRow> validate(JsonNode codes) {
        if (!codes.isArray()) throw new IllegalStateException("TDX codes field is missing");
        List<StockRow> rows = new ArrayList<>();
        for (JsonNode item : codes) {
            String symbol = item.path("code").asText().trim();
            String name = item.path("name").asText().trim();
            String exchange = item.path("exchange").asText().trim().toLowerCase();
            if (SYMBOL.matcher(symbol).matches() && !name.isBlank() && name.length() <= 128 && EXCHANGES.contains(exchange))
                rows.add(new StockRow(symbol, name, exchange.toUpperCase()));
        }
        return rows;
    }

    private SyncResult persist(List<StockRow> rows, LocalDateTime startedAt) {
        LocalDateTime now = LocalDateTime.now();
        String sql = "insert into stocks(market,symbol,name,exchange,status,data_source,source_updated_at) " +
                "values ('CN',?,?,?,'ACTIVE','TDX',?) on duplicate key update name=values(name),exchange=values(exchange)," +
                "status='ACTIVE',data_source='TDX',source_updated_at=values(source_updated_at)";
        int[][] updates = jdbcTemplate.batchUpdate(sql, rows, 500, (statement, row) -> {
            statement.setString(1, row.symbol());
            statement.setString(2, row.name());
            statement.setString(3, row.exchange());
            statement.setObject(4, now);
        });
        int upserted = 0;
        for (int[] batch : updates) upserted += batch.length;
        recordRun("SUCCESS", rows.size(), upserted, null, startedAt, now);
        return new SyncResult("SUCCESS", rows.size(), upserted, now);
    }

    private void recordRun(String status, int fetched, int upserted, String error, LocalDateTime started, LocalDateTime finished) {
        jdbc.sql("insert into stock_sync_runs(source,status,fetched_count,upserted_count,error_message,started_at,finished_at) " +
                        "values ('TDX',:status,:fetched,:upserted,:error,:started,:finished)")
                .param("status", status).param("fetched", fetched).param("upserted", upserted)
                .param("error", error).param("started", started).param("finished", finished).update();
    }

    private static String safeMessage(Exception exception) {
        String message = exception.getMessage();
        if (message == null || message.isBlank()) return exception.getClass().getSimpleName();
        return message.substring(0, Math.min(message.length(), 500));
    }

    private record StockRow(String symbol, String name, String exchange) {}
    public record SyncResult(String status, int fetchedCount, int upsertedCount, LocalDateTime finishedAt) {}
    public record SyncRun(long id, String source, String status, int fetchedCount, int upsertedCount,
                          String errorMessage, LocalDateTime startedAt, LocalDateTime finishedAt) {}
}
