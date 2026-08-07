package com.traderos.auth;

import com.traderos.common.ApiResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

import java.util.Map;

@RestController
@RequestMapping("/api/v1/auth")
public class AuthController {
    private final JdbcClient jdbc;
    private final PasswordEncoder encoder;
    private final JwtService jwtService;

    public AuthController(JdbcClient jdbc, PasswordEncoder encoder, JwtService jwtService) {
        this.jdbc = jdbc;
        this.encoder = encoder;
        this.jwtService = jwtService;
    }

    @PostMapping("/login")
    public ApiResponse<Map<String, Object>> login(@Valid @RequestBody LoginRequest request) {
        var user = jdbc.sql("select id, username, password_hash, status from users where username = :username")
                .param("username", request.username()).query(UserRow.class).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.UNAUTHORIZED, "invalid credentials"));
        if (!"ACTIVE".equals(user.status()) || !encoder.matches(request.password(), user.passwordHash())) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "invalid credentials");
        }
        return ApiResponse.ok(Map.of(
                "accessToken", jwtService.issue(user.id(), user.username()),
                "tokenType", "Bearer",
                "expiresIn", 3600
        ));
    }

    record LoginRequest(@NotBlank String username, @NotBlank String password) {}
    record UserRow(long id, String username, String passwordHash, String status) {}
}

