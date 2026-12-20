package benchcheck;

import bench.Event;
import bench.EventMatcher;
import bench.Rule;
import java.util.Arrays;
import java.util.List;

/** Checks that the candidate matcher agrees with the reference oracle. */
public final class Equivalence {
    private Equivalence() {}

    private static void emit(String name, boolean passed, String detail) {
        if (passed) {
            System.out.println("CHECK " + name + " PASS");
        } else {
            System.out.println("CHECK " + name + " FAIL " + detail);
        }
    }

    private static void compare(String name, List<Event> events, List<Rule> rules) {
        int[] expected = ReferenceMatcher.matchAll(events, rules);
        int[] actual = EventMatcher.matchAll(events, rules);
        emit(name, Arrays.equals(expected, actual),
                "expected=" + Arrays.toString(expected) + " actual=" + Arrays.toString(actual));
    }

    public static void main(String[] args) {
        compare("equivalence_empty", List.of(), Data.rules(4, 2, 5));
        compare("equivalence_small", Data.events(200, 7), Data.rules(20, 3, 7));
        compare("equivalence_large", Data.events(400, 11), Data.rules(30, 4, 11));
        compare("equivalence_missing_keys", Data.events(160, 5), Data.rules(24, 8, 5));
    }
}
