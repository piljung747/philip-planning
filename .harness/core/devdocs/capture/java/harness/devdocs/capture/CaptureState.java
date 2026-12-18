package harness.devdocs.capture;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.fasterxml.jackson.databind.node.TextNode;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * dev-docs 테스트 캡처의 공용 상태 — 지금 도는 테스트와 기록 파일 (스펙 0050).
 *
 * <p>하네스가 init script 로 테스트 소스에 넣는 코드다. 대상 프로젝트 코드에 남지 않는다.
 * 민감값은 파일에 쓰기 전에 가린다. 원본이 디스크에 닿지 않게 하려는 것이다.
 */
public final class CaptureState {

    static final ObjectMapper JSON = new ObjectMapper();
    static final String MASK = "<REDACTED>";
    // 키 이름으로 가린다 — 값 모양만으로는 토큰·비밀번호를 모두 알아볼 수 없다
    static final Pattern SECRET_KEY = Pattern.compile(
            "(?i).*(password|passwd|pwd|token|secret|otp|authorization|cookie|apikey|api_key|credential|session"
                    + "|phone|mobile|email|bizNum|businessNum|residentNum|registrationNum|accountNum|cardNum|birth).*");
    static final Pattern SECRET_EXACT = Pattern.compile("(?i)ci|di|ip|ipAddress");
    // 키가 평범해도 값이 토큰·이메일·전화번호 모양이면 가린다
    static final Pattern JWT = Pattern.compile("eyJ[\\w-]{8,}\\.[\\w-]+\\.[\\w-]+");
    static final Pattern EMAIL = Pattern.compile("[\\w.+-]+@[\\w-]+\\.[\\w.]+");
    static final Pattern PHONE = Pattern.compile("01[016789]-?\\d{3,4}-?\\d{4}");
    static final int ARRAY_KEEP = 3;

    private static final ThreadLocal<String[]> TEST = new ThreadLocal<>();
    private static volatile String[] lastTest;
    private static volatile List<String> mocks = List.of();

    private CaptureState() {
    }

    static void enter(String testClass, String method, String display, List<String> mockTypes) {
        String[] t = {testClass, method, display};
        TEST.set(t);
        lastTest = t;
        mocks = mockTypes;
    }

    static void leave() {
        TEST.remove();
    }

    static String[] current() {
        String[] t = TEST.get();
        return t != null ? t : lastTest;
    }

    static List<String> mocks() {
        return mocks;
    }

    static synchronized void write(Map<String, Object> row) {
        String file = System.getProperty("harness.capture.file");
        if (file == null || file.isBlank()) {
            return;
        }
        try {
            Files.writeString(Path.of(file), JSON.writeValueAsString(row) + "\n", StandardCharsets.UTF_8,
                    StandardOpenOption.CREATE, StandardOpenOption.APPEND);
        } catch (IOException e) {
            // 캡처 실패가 테스트 결과를 바꾸면 안 된다 — 기록만 놓친다
        }
    }

    /** JSON 이면 가린 트리, 아니면 가린 문자열(앞 2000자). */
    static Object body(String raw, String contentType) {
        if (raw == null || raw.isEmpty()) {
            return null;
        }
        if (contentType != null && contentType.toLowerCase().contains("json")) {
            try {
                return mask(JSON.readTree(raw));
            } catch (IOException e) {
                // JSON 이라 했지만 아니다 — 문자열로 남긴다
            }
        }
        String s = raw.length() > 2000 ? raw.substring(0, 2000) : raw;
        return scrub(s);
    }

    static JsonNode mask(JsonNode n) {
        if (n == null) {
            return null;
        }
        if (n.isObject()) {
            ObjectNode o = (ObjectNode) n;
            Iterator<Map.Entry<String, JsonNode>> it = o.fields();
            ObjectNode out = JSON.createObjectNode();
            while (it.hasNext()) {
                Map.Entry<String, JsonNode> e = it.next();
                String k = e.getKey();
                JsonNode v = e.getValue();
                if ((SECRET_KEY.matcher(k).matches() || SECRET_EXACT.matcher(k).matches()) && !v.isNull()
                        && !v.isContainerNode() && !v.isBoolean()) {
                    // 구조와 타입을 지킨다 — 숫자는 0, 나머지는 <REDACTED>
                    out.set(k, v.isNumber() ? JSON.getNodeFactory().numberNode(0) : TextNode.valueOf(MASK));
                } else {
                    out.set(k, mask(v));
                }
            }
            return out;
        }
        if (n.isArray()) {
            ArrayNode out = JSON.createArrayNode();
            int i = 0;
            for (JsonNode x : n) {
                if (i++ >= ARRAY_KEEP) {
                    break;
                }
                out.add(mask(x));
            }
            return out;
        }
        if (n.isTextual()) {
            return TextNode.valueOf(scrub(n.asText()));
        }
        return n;
    }

    static String scrub(String s) {
        s = JWT.matcher(s).replaceAll(MASK);
        s = EMAIL.matcher(s).replaceAll(MASK);
        return PHONE.matcher(s).replaceAll(MASK);
    }
}
