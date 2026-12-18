package harness.devdocs.capture;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.test.autoconfigure.web.servlet.MockMvcBuilderCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.test.web.servlet.ResultHandler;
import org.springframework.web.method.HandlerMethod;

import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

/**
 * MockMvc 가 보낸 요청과 받은 응답을 한 행씩 기록한다 (스펙 0050).
 *
 * <p>{@code @AutoConfigureMockMvc} 가 읽는 imports 파일로 붙어 대상 테스트 코드를 고치지 않는다.
 * 어느 API 인지는 URL 이 아니라 실제로 실행된 핸들러 메서드로 적는다. 경로 변수·리라이트를 추측하지 않으려는 것이다.
 */
@Configuration(proxyBeanMethods = false)
public class CaptureConfiguration {

    private static final Set<String> PLAIN_HEADERS = Set.of("content-type", "accept", "accept-language", "content-length");

    @Bean
    MockMvcBuilderCustomizer harnessDevDocsCapture() {
        return builder -> builder.alwaysDo(record());
    }

    static ResultHandler record() {
        return result -> {
            try {
                CaptureState.write(row(result));
            } catch (RuntimeException e) {
                // 캡처 실패가 테스트 결과를 바꾸면 안 된다
            }
        };
    }

    private static Map<String, Object> row(MvcResult r) throws Exception {
        HttpServletRequest req = r.getRequest();
        Map<String, Object> row = new LinkedHashMap<>();
        String[] t = CaptureState.current();
        row.put("kind", "http");
        row.put("testClass", t == null ? null : t[0]);
        row.put("testMethod", t == null ? null : t[1]);
        Object h = r.getHandler();
        if (h instanceof HandlerMethod hm) {
            row.put("handlerClass", hm.getBeanType().getSimpleName());
            row.put("handlerMethod", hm.getMethod().getName());
        }
        row.put("method", req.getMethod());
        // 경로 변수에도 전화번호·이메일이 들어간다 (/members/by-phone/010…)
        row.put("uri", CaptureState.scrub(req.getRequestURI()));
        row.put("query", req.getQueryString() == null ? null : CaptureState.scrub(req.getQueryString()));
        Map<String, String> headers = new LinkedHashMap<>();
        for (String name : Collections.list(req.getHeaderNames())) {
            headers.put(name, PLAIN_HEADERS.contains(name.toLowerCase()) ? req.getHeader(name) : CaptureState.MASK);
        }
        row.put("headers", headers);
        String reqType = req.getContentType();
        String reqBody = r.getRequest().getContentAsString();
        row.put("requestBody", CaptureState.body(reqBody, reqType));
        Map<String, String[]> params = req.getParameterMap();
        if (!params.isEmpty() && req.getQueryString() == null) {
            Map<String, Object> form = new LinkedHashMap<>();
            params.forEach((k, v) -> form.put(k, CaptureState.SECRET_KEY.matcher(k).matches() ? CaptureState.MASK
                    : CaptureState.scrub(String.join(",", v))));
            row.put("params", form);
        }
        MockHttpServletResponse res = r.getResponse();
        row.put("status", res.getStatus());
        row.put("responseType", res.getContentType());
        row.put("responseBody", CaptureState.body(res.getContentAsString(StandardCharsets.UTF_8), res.getContentType()));
        if (r.getResolvedException() != null) {
            row.put("exception", r.getResolvedException().getClass().getSimpleName());
        }
        row.put("masked", true);
        return row;
    }
}
