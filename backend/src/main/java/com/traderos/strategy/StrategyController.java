package com.traderos.strategy;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.traderos.auth.UserPrincipal;
import com.traderos.common.ApiResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.util.HexFormat;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;

/** 管理用户策略草稿和不可变发布版本；配置计算与 DSL 校验委托给量化引擎。 */
@RestController
@RequestMapping("/api/v1/strategies")
public class StrategyController {
    private final JdbcClient jdbc;
    private final ObjectMapper mapper;
    private final RestClient quant;

    public StrategyController(JdbcClient jdbc, ObjectMapper mapper, RestClient.Builder builder,
                              @Value("${traderos.quant-base-url}") String quantBaseUrl) {
        this.jdbc = jdbc;
        this.mapper = mapper;
        this.quant = builder.clone().baseUrl(quantBaseUrl).build();
    }

    /** 查询当前用户策略，不返回其他用户的草稿。 */
    @GetMapping
    public ApiResponse<List<StrategySummary>> list(@AuthenticationPrincipal UserPrincipal user) {
        return ApiResponse.ok(jdbc.sql("select c.id,c.strategy_key,c.name,c.status,c.updated_at," +
                        "coalesce(max(v.version_no),0) latest_version from strategy_configs c " +
                        "left join strategy_versions v on v.strategy_config_id=c.id " +
                        "where c.owner_user_id=:userId group by c.id,c.strategy_key,c.name,c.status,c.updated_at " +
                        "order by c.updated_at desc")
                .param("userId", user.id()).query(StrategySummary.class).list());
    }

