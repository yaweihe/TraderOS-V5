package com.traderos.analysis;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.util.List;

@RestController
@RequestMapping("/api/v1/analyses")
/** 编排量化分析并把策略版本、质量和完整结果保存为用户专属快照。 */
public class AnalysisController {
    private final RestClient quant;
    private final JdbcClient jdbc;
    private final ObjectMapper mapper;

    public AnalysisController(RestClient.Builder builder, JdbcClient jdbc, ObjectMapper mapper,
                              @Value("${traderos.quant-base-url}") String baseUrl) {
        this.quant = builder.baseUrl(baseUrl).build();
        this.jdbc = jdbc;
        this.mapper = mapper;
    }

    @PostMapping("/{symbol}")
    /** 使用用户指定的已发布策略；未指定时保留演示策略作为兼容默认值。 */
    public ApiResponse<JsonNode> create(@AuthenticationPrincipal UserPrincipal user, @PathVariable String symbol,
                                        @RequestParam(required = false) Long strategyId) {
        long stockId = jdbc.sql("select id from stocks where symbol=:symbol and status='ACTIVE'")
                .param("symbol", symbol).query(Long.class).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "stock not found"));
        try {
            JsonNode strategy = strategyId == null
                    ? quant.get().uri("/internal/v1/strategies/sample").retrieve().body(JsonNode.class)
                    : publishedStrategy(user.id(), strategyId);
            JsonNode request = mapper.createObjectNode().put("symbol", symbol).set("strategy", strategy);
            JsonNode result = quant.post().uri("/internal/v1/analyses").body(request).retrieve().body(JsonNode.class);
            jdbc.sql("insert into analysis_results(user_id, stock_id, strategy_key, strategy_version, decimal_score, rating, data_quality, status, result_json) " +
                            "values (:userId,:stockId,:strategyKey,:strategyVersion,:score,:rating,:quality,:status,:result)")
                    .param("userId", user.id()).param("stockId", stockId)
                    .param("strategyKey", strategy.path("key").asText()).param("strategyVersion", strategy.path("version").asInt())
                    .param("score", result.has("score") ? result.path("score").decimalValue() : null)
                    .param("rating", result.path("rating").asText(null)).param("quality", result.path("dataQuality").decimalValue())
                    .param("status", result.path("status").asText()).param("result", result.toString()).update();
            return ApiResponse.ok(result);
        } catch (ResponseStatusException exception) {
            throw exception;
        } catch (RuntimeException exc) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "analysis unavailable", exc);
        }
    }

    private JsonNode publishedStrategy(long userId, long strategyId) {
        String json = jdbc.sql("select v.config_json from strategy_versions v " +
                        "join strategy_configs c on c.id=v.strategy_config_id " +
                        "where c.id=:id and c.owner_user_id=:userId and v.status='PUBLISHED' " +
                        "order by v.version_no desc limit 1")
                .param("id", strategyId).param("userId", userId).query(String.class).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "published strategy not found"));
        try { return mapper.readTree(json); }
        catch (Exception exception) { throw new IllegalStateException("invalid published strategy json", exception); }
    }

    @GetMapping
    /** 仅返回当前用户自己的历史分析摘要。 */
    public ApiResponse<List<AnalysisSummary>> list(@AuthenticationPrincipal UserPrincipal user,
                                                   @RequestParam(defaultValue = "20") int limit) {
        var rows = jdbc.sql("select a.id,s.symbol,s.name,a.decimal_score,a.rating,a.data_quality,a.status,a.created_at " +
                        "from analysis_results a join stocks s on s.id=a.stock_id where a.user_id=:userId " +
                        "order by a.created_at desc limit :limit")
                .param("userId", user.id()).param("limit", Math.min(100, Math.max(1, limit)))
                .query(AnalysisSummary.class).list();
        return ApiResponse.ok(rows);
    }

    public record AnalysisSummary(long id, String symbol, String name, BigDecimal decimalScore,
                                  String rating, BigDecimal dataQuality, String status, java.time.LocalDateTime createdAt) {}
}
