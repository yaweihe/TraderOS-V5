package com.traderos.auth;

import com.traderos.common.ApiResponse;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.Set;

@RestController
@RequestMapping("/api/v1/users")
/** 返回当前访问令牌实际生效的用户身份和权限。 */
public class UserProfileController {
    @GetMapping("/me")
    public ApiResponse<CurrentUser> me(@AuthenticationPrincipal UserPrincipal principal) {
        return ApiResponse.ok(new CurrentUser(principal.id(), principal.username(), "ACTIVE", principal.roles()));
    }

    public record CurrentUser(long id, String username, String status, Set<String> roles) {}
}
