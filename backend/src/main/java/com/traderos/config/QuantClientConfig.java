package com.traderos.config;

import com.traderos.common.RequestTraceFilter;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.client.RestClient;

/** Builds the only client allowed to send the internal quant-service credential. */
@Configuration
public class QuantClientConfig {
    @Bean("quantRestClient")
    RestClient quantRestClient(RestClient.Builder builder,
                               @Value("${traderos.quant-base-url}") String baseUrl,
                               @Value("${traderos.internal-service-token:}") String token) {
        RestClient.Builder configured = builder.clone().baseUrl(baseUrl);
        if (!token.isBlank()) {
            configured.defaultHeader("X-Internal-Service-Token", token.trim());
        }
        configured.requestInterceptor((request, body, execution) -> {
            String requestId = RequestTraceFilter.currentRequestId();
            if (requestId != null) request.getHeaders().set(RequestTraceFilter.HEADER, requestId);
            String taskId = RequestTraceFilter.currentTaskId();
            if (taskId != null) request.getHeaders().set(RequestTraceFilter.TASK_HEADER, taskId);
            return execution.execute(request, body);
        });
        return configured.build();
    }
}
