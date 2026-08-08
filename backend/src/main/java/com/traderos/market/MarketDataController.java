package com.traderos.market;

import com.fasterxml.jackson.databind.JsonNode;
import com.traderos.common.ApiResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;

@RestController
@RequestMapping("/api/v1/market-data")
/** 面向 Web 的行情门面；供应商选择、缓存和质量计算均委托给量化服务。 */
public class MarketDataController {
    private final RestClient client;

    public MarketDataController(RestClient.Builder builder, @Value("${traderos.quant-base-url}") String baseUrl) {
        this.client = builder.baseUrl(baseUrl).build();
    }

    @GetMapping("/{symbol}/quote")
    public ApiResponse<JsonNode> quote(@PathVariable String symbol) { return get("/internal/v1/market-data/" + symbol + "/quote"); }

    @GetMapping("/{symbol}/klines")
    public ApiResponse<JsonNode> klines(@PathVariable String symbol,
                                        @RequestParam(defaultValue = "1d") String period,
                                        @RequestParam(defaultValue = "60") int limit) {
        return get("/internal/v1/market-data/" + symbol + "/klines?period=" + period + "&limit=" + limit);
    }

    private ApiResponse<JsonNode> get(String uri) {
        try {
            return ApiResponse.ok(client.get().uri(uri).retrieve().body(JsonNode.class));
        } catch (RuntimeException exc) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "market data unavailable", exc);
        }
    }
}
