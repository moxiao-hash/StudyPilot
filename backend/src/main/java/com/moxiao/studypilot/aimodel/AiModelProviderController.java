package com.moxiao.studypilot.aimodel;

import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import jakarta.validation.Valid;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/ai-models/providers")
public class AiModelProviderController {
    private final AiModelProviderService service;

    public AiModelProviderController(AiModelProviderService service) {
        this.service = service;
    }

    @GetMapping
    AiModelProviderService.Catalog list(@AuthenticationPrincipal AuthenticatedUser user) {
        return service.list(user.id());
    }

    @PostMapping
    AiModelProviderService.Catalog save(@AuthenticationPrincipal AuthenticatedUser user,
            @Valid @RequestBody AiModelProviderService.Save request) {
        return service.save(user.id(), user.id(), request);
    }

    @PostMapping("/{id}/activate")
    AiModelProviderService.Catalog activate(@AuthenticationPrincipal AuthenticatedUser user, @PathVariable String id) {
        return service.activate(user.id(), user.id(), id);
    }

    @PostMapping("/use-default")
    AiModelProviderService.Catalog useDefault(@AuthenticationPrincipal AuthenticatedUser user) {
        return service.useDefault(user.id());
    }

    @DeleteMapping("/{id}")
    AiModelProviderService.Catalog delete(@AuthenticationPrincipal AuthenticatedUser user, @PathVariable String id) {
        return service.delete(user.id(), user.id(), id);
    }

    @PostMapping("/fetch-models")
    AiModelProviderService.FetchResult fetch(@AuthenticationPrincipal AuthenticatedUser user,
            @Valid @RequestBody AiModelProviderService.Fetch request) {
        return service.fetch(user.id(), user.id(), request);
    }
}

@RestController
@RequestMapping("/api/admin/ai-models/providers")
class AdminAiModelProviderController {
    private final AiModelProviderService service;

    AdminAiModelProviderController(AiModelProviderService service) {
        this.service = service;
    }

    @GetMapping
    AiModelProviderService.Catalog list() {
        return service.list(null);
    }

    @PostMapping
    AiModelProviderService.Catalog save(@AuthenticationPrincipal AuthenticatedUser user,
            @Valid @RequestBody AiModelProviderService.Save request) {
        return service.save(user.id(), null, request);
    }

    @PostMapping("/{id}/activate")
    AiModelProviderService.Catalog activate(@AuthenticationPrincipal AuthenticatedUser user, @PathVariable String id) {
        return service.activate(user.id(), null, id);
    }

    @DeleteMapping("/{id}")
    AiModelProviderService.Catalog delete(@AuthenticationPrincipal AuthenticatedUser user, @PathVariable String id) {
        return service.delete(user.id(), null, id);
    }

    @PostMapping("/fetch-models")
    AiModelProviderService.FetchResult fetch(@AuthenticationPrincipal AuthenticatedUser user,
            @Valid @RequestBody AiModelProviderService.Fetch request) {
        return service.fetch(user.id(), null, request);
    }
}

@RestController
class InternalAiModelProviderController {
    private final AiModelProviderService service;

    InternalAiModelProviderController(AiModelProviderService service) {
        this.service = service;
    }

    @GetMapping("/internal/ai-models/resolve")
    ResponseEntity<AiModelProviderService.Resolution> resolve(@RequestParam String ownerId) {
        if (ownerId.isBlank()) {
            throw new IllegalArgumentException("ownerId 不能为空");
        }
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(service.resolve(ownerId));
    }
}
