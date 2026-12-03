package com.moxiao.studypilot.roadmap.admin;

import tools.jackson.databind.JsonNode;

import java.util.ArrayList;
import java.util.List;

final class AdminRoadmapFields {
    private AdminRoadmapFields() {}

    static String text(JsonNode request, String field, String fallback, int max, boolean required) {
        JsonNode value = request.get(field);
        if (value != null && !value.isTextual()) {
            throw invalid(field);
        }
        String text = value == null ? fallback : value.asText().strip();
        if (text == null || text.length() > max || (required && text.isBlank())) {
            throw invalid(field);
        }
        return text;
    }

    static int integer(JsonNode request, String field, int fallback, int min) {
        JsonNode value = request.get(field);
        if (value == null) {
            return fallback;
        }
        if (!value.isIntegralNumber() || !value.canConvertToInt() || value.asInt() < min) {
            throw invalid(field);
        }
        return value.asInt();
    }

    static boolean bool(JsonNode request, String field, boolean fallback) {
        JsonNode value = request.get(field);
        if (value == null) {
            return fallback;
        }
        if (!value.isBoolean()) {
            throw invalid(field);
        }
        return value.asBoolean();
    }

    static List<String> strings(JsonNode values, String field) {
        if (!values.isArray()) {
            throw invalid(field);
        }
        List<String> result = new ArrayList<>();
        for (JsonNode value : values) {
            if (!value.isTextual() || value.asText().isBlank()) {
                throw invalid(field);
            }
            result.add(value.asText());
        }
        return result;
    }

    static IllegalArgumentException invalid(String field) {
        return new IllegalArgumentException(field + " 的值无效");
    }
}
