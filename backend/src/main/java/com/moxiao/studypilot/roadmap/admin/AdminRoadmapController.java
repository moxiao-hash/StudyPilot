package com.moxiao.studypilot.roadmap.admin;

import com.moxiao.studypilot.auth.security.AuthenticatedUser;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

import java.util.List;

@RestController
@RequestMapping("/api/admin")
public class AdminRoadmapController {
    private final AdminRoadmapService roadmaps;

    public AdminRoadmapController(AdminRoadmapService roadmaps) {
        this.roadmaps = roadmaps;
    }

    @GetMapping("/roadmaps")
    Items list() {
        return new Items(roadmaps.list());
    }

    @GetMapping("/roadmaps/{id}/tree")
    AdminRoadmapService.Tree tree(@PathVariable String id) {
        return roadmaps.tree(id);
    }

    @PostMapping("/roadmaps")
    @ResponseStatus(HttpStatus.CREATED)
    AdminRoadmapService.Template createTemplate(@AuthenticationPrincipal AuthenticatedUser actor,
            @RequestBody JsonNode request) {
        return roadmaps.saveTemplate(actor.id(), null, request);
    }

    @PatchMapping("/roadmaps/{id}")
    AdminRoadmapService.Template patchTemplate(@AuthenticationPrincipal AuthenticatedUser actor,
            @PathVariable String id, @RequestBody JsonNode request) {
        return roadmaps.saveTemplate(actor.id(), id, request);
    }

    @DeleteMapping("/roadmaps/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void deleteTemplate(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id) {
        roadmaps.deleteTemplate(actor.id(), id);
    }

    @PostMapping("/roadmaps/{parent}/stages")
    @ResponseStatus(HttpStatus.CREATED)
    AdminRoadmapService.Stage createStage(@AuthenticationPrincipal AuthenticatedUser actor,
            @PathVariable String parent,
            @RequestBody JsonNode request) {
        return roadmaps.saveStage(actor.id(), parent, null, request);
    }

    @PatchMapping("/stages/{id}")
    AdminRoadmapService.Stage patchStage(@AuthenticationPrincipal AuthenticatedUser actor,
            @PathVariable String id, @RequestBody JsonNode request) {
        return roadmaps.saveStage(actor.id(), null, id, request);
    }

    @DeleteMapping("/stages/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void deleteStage(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id) {
        roadmaps.deleteStage(actor.id(), id);
    }

    @PostMapping("/stages/{parent}/modules")
    @ResponseStatus(HttpStatus.CREATED)
    AdminRoadmapService.Module createModule(@AuthenticationPrincipal AuthenticatedUser actor,
            @PathVariable String parent,
            @RequestBody JsonNode request) {
        return roadmaps.saveModule(actor.id(), parent, null, request);
    }

    @PatchMapping("/modules/{id}")
    AdminRoadmapService.Module patchModule(@AuthenticationPrincipal AuthenticatedUser actor,
            @PathVariable String id, @RequestBody JsonNode request) {
        return roadmaps.saveModule(actor.id(), null, id, request);
    }

    @DeleteMapping("/modules/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void deleteModule(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id) {
        roadmaps.deleteModule(actor.id(), id);
    }

    @PostMapping("/modules/{parent}/nodes")
    @ResponseStatus(HttpStatus.CREATED)
    AdminRoadmapService.Node createNode(@AuthenticationPrincipal AuthenticatedUser actor,
            @PathVariable String parent,
            @RequestBody JsonNode request) {
        return roadmaps.saveNode(actor.id(), parent, null, request);
    }

    @PatchMapping("/nodes/{id}")
    AdminRoadmapService.Node patchNode(@AuthenticationPrincipal AuthenticatedUser actor,
            @PathVariable String id, @RequestBody JsonNode request) {
        return roadmaps.saveNode(actor.id(), null, id, request);
    }

    @DeleteMapping("/nodes/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    void deleteNode(@AuthenticationPrincipal AuthenticatedUser actor, @PathVariable String id) {
        roadmaps.deleteNode(actor.id(), id);
    }

    record Items(List<AdminRoadmapService.Template> items) {}
}
