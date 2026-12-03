package com.moxiao.studypilot.admin;

import com.moxiao.studypilot.auth.domain.UserRole;
import com.moxiao.studypilot.auth.domain.UserStatus;
import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/admin/users")
public class AdminUserController {
    private final AdminUsers users;

    public AdminUserController(AdminUsers users) {
        this.users = users;
    }

    @GetMapping
    AdminUsers.Page list(@RequestParam(required = false) String q,
            @RequestParam(required = false) UserRole role, @RequestParam(required = false) UserStatus status) {
        return users.list(q, role, status);
    }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    AdminUsers.User create(@AuthenticationPrincipal AuthenticatedUser actor, @Valid @RequestBody Create request) {
        return users.create(actor.id(), request);
    }

    @PatchMapping("/{id}")
    AdminUsers.User patch(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id,
            @Valid @RequestBody Patch request) {
        return users.patch(actor.id(), id, request);
    }

    @PostMapping("/{id}/reset-password")
    AdminUsers.User reset(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id,
            @Valid @RequestBody Reset request) {
        return users.resetPassword(actor.id(), id, request.password());
    }

    @DeleteMapping("/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void delete(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id) {
        users.delete(actor.id(), id);
    }

    record Create(@NotBlank @Size(max = 255) @Pattern(regexp = "(?U)\\S+") String email,
            @NotBlank @Size(max = 80) String displayName, @NotBlank @Size(min = 6) String password,
            @NotNull UserRole role, UserStatus status) {}

    record Patch(@Size(min = 1, max = 80) String displayName, UserRole role, UserStatus status) {}

    record Reset(@NotBlank @Size(min = 6) String password) {}
}
