package com.traderos.analysis;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import com.traderos.common.RequestTraceFilter;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import java.math.BigDecimal;
import java.util.List;
import java.util.Objects;

@RestController
@RequestMapping("/api/v1/analyses")
/** 编排量化分析并把策略版本、质量和完整结果保存为用户专属快照。 */
public class AnalysisController {
    private final RestClient quant;
    private final JdbcClient jdbc;
    private final ObjectMapper mapper;

    public AnalysisController(@Qualifier("quantRestClient") RestClient quant,
                              JdbcClient jdbc, ObjectMapper mapper) {
        this.quant = quant;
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
            ObjectNode request = mapper.createObjectNode().put("symbol", symbol).set("strategy", strategy);
            JsonNode result = quant.post().uri("/internal/v1/analyses").body(request).retrieve().body(JsonNode.class);
            return ApiResponse.ok(saveResult(user.id(), stockId, strategy, request, result, null));
        } catch (ResponseStatusException exception) {
            throw exception;
        } catch (RuntimeException exc) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "analysis unavailable", exc);
        }
    }

    @GetMapping("/{id}")
    /** 返回用户自己的完整分析结果；历史记录即使没有输入快照也仍可查看。 */
    public ApiResponse<JsonNode> detail(@AuthenticationPrincipal UserPrincipal user, @PathVariable long id) {
        StoredAnalysis stored = stored(user.id(), id);
        ObjectNode result = parseObject(stored.resultJson());
        result.put("analysisId", id).put("replayAvailable", stored.inputJson() != null);
        if (stored.replayedFromId() != null) result.put("replayedFromId", stored.replayedFromId());
        return ApiResponse.ok(result);
    }

    @GetMapping("/{id}/explanation")
    public ApiResponse<JsonNode> explanation(@AuthenticationPrincipal UserPrincipal user, @PathVariable long id) {
        ObjectNode result = parseObject(stored(user.id(), id).resultJson());
        ObjectNode explanation = mapper.createObjectNode();
        explanation.set("dimensions", result.path("dimensions"));
        explanation.set("dataEvidence", result.path("dataEvidence"));
        explanation.set("explanation", result.path("explanation"));
        explanation.set("riskAdjustments", result.path("riskAdjustments"));
        explanation.set("ruleExecutionTrace", result.path("ruleExecutionTrace"));
        return ApiResponse.ok(explanation);
    }

    @PostMapping("/{id}/replay")
    /** 仅使用原始策略与标准化行情快照重放，绝不读取当前行情冒充历史输入。 */
    public ApiResponse<JsonNode> replay(@AuthenticationPrincipal UserPrincipal user, @PathVariable long id) {
        StoredAnalysis stored = stored(user.id(), id);
        if (stored.inputJson() == null) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY,
                    "legacy analysis has no replay snapshot");
        }
        ObjectNode request = parseObject(stored.inputJson());
        try {
            JsonNode result = quant.post().uri("/internal/v1/analyses").body(request)
                    .retrieve().body(JsonNode.class);
            return ApiResponse.ok(saveResult(user.id(), stored.stockId(), request.path("strategy"),
                    request, result, id));
        } catch (RuntimeException exception) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "analysis replay unavailable", exception);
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

    private JsonNode saveResult(long userId, long stockId, JsonNode strategy, ObjectNode request,
                                JsonNode rawResult, Long replayedFromId) {
        if (!(rawResult instanceof ObjectNode result)) {
            throw new IllegalStateException("invalid analysis result");
        }
        result.put("taskId", RequestTraceFilter.currentTaskId());
        JsonNode snapshot = result.remove("_inputSnapshot");
        if (snapshot == null || snapshot.isMissingNode()) {
            throw new IllegalStateException("analysis snapshot missing");
        }
        ObjectNode input = request.deepCopy();
        input.set("snapshot", snapshot);
        var keyHolder = new org.springframework.jdbc.support.GeneratedKeyHolder();
        jdbc.sql("insert into analysis_results(user_id,stock_id,strategy_key,strategy_version,decimal_score," +
                        "rating,data_quality,status,result_json,input_json,replayed_from_id) values " +
                        "(:userId,:stockId,:strategyKey,:strategyVersion,:score,:rating,:quality,:status,:result,:input,:replayedFromId)")
                .param("userId", userId).param("stockId", stockId)
                .param("strategyKey", strategy.path("key").asText())
                .param("strategyVersion", strategy.path("version").asInt())
                .param("score", result.has("score") ? result.path("score").decimalValue() : null)
                .param("rating", result.path("rating").asText(null))
                .param("quality", result.path("dataQuality").decimalValue())
                .param("status", result.path("status").asText())
                .param("result", result.toString()).param("input", input.toString())
                .param("replayedFromId", replayedFromId).update(keyHolder, "id");
        long analysisId = Objects.requireNonNull(keyHolder.getKey()).longValue();
        result.put("analysisId", analysisId).put("replayAvailable", true);
        if (replayedFromId != null) result.put("replayedFromId", replayedFromId);
        return result;
    }

    private StoredAnalysis stored(long userId, long id) {
        return jdbc.sql("select stock_id,result_json,input_json,replayed_from_id from analysis_results " +
                        "where id=:id and user_id=:userId")
                .param("id", id).param("userId", userId).query(StoredAnalysis.class).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "analysis not found"));
    }

    private ObjectNode parseObject(String json) {
        try { return (ObjectNode) mapper.readTree(json); }
        catch (Exception exception) { throw new IllegalStateException("invalid analysis json", exception); }
    }

    public record AnalysisSummary(long id, String symbol, String name, BigDecimal decimalScore,
                                  String rating, BigDecimal dataQuality, String status, java.time.LocalDateTime createdAt) {}
    record StoredAnalysis(long stockId, String resultJson, String inputJson, Long replayedFromId) {}
}
