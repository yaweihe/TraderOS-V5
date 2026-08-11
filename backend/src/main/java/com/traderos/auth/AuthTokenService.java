package com.traderos.auth;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.LocalDateTime;
import java.util.Base64;

@Service
/** 签发并轮换长期刷新令牌；数据库只保存摘要，原始令牌只通过 HttpOnly Cookie 返回。 */
public class AuthTokenService {
    private static final SecureRandom RANDOM = new SecureRandom();

    private final JdbcClient jdbc;
    private final JwtService jwtService;
    private final RoleService roleService;
    private final long refreshExpirySeconds;

    public AuthTokenService(JdbcClient jdbc, JwtService jwtService, RoleService roleService,
                            @Value("${traderos.jwt.refresh-expiry-seconds:2592000}") long refreshExpirySeconds) {
        this.jdbc = jdbc;
        this.jwtService = jwtService;
        this.roleService = roleService;
        this.refreshExpirySeconds = refreshExpirySeconds;
    }

    @Transactional
    public TokenPair issue(long userId, String username) {
        String refreshToken = newRefreshToken();
        jdbc.sql("insert into refresh_tokens(user_id, token_hash, expires_at) values (:userId, :hash, :expiresAt)")
                .param("userId", userId)
                .param("hash", hash(refreshToken))
                .param("expiresAt", LocalDateTime.now().plusSeconds(refreshExpirySeconds))
                .update();
        return pair(userId, username, refreshToken);
    }

    @Transactional
    /** 每次刷新都撤销旧令牌；并发或重放请求只有第一次能够成功。 */
    public TokenPair rotate(String refreshToken) {
        if (refreshToken == null || refreshToken.isBlank()) throw invalidRefreshToken();
        RefreshTokenRow row = jdbc.sql("""
                        select rt.id, u.id as user_id, u.username
                        from refresh_tokens rt join users u on u.id = rt.user_id
                        where rt.token_hash = :hash and rt.revoked_at is null
                          and rt.expires_at > current_timestamp and u.status = 'ACTIVE'
                        """)
                .param("hash", hash(refreshToken))
                .query(RefreshTokenRow.class)
                .optional()
                .orElseThrow(AuthTokenService::invalidRefreshToken);
        int revoked = jdbc.sql("update refresh_tokens set revoked_at = current_timestamp where id = :id and revoked_at is null")
                .param("id", row.id())
                .update();
        if (revoked != 1) throw invalidRefreshToken();
        return issue(row.userId(), row.username());
    }

    @Transactional
    public void revoke(String refreshToken) {
        if (refreshToken == null || refreshToken.isBlank()) return;
        jdbc.sql("update refresh_tokens set revoked_at = current_timestamp where token_hash = :hash and revoked_at is null")
                .param("hash", hash(refreshToken))
                .update();
    }

    public long refreshExpirySeconds() {
        return refreshExpirySeconds;
    }

    private TokenPair pair(long userId, String username, String refreshToken) {
        var roles = roleService.rolesForUser(userId);
        return new TokenPair(jwtService.issue(userId, username, roles), jwtService.expirySeconds(), refreshToken, roles);
    }

    private static String newRefreshToken() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    static String hash(String token) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.UTF_8));
            return java.util.HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException exception) {
            throw new IllegalStateException("SHA-256 is unavailable", exception);
        }
    }

    private static ResponseStatusException invalidRefreshToken() {
        return new ResponseStatusException(HttpStatus.UNAUTHORIZED, "invalid refresh token");
    }

    public record TokenPair(String accessToken, long expiresIn, String refreshToken, java.util.Set<String> roles) {}
    record RefreshTokenRow(long id, long userId, String username) {}
}
