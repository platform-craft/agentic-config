package bench;

import java.util.Map;

/** One immutable event with a type and a set of string attributes. */
public final class Event {
    public final String type;
    public final Map<String, String> attributes;

    public Event(String type, Map<String, String> attributes) {
        this.type = type;
        this.attributes = Map.copyOf(attributes);
    }
}
