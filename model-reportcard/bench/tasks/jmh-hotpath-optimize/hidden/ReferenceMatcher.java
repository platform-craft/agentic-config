package benchcheck;

import bench.Event;
import bench.Rule;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/** Independent oracle with the same semantics as the reference implementation. */
public final class ReferenceMatcher {
    private ReferenceMatcher() {}

    /** Count matching events for each rule using a direct, straightforward scan. */
    public static int[] matchAll(List<Event> events, List<Rule> rules) {
        int[] counts = new int[rules.size()];
        for (int i = 0; i < rules.size(); i++) {
            Rule rule = rules.get(i);
            int hits = 0;
            for (Event event : events) {
                if (matches(event, rule)) {
                    hits++;
                }
            }
            counts[i] = hits;
        }
        return counts;
    }

    private static boolean matches(Event event, Rule rule) {
        Pattern typePattern = Pattern.compile("^\\Q" + rule.type + "\\E$");
        if (!typePattern.matcher(event.type).matches()) {
            return false;
        }
        for (Map.Entry<String, String> entry : rule.constraints.entrySet()) {
            String actual = event.attributes.get(entry.getKey());
            if (actual == null) {
                return false;
            }
            Pattern valuePattern = Pattern.compile("^\\Q" + entry.getValue() + "\\E$");
            if (!valuePattern.matcher(actual).matches()) {
                return false;
            }
        }
        return true;
    }
}
