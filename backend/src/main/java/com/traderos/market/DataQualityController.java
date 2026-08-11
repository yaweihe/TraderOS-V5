package com.traderos.market;

import com.fasterxml.jackson.databind.JsonNode;
import com.traderos.common.ApiResponse;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/v1/data-quality")
/** 向 Web 端提供不含供应商原始正文的统一行情质量报告。 */
public class DataQualityController {
    private final RestClient client;

    public DataQualityController(@Qualifier("quantRestClient") RestClient client) {
        this.client = client;
    }

    @GetMapping("/{symbol}")
    public ApiResponse<JsonNode> report(@PathVariable String symbol) {
        try {
            JsonNode report = client.get().uri("/internal/v1/data-quality/" + symbol)
                    .retrieve().body(JsonNode.class);
            return ApiResponse.ok(report);
        } catch (RuntimeException exception) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE,
                    "data quality unavailable", exception);
        }
    }
}
