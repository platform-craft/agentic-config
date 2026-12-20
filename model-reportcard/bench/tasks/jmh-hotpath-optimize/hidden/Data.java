package benchcheck;

import bench.Event;
import bench.Rule;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

/** Deterministic event and rule generators shared by the hidden checks. */
public final class Data {
    private Data() {}

    /** Build a repeatable set of events with the given attribute width. */
    public static List<Event> events(int count, int width) {
        Random random = new Random(20261220L + width);
        List<Event> result = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            String type = "type-" + random.nextInt(width);
            Map<String, String> attrs = new LinkedHashMap<>();
            for (int key = 0; key < width; key++) {
                attrs.put("k" + key, "v" + random.nextInt(width));
            }
            result.add(new Event(type, attrs));
        }
        return List.copyOf(result);
    }

    /** Build a repeatable set of rules with the given constraint width. */
    public static List<Rule> rules(int count, int constraints, int width) {
        Random random = new Random(911L + constraints);
        List<Rule> result = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            String type = "type-" + random.nextInt(width);
            Map<String, String> required = new LinkedHashMap<>();
            for (int key = 0; key < constraints; key++) {
                required.put("k" + key, "v" + random.nextInt(width));
            }
            result.add(new Rule(type, required));
        }
        return List.copyOf(result);
    }
}
