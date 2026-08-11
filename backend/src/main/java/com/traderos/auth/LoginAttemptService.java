package com.traderos.auth;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import java.time.LocalDateTime;
import java.util.Locale;

@Service
/** 对登录标识摘要进行持久化失败计数，避免单实例重启绕过登录限制。 */
public class LoginAttemptService {
    private static final String DUMMY_PASSWORD_HASH =
            "$2a$10$cvgj73zjjNpYfaPPYriIreih501YLFNMyG5pesPL9Mp2snx/BQcaC";

    private final JdbcClient jdbc;
    private final PasswordEncoder encoder;
    private final int maximumAttempts;
    private final long lockSeconds;

    public LoginAttemptService(JdbcClient jdbc, PasswordEncoder encoder,
                               @Value("${traderos.auth.maximum-login-attempts:5}") int maximumAttempts,
                               @Value("${traderos.auth.login-lock-seconds:900}") long lockSeconds) {
        this.jdbc = jdbc;
        this.encoder = encoder;
        this.maximumAttempts = maximumAttempts;
        this.lockSeconds = lockSeconds;
    }

    @Transactional(noRollbackFor = ResponseStatusException.class)
    /** 成功时清除失败状态；失败达到阈值时立即锁定，且未知用户名走相同校验路径。 */
    public AuthenticatedUser authenticate(String username, String password) {
        String normalizedUsername = username.trim();
        String identifierHash = AuthTokenService.hash(normalizedUsername.toLowerCase(Locale.ROOT));
        LoginThrottleRow throttle = findThrottle(identifierHash);
        LocalDateTime now = LocalDateTime.now();
        if (throttle != null && throttle.lockedUntil() != null && throttle.lockedUntil().isAfter(now)) {
            throw locked();
        }

        UserRow user = jdbc.sql("select id, username, password_hash, status from users where username = :username")
                .param("username", normalizedUsername)
                .query(UserRow.class)
                .optional()
                .orElse(null);
        boolean valid = user != null
                ? "ACTIVE".equals(user.status()) && encoder.matches(password, user.passwordHash())
                : encoder.matches(password, DUMMY_PASSWORD_HASH) && false;
        if (!valid) {
            int failures = throttle == null || throttle.lockedUntil() != null ? 1 : throttle.failedAttempts() + 1;
            LocalDateTime lockedUntil = failures >= maximumAttempts ? now.plusSeconds(lockSeconds) : null;
            saveThrottle(identifierHash, failures, lockedUntil, throttle != null);
            if (lockedUntil != null) throw locked();
            throw invalidCredentials();
        }

        jdbc.sql("delete from login_attempt_throttles where identifier_hash = :hash")
                .param("hash", identifierHash)
                .update();
        return new AuthenticatedUser(user.id(), user.username());
    }

    private LoginThrottleRow findThrottle(String identifierHash) {
        return jdbc.sql("select failed_attempts, locked_until from login_attempt_throttles where identifier_hash = :hash for update")
                .param("hash", identifierHash)
                .query(LoginThrottleRow.class)
                .optional()
                .orElse(null);
    }

    private void saveThrottle(String identifierHash, int failures, LocalDateTime lockedUntil, boolean exists) {
        if (exists) {
            jdbc.sql("""
                            update login_attempt_throttles
                            set failed_attempts = :failures, locked_until = :lockedUntil, updated_at = current_timestamp
                            where identifier_hash = :hash
                            """)
                    .param("hash", identifierHash)
                    .param("failures", failures)
                    .param("lockedUntil", lockedUntil)
                    .update();
        } else {
            jdbc.sql("""
                            insert into login_attempt_throttles(identifier_hash, failed_attempts, locked_until)
                            values (:hash, :failures, :lockedUntil)
                            """)
                    .param("hash", identifierHash)
                    .param("failures", failures)
                    .param("lockedUntil", lockedUntil)
                    .update();
        }
    }

    private static ResponseStatusException invalidCredentials() {
        return new ResponseStatusException(HttpStatus.UNAUTHORIZED, "invalid credentials");
    }

    private static ResponseStatusException locked() {
        return new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS, "too many login attempts");
    }

    public record AuthenticatedUser(long id, String username) {}
    record UserRow(long id, String username, String passwordHash, String status) {}
    record LoginThrottleRow(int failedAttempts, LocalDateTime lockedUntil) {}
}
