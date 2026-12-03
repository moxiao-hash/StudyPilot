package com.moxiao.studypilot.admin;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

abstract class AdminContractRequests {
    @Autowired MockMvc mvc;
    @Autowired ObjectMapper mapper;

    String adminToken() throws Exception {
        return login("admin", "adm01-fixture-password");
    }

    String register(String email) throws Exception {
        return json(request(post("/api/auth/register"), null, mapper.createObjectNode()
                .put("email", email).put("displayName", "Learner").put("password", "{{SECRET_n4mwd7dw}}").toString())
                .andExpect(status().isCreated())).path("accessToken").asText();
    }

    String login(String email, String password) throws Exception {
        return json(loginRequest(email, password).andExpect(status().isOk())).path("accessToken").asText();
    }

    ResultActions loginRequest(String email, String password) throws Exception {
        return request(post("/api/auth/login"), null, mapper.createObjectNode()
                .put("email", email).put("password", password).toString());
    }

    ResultActions request(MockHttpServletRequestBuilder request, String token, String body) throws Exception {
        if (token != null) {
            request.header("Authorization", "Bearer " + token);
        }
        if (body != null) {
            request.contentType("application/json").content(body);
        }
        return mvc.perform(request);
    }

    JsonNode json(ResultActions result) throws Exception {
        return mapper.readTree(result.andReturn().getResponse().getContentAsString());
    }
}
