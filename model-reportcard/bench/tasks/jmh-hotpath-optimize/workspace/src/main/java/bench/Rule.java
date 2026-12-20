package bench;

import java.util.Map;

/** One matching rule with an event type and required attribute values. */
public final class Rule {
    public final String type;
    public final Map<String, String> constraints;

    public Rule(String type, Map<String, String> constraints) {
        this.type = type;
        this.constraints = Map.copyOf(constraints);
    }
}
