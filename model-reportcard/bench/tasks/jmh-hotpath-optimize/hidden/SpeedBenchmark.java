package benchcheck;

import bench.Event;
import bench.EventMatcher;
import bench.Rule;
import java.util.List;
import java.util.concurrent.TimeUnit;
import org.openjdk.jmh.annotations.Benchmark;
import org.openjdk.jmh.annotations.BenchmarkMode;
import org.openjdk.jmh.annotations.Fork;
import org.openjdk.jmh.annotations.Measurement;
import org.openjdk.jmh.annotations.Mode;
import org.openjdk.jmh.annotations.OutputTimeUnit;
import org.openjdk.jmh.annotations.Scope;
import org.openjdk.jmh.annotations.Setup;
import org.openjdk.jmh.annotations.State;
import org.openjdk.jmh.annotations.Warmup;

/** Real JMH comparison of the candidate matcher against the slow baseline. */
@State(Scope.Thread)
@BenchmarkMode(Mode.AverageTime)
@OutputTimeUnit(TimeUnit.NANOSECONDS)
@Warmup(iterations = 1, time = 150, timeUnit = TimeUnit.MILLISECONDS)
@Measurement(iterations = 3, time = 150, timeUnit = TimeUnit.MILLISECONDS)
@Fork(1)
public class SpeedBenchmark {
    private List<Event> smallEvents;
    private List<Rule> smallRules;
    private List<Event> largeEvents;
    private List<Rule> largeRules;

    /** Prepare deterministic inputs once for every trial. */
    @Setup
    public void setup() {
        smallEvents = Data.events(200, 7);
        smallRules = Data.rules(20, 3, 7);
        largeEvents = Data.events(400, 11);
        largeRules = Data.rules(30, 4, 11);
    }

    private static int total(int[] counts) {
        int sum = 0;
        for (int count : counts) {
            sum += count;
        }
        return sum;
    }

    /** Measure the candidate on the small input set. */
    @Benchmark
    public int candidateSmall() {
        return total(EventMatcher.matchAll(smallEvents, smallRules));
    }

    /** Measure the baseline on the small input set. */
    @Benchmark
    public int baselineSmall() {
        return total(ReferenceMatcher.matchAll(smallEvents, smallRules));
    }

    /** Measure the candidate on the large input set. */
    @Benchmark
    public int candidateLarge() {
        return total(EventMatcher.matchAll(largeEvents, largeRules));
    }

    /** Measure the baseline on the large input set. */
    @Benchmark
    public int baselineLarge() {
        return total(ReferenceMatcher.matchAll(largeEvents, largeRules));
    }
}