    @PostMapping
    @Transactional
    public ApiResponse<StrategyDetail> create(@AuthenticationPrincipal UserPrincipal user,
                                               @RequestBody SaveStrategyRequest request) {
        requireConfig(request.config());
        String key = request.config().path("key").asText();
        if (!key.matches("[a-z0-9][a-z0-9-]{1,126}[a-z0-9]"))
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "invalid strategy key");
        var holder = new org.springframework.jdbc.support.GeneratedKeyHolder();
        try {
            jdbc.sql("insert into strategy_configs(owner_user_id,strategy_key,name,draft_json) " +
                            "values (:userId,:key,:name,:draft)")
                    .param("userId", user.id()).param("key", key).param("name", request.name().trim())
                    .param("draft", request.config().toString()).update(holder, "id");
        } catch (org.springframework.dao.DuplicateKeyException exception) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "strategy key already exists");
        }
        long id = Objects.requireNonNull(holder.getKey()).longValue();
        audit(user.id(), id, "CREATE", mapper.createObjectNode().put("strategyKey", key));
        return ApiResponse.ok(detail(user.id(), id));
    }

    @GetMapping("/{id}")
    public ApiResponse<StrategyDetail> get(@AuthenticationPrincipal UserPrincipal user, @PathVariable long id) {
        requireOwned(user.id(), id);
        return ApiResponse.ok(detail(user.id(), id));
    }

    @PutMapping("/{id}/draft")
    public ApiResponse<StrategyDetail> updateDraft(@AuthenticationPrincipal UserPrincipal user,
                                                    @PathVariable long id,
                                                    @RequestBody SaveStrategyRequest request) {
        requireOwned(user.id(), id);
        requireConfig(request.config());
        int updated = jdbc.sql("update strategy_configs set name=:name,draft_json=:draft,status='DRAFT' " +
                        "where id=:id and owner_user_id=:userId")
                .param("name", request.name().trim()).param("draft", request.config().toString())
                .param("id", id).param("userId", user.id()).update();
        if (updated != 1) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "strategy not found");
        audit(user.id(), id, "UPDATE_DRAFT", mapper.createObjectNode());
        return ApiResponse.ok(detail(user.id(), id));
    }

    @PostMapping("/{id}/validate")
    public ApiResponse<JsonNode> validate(@AuthenticationPrincipal UserPrincipal user, @PathVariable long id) {
        JsonNode draft = draft(user.id(), id);
        try {
            JsonNode result = quant.post().uri("/internal/v1/configs/validate")
                    .body(withVersion(draft, nextVersion(id))).retrieve().body(JsonNode.class);
            audit(user.id(), id, "VALIDATE", mapper.createObjectNode()
                    .put("valid", result != null && result.path("valid").asBoolean()));
            return ApiResponse.ok(result);
        } catch (RuntimeException exception) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "strategy validator unavailable", exception);
        }
    }

    /** 发布前强制重新校验；发布后只新增版本，绝不修改历史版本 JSON。 */
    @PostMapping("/{id}/publish")
    @Transactional
    public ApiResponse<StrategyVersion> publish(@AuthenticationPrincipal UserPrincipal user, @PathVariable long id) {
        JsonNode config = withVersion(draft(user.id(), id), nextVersion(id));
        JsonNode validation;
        try {
            validation = quant.post().uri("/internal/v1/configs/validate").body(config)
                    .retrieve().body(JsonNode.class);
        } catch (RuntimeException exception) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "strategy validator unavailable", exception);
        }
        if (validation == null || !validation.path("valid").asBoolean())
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY,
                    validation == null ? "invalid strategy" : validation.path("errors").toString());
        int version = config.path("version").asInt();
        jdbc.sql("insert into strategy_versions(strategy_config_id,version_no,config_json,config_hash) " +
                        "values (:id,:version,:config,:hash)")
                .param("id", id).param("version", version).param("config", config.toString())
                .param("hash", sha256(config.toString())).update();
        jdbc.sql("update strategy_configs set status='PUBLISHED' where id=:id and owner_user_id=:userId")
                .param("id", id).param("userId", user.id()).update();
        audit(user.id(), id, "PUBLISH", mapper.createObjectNode().put("version", version));
        return ApiResponse.ok(versions(user.id(), id).getFirst());
    }

    /** 使用当前草稿运行但不保存正式分析结果。 */
    @PostMapping("/{id}/simulate")
    public ApiResponse<JsonNode> simulate(@AuthenticationPrincipal UserPrincipal user, @PathVariable long id,
                                          @RequestParam String symbol) {
        if (!jdbc.sql("select exists(select 1 from stocks where symbol=:symbol and status='ACTIVE')")
                .param("symbol", symbol).query(Boolean.class).single())
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "stock not found");
        JsonNode config = withVersion(draft(user.id(), id), nextVersion(id));
        ObjectNode request = mapper.createObjectNode().put("symbol", symbol).set("strategy", config);
        try {
            JsonNode result = quant.post().uri("/internal/v1/analyses").body(request)
                    .retrieve().body(JsonNode.class);
            audit(user.id(), id, "SIMULATE", mapper.createObjectNode().put("symbol", symbol)
                    .put("status", result == null ? "UNKNOWN" : result.path("status").asText()));
            return ApiResponse.ok(result);
        } catch (RuntimeException exception) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "strategy simulation failed", exception);
        }
    }

    @GetMapping("/{id}/versions")
    public ApiResponse<List<StrategyVersion>> listVersions(@AuthenticationPrincipal UserPrincipal user,
                                                            @PathVariable long id) {
        return ApiResponse.ok(versions(user.id(), id));
    }

    @GetMapping("/{id}/versions/{version}")
    public ApiResponse<StrategyVersionDetail> getVersion(@AuthenticationPrincipal UserPrincipal user,
                                                         @PathVariable long id, @PathVariable int version) {
        return ApiResponse.ok(version(user.id(), id, version));
    }

    @GetMapping("/{id}/diff")
    public ApiResponse<List<ConfigChange>> diff(@AuthenticationPrincipal UserPrincipal user, @PathVariable long id,
                                                @RequestParam int fromVersion, @RequestParam int toVersion) {
        JsonNode before = version(user.id(), id, fromVersion).configJson();
        JsonNode after = version(user.id(), id, toVersion).configJson();
        List<ConfigChange> changes = new ArrayList<>();
        collectChanges("$", before, after, changes);
        return ApiResponse.ok(changes);
    }

    /** 回滚通过复制旧快照创建新版本，历史发布记录保持不变。 */
    @PostMapping("/{id}/versions/{version}/rollback")
    @Transactional
    public ApiResponse<StrategyVersion> rollback(@AuthenticationPrincipal UserPrincipal user,
                                                  @PathVariable long id, @PathVariable int version) {
        JsonNode config = withVersion(version(user.id(), id, version).configJson(), nextVersion(id));
        JsonNode validation = validateConfig(config);
        if (!validation.path("valid").asBoolean())
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, validation.path("errors").toString());
        int newVersion = config.path("version").asInt();
        jdbc.sql("insert into strategy_versions(strategy_config_id,version_no,config_json,config_hash) " +
                        "values (:id,:version,:config,:hash)")
                .param("id", id).param("version", newVersion).param("config", config.toString())
                .param("hash", sha256(config.toString())).update();
        jdbc.sql("update strategy_configs set draft_json=:config,status='PUBLISHED' " +
                        "where id=:id and owner_user_id=:userId")
                .param("config", config.toString()).param("id", id).param("userId", user.id()).update();
        audit(user.id(), id, "ROLLBACK", mapper.createObjectNode()
                .put("sourceVersion", version).put("newVersion", newVersion));
        return ApiResponse.ok(versions(user.id(), id).getFirst());
    }

    @GetMapping("/{id}/audit")
    public ApiResponse<List<AuditEntry>> auditEntries(@AuthenticationPrincipal UserPrincipal user,
                                                       @PathVariable long id) {
        requireOwned(user.id(), id);
        return ApiResponse.ok(jdbc.sql("select id,action,details_json,created_at from strategy_audit_logs " +
                        "where strategy_config_id=:id and user_id=:userId order by created_at desc limit 100")
                .param("id", id).param("userId", user.id())
                .query((rs, row) -> new AuditEntry(rs.getLong("id"), rs.getString("action"),
                        parse(rs.getString("details_json")), rs.getTimestamp("created_at").toLocalDateTime())).list());
    }

    private List<StrategyVersion> versions(long userId, long id) {
        requireOwned(userId, id);
        return jdbc.sql("select v.id,v.version_no,v.status,v.config_hash,v.published_at from strategy_versions v " +
                        "join strategy_configs c on c.id=v.strategy_config_id " +
                        "where c.id=:id and c.owner_user_id=:userId order by v.version_no desc")
                .param("id", id).param("userId", userId).query(StrategyVersion.class).list();
    }

    private StrategyVersionDetail version(long userId, long id, int version) {
        requireOwned(userId, id);
        return jdbc.sql("select v.id,v.version_no,v.status,v.config_hash,v.config_json,v.published_at " +
                        "from strategy_versions v join strategy_configs c on c.id=v.strategy_config_id " +
                        "where c.id=:id and c.owner_user_id=:userId and v.version_no=:version")
                .param("id", id).param("userId", userId).param("version", version)
                .query((rs, row) -> new StrategyVersionDetail(rs.getLong("id"), rs.getInt("version_no"),
                        rs.getString("status"), rs.getString("config_hash"), parse(rs.getString("config_json")),
                        rs.getTimestamp("published_at").toLocalDateTime()))
                .optional().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "strategy version not found"));
    }

    private StrategyDetail detail(long userId, long id) {
        return jdbc.sql("select id,strategy_key,name,status,draft_json,updated_at from strategy_configs " +
                        "where id=:id and owner_user_id=:userId")
                .param("id", id).param("userId", userId)
                .query((rs, row) -> new StrategyDetail(rs.getLong("id"), rs.getString("strategy_key"),
                        rs.getString("name"), rs.getString("status"), parse(rs.getString("draft_json")),
                        rs.getTimestamp("updated_at").toLocalDateTime())).single();
    }

    private JsonNode draft(long userId, long id) {
        requireOwned(userId, id);
        return jdbc.sql("select draft_json from strategy_configs where id=:id and owner_user_id=:userId")
                .param("id", id).param("userId", userId).query(String.class).optional()
                .map(this::parse).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "strategy not found"));
    }

    private void requireOwned(long userId, long id) {
        if (!jdbc.sql("select exists(select 1 from strategy_configs where id=:id and owner_user_id=:userId)")
                .param("id", id).param("userId", userId).query(Boolean.class).single())
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "strategy not found");
    }

    private int nextVersion(long id) {
        return jdbc.sql("select coalesce(max(version_no),0)+1 from strategy_versions where strategy_config_id=:id")
                .param("id", id).query(Integer.class).single();
    }

    private JsonNode withVersion(JsonNode source, int version) {
        ObjectNode copy = source.deepCopy();
        copy.put("version", version);
        return copy;
    }

    private JsonNode validateConfig(JsonNode config) {
        try {
            return Objects.requireNonNull(quant.post().uri("/internal/v1/configs/validate")
                    .body(config).retrieve().body(JsonNode.class));
        } catch (RuntimeException exception) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "strategy validator unavailable", exception);
        }
    }

    private void audit(long userId, long strategyId, String action, JsonNode details) {
        jdbc.sql("insert into strategy_audit_logs(user_id,strategy_config_id,action,details_json) " +
                        "values (:userId,:strategyId,:action,:details)")
                .param("userId", userId).param("strategyId", strategyId).param("action", action)
                .param("details", details.toString()).update();
    }

    private static void collectChanges(String path, JsonNode before, JsonNode after, List<ConfigChange> changes) {
        if (Objects.equals(before, after)) return;
        if (before != null && after != null && before.isObject() && after.isObject()) {
            Set<String> fields = new HashSet<>();
            before.fieldNames().forEachRemaining(fields::add);
            after.fieldNames().forEachRemaining(fields::add);
            fields.stream().sorted().forEach(field -> collectChanges(path + "." + field,
                    before.get(field), after.get(field), changes));
            return;
        }
        changes.add(new ConfigChange(path, before, after));
    }

    private void requireConfig(JsonNode config) {
        if (config == null || !config.isObject() || config.path("key").asText().isBlank())
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "strategy config and key are required");
    }

    private JsonNode parse(String value) {
        try { return mapper.readTree(value); }
        catch (Exception exception) { throw new IllegalStateException("invalid stored strategy json", exception); }
    }

    private static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception exception) { throw new IllegalStateException(exception); }
    }

    public record SaveStrategyRequest(String name, JsonNode config) {}
    public record StrategySummary(long id, String strategyKey, String name, String status,
                                  LocalDateTime updatedAt, int latestVersion) {}
    public record StrategyDetail(long id, String strategyKey, String name, String status,
                                 JsonNode draftJson, LocalDateTime updatedAt) {}
    public record StrategyVersion(long id, int versionNo, String status, String configHash,
                                  LocalDateTime publishedAt) {}
    public record StrategyVersionDetail(long id, int versionNo, String status, String configHash,
                                        JsonNode configJson, LocalDateTime publishedAt) {}
    public record ConfigChange(String path, JsonNode before, JsonNode after) {}
    public record AuditEntry(long id, String action, JsonNode detailsJson, LocalDateTime createdAt) {}
}
