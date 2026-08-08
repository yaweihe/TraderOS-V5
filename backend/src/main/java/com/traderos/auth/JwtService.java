package com.traderos.auth;

import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import javax.crypto.SecretKey;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Date;

@Service
/** 签发并校验仅包含用户身份的短期访问令牌，不在令牌中保存业务数据。 */
public class JwtService {
    private final SecretKey key;
    private final long expirySeconds;

    public JwtService(@Value("${traderos.jwt.secret}") String secret,
                      @Value("${traderos.jwt.expiry-seconds:3600}") long expirySeconds) {
        this.key = Keys.hmacShaKeyFor(secret.getBytes(StandardCharsets.UTF_8));
        this.expirySeconds = expirySeconds;
    }

    public String issue(long userId, String username) {
        Instant now = Instant.now();
        return Jwts.builder().subject(Long.toString(userId)).claim("username", username)
                .issuedAt(Date.from(now)).expiration(Date.from(now.plusSeconds(expirySeconds)))
                .signWith(key).compact();
    }

    public UserPrincipal parse(String token) {
        var claims = Jwts.parser().verifyWith(key).build().parseSignedClaims(token).getPayload();
        return new UserPrincipal(Long.parseLong(claims.getSubject()), claims.get("username", String.class));
    }
}
