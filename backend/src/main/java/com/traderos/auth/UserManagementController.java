package com.traderos.auth;

import com.traderos.common.ApiResponse;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;
import java.util.Set;

@RestController
@RequestMapping("/api/v1/admin/users")
/** 管理员用户管理 API；具体授权由安全过滤链统一执行。 */
public class UserManagementController {
    private final UserManagementService service;

    public UserManagementController(UserManagementService service) {
        this.service = service;
    }

    @GetMapping
    public ApiResponse<List<UserManagementService.ManagedUser>> list(@AuthenticationPrincipal UserPrincipal currentUser) {
        return ApiResponse.ok(service.list(currentUser.id()));
    }

    @PostMapping
    public ApiResponse<UserManagementService.ManagedUser> create(@AuthenticationPrincipal UserPrincipal currentUser,
                                                                   @Valid @RequestBody CreateUserRequest request) {
        return ApiResponse.ok(service.create(currentUser.id(), request.username(), request.password(), request.admin()));
    }

    @PatchMapping("/{userId}/status")
    public ApiResponse<Map<String, Boolean>> updateStatus(@AuthenticationPrincipal UserPrincipal currentUser,
                                                           @PathVariable long userId,
                                                           @Valid @RequestBody StatusRequest request) {
        service.updateStatus(currentUser.id(), userId, request.status());
        return ApiResponse.ok(Map.of("updated", true));
    }

    @PutMapping("/{userId}/roles")
    public ApiResponse<Map<String, Boolean>> updateRoles(@AuthenticationPrincipal UserPrincipal currentUser,
                                                          @PathVariable long userId,
                                                          @RequestBody RolesRequest request) {
        service.updateRoles(currentUser.id(), userId, request.roles() == null ? Set.of() : request.roles());
        return ApiResponse.ok(Map.of("updated", true));
    }

    @PutMapping("/{userId}/password")
    public ApiResponse<Map<String, Boolean>> resetPassword(@PathVariable long userId,
                                                            @Valid @RequestBody PasswordRequest request) {
        service.resetPassword(userId, request.password());
        return ApiResponse.ok(Map.of("updated", true));
    }

    record CreateUserRequest(
            @NotBlank @Size(min = 3, max = 64) @Pattern(regexp = "[A-Za-z0-9_.-]+") String username,
            @NotBlank @Size(min = 8, max = 72) String password,
            boolean admin) {}
    record StatusRequest(@NotBlank String status) {}
    record RolesRequest(Set<String> roles) {}
    record PasswordRequest(@NotBlank @Size(min = 8, max = 72) String password) {}
}
