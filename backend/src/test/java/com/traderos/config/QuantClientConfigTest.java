package com.traderos.config;

import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import com.traderos.common.RequestTraceFilter;

import static org.springframework.test.web.client.match.MockRestRequestMatchers.header;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

class QuantClientConfigTest {
    @Test
    void configuredCredentialAndTraceHeadersAreAddedToQuantRequests() throws Exception {
        RestClient.Builder builder = RestClient.builder();
        MockRestServiceServer server = MockRestServiceServer.bindTo(builder).build();
        String token = "a-secure-test-token-with-32-characters";
        RestClient client = new QuantClientConfig().quantRestClient(
                builder, "http://quant-service:8000", token);
        server.expect(requestTo("http://quant-service:8000/internal/v1/probe"))
                .andExpect(header("X-Internal-Service-Token", token))
                .andExpect(header("X-Request-ID", "request-config-test"))
                .andExpect(header("X-Task-ID", "task-config-test"))
                .andRespond(withSuccess("{}", MediaType.APPLICATION_JSON));

        MockHttpServletRequest request = new MockHttpServletRequest();
        request.addHeader("X-Request-ID", "request-config-test");
        request.addHeader("X-Task-ID", "task-config-test");
        new RequestTraceFilter().doFilter(request, new MockHttpServletResponse(),
                (ignoredRequest, ignoredResponse) ->
                        client.get().uri("/internal/v1/probe").retrieve().toBodilessEntity());

        server.verify();
    }
}
