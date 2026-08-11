package com.traderos.auth;

import com.traderos.common.ApiResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseCookie;
import org.springframework.web.bind.annotation.*;

import java.util.Map;

@RestController
@RequestMapping("/api/v1/auth")
public class AuthController {
    private final LoginAttemptService loginAttemptService;
    private final AuthTokenService tokenService;
    private final boolean secureCookie;

    public AuthController(LoginAttemptService loginAttemptService, AuthTokenService tokenService,
                          @org.springframework.beans.factory.annotation.Value("${traderos.jwt.secure-cookie:false}") boolean secureCookie) {
        this.loginAttemptService = loginAttemptService;
        this.tokenService = tokenService;
        this.secureCookie = secureCookie;
    }

    @PostMapping("/login")
    public ApiResponse<Map<String, Object>> login(@Valid @RequestBody LoginRequest request,
                                                   jakarta.servlet.http.HttpServletResponse response) {
        var user = loginAttemptService.authenticate(request.username(), request.password());
        var tokens = tokenService.issue(user.id(), user.username());
        setRefreshCookie(response, tokens.refreshToken(), tokenService.refreshExpirySeconds());
        return ApiResponse.ok(Map.of(
                "accessToken", tokens.accessToken(),
                "tokenType", "Bearer",
                "expiresIn", tokens.expiresIn(),
                "roles", tokens.roles()
        ));
    }

    @PostMapping("/refresh")
    public ApiResponse<Map<String, Object>> refresh(
            @CookieValue(name = "traderos_refresh", required = false) String refreshToken,
            jakarta.servlet.http.HttpServletResponse response) {
        var tokens = tokenService.rotate(refreshToken);
        setRefreshCookie(response, tokens.refreshToken(), tokenService.refreshExpirySeconds());
        return ApiResponse.ok(Map.of(
                "accessToken", tokens.accessToken(),
                "tokenType", "Bearer",
                "expiresIn", tokens.expiresIn(),
                "roles", tokens.roles()
        ));
    }

    @PostMapping("/logout")
    public ApiResponse<Map<String, Object>> logout(
            @CookieValue(name = "traderos_refresh", required = false) String refreshToken,
            jakarta.servlet.http.HttpServletResponse response) {
        tokenService.revoke(refreshToken);
        setRefreshCookie(response, "", 0);
        return ApiResponse.ok(Map.of("loggedOut", true));
    }

    private void setRefreshCookie(jakarta.servlet.http.HttpServletResponse response, String value, long maxAge) {
        ResponseCookie cookie = ResponseCookie.from("traderos_refresh", value)
                .httpOnly(true)
                .secure(secureCookie)
                .sameSite("Strict")
                .path("/api/v1/auth")
                .maxAge(maxAge)
                .build();
        response.addHeader(HttpHeaders.SET_COOKIE, cookie.toString());
    }

    record LoginRequest(@NotBlank String username, @NotBlank String password) {}
}
