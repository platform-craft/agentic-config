package bench;

import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/** Matches events against rules and counts the hits for each rule. */
public final class EventMatcher {
    private EventMatcher() {}

    /** Return an array whose entry i is the number of events matching rule i. */
    public static int[] matchAll(List<Event> events, List<Rule> rules) {
        int[] counts = new int[rules.size()];
        for (int i = 0; i < rules.size(); i++) {
            int hits = 0;
            for (Event event : events) {
                if (matches(event, rules.get(i))) {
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
