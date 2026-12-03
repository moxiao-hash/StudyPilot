package com.moxiao.studypilot.roadmap.admin;

import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import org.springframework.core.io.Resource;
import org.springframework.http.CacheControl;
import org.springframework.http.ContentDisposition;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;
import tools.jackson.databind.JsonNode;

import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Set;

@RestController
public class AdminResourceController {
    private static final String ADMIN = "/api/admin/resources";
    private static final Set<String> INLINE_TYPES = Set.of(
            "application/pdf", "text/plain", "image/png", "image/jpeg", "image/gif", "image/webp",
            "audio/mpeg", "audio/wav", "video/mp4", "video/webm");
    private final AdminResourceService resources;

    public AdminResourceController(AdminResourceService resources) {
        this.resources = resources;
    }

    @GetMapping(ADMIN)
    Items list(@RequestParam(required = false) String templateId, @RequestParam(required = false) String stageId,
            @RequestParam(required = false) String moduleId, @RequestParam(required = false) String nodeId,
            @RequestParam(required = false) AdminResourceService.Type type, @RequestParam(required = false) String q) {
        return new Items(resources.list(templateId, stageId, moduleId, nodeId, type, q));
    }

    @PostMapping(ADMIN)
    @ResponseStatus(HttpStatus.CREATED)
    AdminResourceService.View create(@AuthenticationPrincipal AuthenticatedUser actor, @RequestBody JsonNode request) {
        return resources.create(actor.id(), request);
    }

    @PostMapping(path = ADMIN + "/upload", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    @ResponseStatus(HttpStatus.CREATED)
    AdminResourceService.View upload(@AuthenticationPrincipal AuthenticatedUser actor, @RequestParam MultipartFile file,
            @RequestParam String title, @RequestParam(defaultValue = "FILE") AdminResourceService.Type resourceType,
            @RequestParam(required = false) String description, @RequestParam(required = false) String templateId,
            @RequestParam(required = false) String stageId, @RequestParam(required = false) String moduleId,
            @RequestParam(required = false) String nodeId, @RequestParam(defaultValue = "0") int sortOrder,
            @RequestParam(defaultValue = "true") boolean enabled) {
        return resources.upload(actor.id(), new AdminResourceService.Fields(title, resourceType, description,
                null, templateId, stageId, moduleId, nodeId, sortOrder, enabled), file);
    }

    @PatchMapping(ADMIN + "/{id}")
    AdminResourceService.View patch(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id,
            @RequestBody JsonNode request) {
        return resources.patch(actor.id(), id, request);
    }

    @DeleteMapping(ADMIN + "/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void delete(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id) {
        resources.delete(actor.id(), id);
    }

    @GetMapping("/api/resources/{id}/download")
    ResponseEntity<Resource> download(@PathVariable String id) {
        var download = resources.download(id);
        boolean inline = download.contentType() != null && INLINE_TYPES.contains(download.contentType());
        MediaType type = inline ? MediaType.parseMediaType(download.contentType()) : MediaType.APPLICATION_OCTET_STREAM;
        var disposition = inline ? ContentDisposition.inline() : ContentDisposition.attachment();
        return ResponseEntity.ok().contentType(type)
                .header("Content-Disposition", disposition.filename(download.filename(), StandardCharsets.UTF_8).build().toString())
                .header("X-Content-Type-Options", "nosniff")
                .header("Content-Security-Policy", "sandbox; default-src 'none'")
                .cacheControl(CacheControl.noStore())
                .body(download.content());
    }

    record Items(List<AdminResourceService.View> items) {}
}
