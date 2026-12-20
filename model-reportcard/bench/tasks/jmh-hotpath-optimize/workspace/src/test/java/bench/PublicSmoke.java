package bench;

import java.util.Arrays;
import java.util.List;
import java.util.Map;

/** Public smoke test for the event matcher. */
public final class PublicSmoke {
    private PublicSmoke() {}

    public static void main(String[] args) {
        Event click = new Event("click", Map.of("region", "eu", "tier", "gold"));
        Event view = new Event("view", Map.of("region", "us"));
        Rule eu = new Rule("click", Map.of("region", "eu"));
        Rule us = new Rule("click", Map.of("region", "us"));
        int[] counts = EventMatcher.matchAll(List.of(click, view), List.of(eu, us));
        if (counts.length != 2 || counts[0] != 1 || counts[1] != 0) {
            throw new AssertionError("unexpected counts: " + Arrays.toString(counts));
        }
        System.out.println("public smoke tests passed");
    }
}
